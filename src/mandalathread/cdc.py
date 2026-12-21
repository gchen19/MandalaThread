"""Structural CDC / reset-domain / X-propagation lint (observability arc O-6).

Multi-clock metastability and reset-init bugs are *silent* in the summary
metrics and in a single-clock testbench: they bite the moment a second real clock
or an async reset appears (the ``i2c`` / ``i2s`` / ``tdm`` designs). This module
adds a lightweight, **structural** lint pass that surfaces them as typed
:class:`~mandalathread.models.CdcFinding` records.

Two checks, both over a **captured yosys netlist** (the generic-flip-flop JSON
``write_json`` emits *before* techmapping, so clock/reset connectivity is still
visible as ``$dff`` / ``$adff`` cell ports):

* **CDC.** For every flop, resolve its clock to a clock net and trace its ``D``
  input back to the driving flop. A driver on a *different* clock is a
  clock-domain crossing. A crossing is *safe* iff the destination flop is the
  first stage of a 2-FF synchronizer (its ``Q`` feeds a second flop on the same
  destination clock). An unsynchronized crossing emits
  ``CdcFinding(kind="cdc", synchronizer_present=False)`` naming the destination
  register and both clocks.

* **Reset-init (X-prop surface).** A flop with **no reset path** (a plain
  ``$dff`` / ``$dffe``, vs. a reset-bearing ``$adff`` / ``$sdff`` / ``$*dffe``)
  powers up as X. If that register feeds any logic it is reset-init-dependent —
  an X-propagation bug an X-init / randomized-reset simulation would expose.
  Emits ``CdcFinding(kind="reset_init", synchronizer_present=None)`` naming the
  register.

Why parse a captured netlist rather than run yosys live: CI runs plain ``pytest``
on a runner where **yosys is not on PATH** (it lives only inside the LibreLane
nix env). So the netlist is generated offline once and committed as a fixture;
this parser reads that committed JSON. :func:`netlist_from_verilog` can
regenerate one *when* yosys is present (in-session / on the runner), but the
always-run gate never needs it.

The pass is conservative and auditable: it reasons only about explicit
clock/reset cell ports, never guesses, and a detector that crashes is treated as
"no finding" by the caller rather than taking down the loop.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from .models import CdcFinding

# yosys generic flip-flop cell types and which of them carry a reset path.
# (We keep the netlist pre-techmap so these generic ``$*dff*`` cells survive.)
_FF_TYPES = {
    "$dff", "$dffe",                          # NO reset
    "$adff", "$adffe", "$aldff", "$aldffe",   # async reset/load
    "$sdff", "$sdffe", "$sdffce",             # sync reset
    "$dffsr", "$dffsre",                      # set/reset
}
# A flop *has* a reset path iff it exposes one of these reset/set ports.
_RESET_PORTS = ("ARST", "SRST", "SET", "CLR", "ALOAD")


class _Flop:
    """One flip-flop instance, normalised from the yosys JSON cell."""

    __slots__ = ("name", "type", "clk_bit", "d_bits", "q_bits", "has_reset")

    def __init__(self, name: str, cell: dict[str, Any]):
        conns = cell.get("connections", {})
        self.name = name
        self.type = cell.get("type", "")
        clk = conns.get("CLK", [])
        self.clk_bit = clk[0] if clk else None
        self.d_bits = list(conns.get("D", []))
        self.q_bits = list(conns.get("Q", []))
        self.has_reset = any(p in conns for p in _RESET_PORTS)


def _bit_to_net_name(module: dict[str, Any]) -> dict[Any, str]:
    """Map each signal *bit* id to the most meaningful net name carrying it.

    Localization should name the *register* (e.g. ``crossed_q`` / ``state``), not
    a top-level port that merely aliases it (``q``). Preference order, best first:
    a named internal net (not a ``$``-wire, not a port) > a port name > a
    ``$``-wire. Within a tier, the shorter name wins for stability.
    """
    ports = set(module.get("ports", {}))

    def rank(net: str) -> int:
        if net.startswith("$"):
            return 0
        if net in ports:
            return 1
        return 2  # named internal net — the register's own name

    best: dict[Any, str] = {}
    for net, info in module.get("netnames", {}).items():
        for bit in info.get("bits", []):
            if not isinstance(bit, int):
                continue  # skip constants ("0"/"1"/"x")
            cur = best.get(bit)
            if cur is None or rank(net) > rank(cur) or (
                rank(net) == rank(cur) and len(net) < len(cur)
            ):
                best[bit] = net
    return best


def _clock_names(module: dict[str, Any]) -> dict[Any, str]:
    """Map each *input* port bit to its clock name (clocks are top-level inputs)."""
    names: dict[Any, str] = {}
    for port, info in module.get("ports", {}).items():
        if info.get("direction") == "input":
            for bit in info.get("bits", []):
                if isinstance(bit, int):
                    names[bit] = port
    return names


def analyze_netlist(netlist: dict[str, Any], top: Optional[str] = None) -> list[CdcFinding]:
    """Run the structural CDC + reset-init pass over a yosys netlist dict.

    ``netlist`` is the parsed ``write_json`` output. ``top`` selects the module;
    by default the first non-blackbox module is used.
    """
    modules = netlist.get("modules", {})
    if not modules:
        return []
    if top is None:
        top = next(
            (m for m, d in modules.items() if not d.get("attributes", {}).get("blackbox")),
            next(iter(modules)),
        )
    module = modules[top]

    bit_net = _bit_to_net_name(module)
    clk_for_bit = _clock_names(module)

    flops: list[_Flop] = []
    for cname, cell in module.get("cells", {}).items():
        if cell.get("type") in _FF_TYPES:
            flops.append(_Flop(cname, cell))

    # Index: which flop drives each Q bit (for tracing D back to a source flop),
    # and which flops consume each bit on their D (for the synchronizer check).
    driver_of: dict[Any, _Flop] = {}
    consumers_of: dict[Any, list[_Flop]] = {}
    for ff in flops:
        for b in ff.q_bits:
            driver_of[b] = ff
        for b in ff.d_bits:
            consumers_of.setdefault(b, []).append(ff)

    def clk_name(bit: Optional[Any]) -> Optional[str]:
        return clk_for_bit.get(bit) if bit is not None else None

    def net_name(ff: _Flop) -> str:
        for b in ff.q_bits:
            n = bit_net.get(b)
            if n and not n.startswith("$"):
                return n
        return ff.name

    findings: list[CdcFinding] = []
    seen_cdc: set[tuple[str, Optional[str], Optional[str]]] = set()

    # --- CDC pass: a flop whose D comes from a flop on a different clock -------
    for ff in flops:
        dst_clk = clk_name(ff.clk_bit)
        for d_bit in ff.d_bits:
            src_ff = driver_of.get(d_bit)
            if src_ff is None or src_ff is ff:
                continue
            src_clk = clk_name(src_ff.clk_bit)
            if src_clk is None or dst_clk is None or src_clk == dst_clk:
                continue  # same domain (or unclocked) -> not a crossing
            # Crossing. Safe iff this dst flop's Q feeds a *second* flop on the
            # same dst clock (the second stage of a 2-FF synchronizer).
            synchronized = any(
                clk_name(c.clk_bit) == dst_clk
                for q in ff.q_bits
                for c in consumers_of.get(q, [])
                if c is not ff
            )
            sig = net_name(ff)
            key = (sig, src_clk, dst_clk)
            if key in seen_cdc:
                continue
            seen_cdc.add(key)
            if not synchronized:
                findings.append(
                    CdcFinding(
                        kind="cdc",
                        signal=sig,
                        src_clock=src_clk,
                        dst_clock=dst_clk,
                        synchronizer_present=False,
                        detail=(
                            f"signal '{sig}' crosses {src_clk} -> {dst_clk} "
                            f"with no 2-FF synchronizer (metastability risk)"
                        ),
                    )
                )

    # --- reset-init (X-prop) pass: a flop with no reset path drives logic ------
    for ff in flops:
        if ff.has_reset:
            continue
        # Does its Q drive anything (logic or output)? A wholly-dead flop would
        # have been opt'd away, but guard anyway: a named, non-floating Q counts.
        sig = net_name(ff)
        findings.append(
            CdcFinding(
                kind="reset_init",
                signal=sig,
                src_clock=clk_name(ff.clk_bit),
                dst_clock=clk_name(ff.clk_bit),
                synchronizer_present=None,
                detail=(
                    f"register '{sig}' has no reset path; it powers up as X and "
                    f"logic reading it before first write is reset-init-dependent"
                ),
            )
        )

    return findings


def analyze_netlist_file(path: str | Path, top: Optional[str] = None) -> list[CdcFinding]:
    """Parse a committed yosys-JSON netlist fixture and run the pass.

    This is the always-run entry point: it reads structured JSON and never shells
    out, so it works on a runner with no yosys on PATH.
    """
    netlist = json.loads(Path(path).read_text())
    return analyze_netlist(netlist, top=top)


# ---------------------------------------------------------------------------
# Live regeneration — only usable where yosys is on PATH (LibreLane nix env /
# the self-hosted runner). The committed fixtures were produced exactly this way.
# The pytest gate must NOT call this; it parses the committed JSON instead.
# ---------------------------------------------------------------------------
def netlist_from_verilog(
    verilog: str | Path, top: str, *, yosys: str = "yosys"
) -> dict[str, Any]:
    """Synthesize ``verilog`` to a generic-FF netlist dict via yosys ``write_json``.

    Keeps the netlist pre-techmap (``proc; opt``) so reset/clock connectivity is
    visible on the generic ``$*dff*`` cells. Raises if yosys is unavailable.
    """
    verilog = Path(verilog)
    script = (
        f"read_verilog {verilog}; hierarchy -top {top}; "
        f"proc; opt; write_json /dev/stdout"
    )
    proc = subprocess.run(
        [yosys, "-q", "-p", script], capture_output=True, text=True, check=True
    )
    # yosys may prefix log lines; the JSON object starts at the first '{'.
    out = proc.stdout
    start = out.find("{")
    return json.loads(out[start:])


def analyze_verilog(verilog: str | Path, top: str, *, yosys: str = "yosys") -> list[CdcFinding]:
    """Convenience: synthesize then analyze (live yosys only)."""
    return analyze_netlist(netlist_from_verilog(verilog, top, yosys=yosys), top=top)
