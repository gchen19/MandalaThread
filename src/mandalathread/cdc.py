"""Structural screen for clock-domain crossings.

Input is a flattened Yosys netlist with generic flip-flop cells (``write_json``
after ``proc; flatten; opt``), or Verilog that Yosys turns into one. The screen
works out the clock of every register, follows each register's inputs back through
the combinational logic to the registers that drive them, and reports every path
that starts on one clock and ends on another, unless the receiving end is a two-flop
synchroniser:

* the first flop samples the source register directly, with no logic in between
  (logic can glitch, and the first flop can catch the glitch);
* the first flop drives only the second flop, which has the same clock.

This is a screen, not sign-off. :data:`LIMITS` lists what it cannot see and goes
with every result. If a part of the design could not be followed (a missing module,
a black box, a register without a clock), the result is "not checked", never
"no findings".

Known, fixed clock relations are not taken into account: every pair of different
clocks counts as asynchronous.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from . import _yosys
from .models import CdcFinding

FINDINGS = "findings"
NO_FINDINGS = "no_findings"
NOT_CHECKED = "not_checked"

LIMITS = (
    "Top-level inputs: their clock is unknown, so an unsynchronised input is not "
    "reported.",
    "Top-level outputs: a path that leaves the design without a register is not judged.",
    "Reconvergence: signals that are synchronised separately and then combined.",
    "Handshakes and enables that make an unsynchronised data path safe: such paths "
    "are reported.",
    "Gray codes and buses: each bit is judged alone.",
    "Clock relations: clocks that are derived from each other count as asynchronous.",
    "Clock gates: a gated clock counts as the clock it is made from. If the gate is an "
    "input that is itself a clock, that is not seen.",
)

_FF = re.compile(r"^\$(a|s|al)?dff(e|ce|sr|sre)?$|^\$_(A|S|AL)?DFF(E|CE|SR|SRE)?_\w+_$")
_LATCH = re.compile(r"^\$(a|sr)?dlatch(sr)?$|^\$sr$|^\$_DLATCH(SR)?_\w+_$|^\$_SR_\w+_$")
#: cells that only check or annotate; they drive nothing
_NO_LOGIC = re.compile(r"^\$(assert|assume|cover|live|fair|check|print|scopeinfo"
                       r"|specify2|specify3|specrule)$")
#: output bit i equals, or is the inverse of, input bit i
_WIRE_LIKE = {"$not", "$pos", "$buf", "$_NOT_", "$_BUF_"}
_BITWISE = {"$and", "$or", "$xor", "$xnor", "$mux", "$tribuf", "$bwmux"}
_MUX = {"$mux", "$_MUX_", "$_NMUX_"}
_TRISTATE = {"$tribuf", "$_TBUF_"}
_ASYNC_PINS = ("ARST", "ALOAD", "SET", "CLR")
_OUTPUT_PINS = ("Y", "Q", "X", "CO", "RD_DATA")

Bit = Union[int, str]


@dataclass
class CdcReport:
    """What the screen saw. ``status`` is never "clean": see :data:`LIMITS`."""

    top: str = ""
    findings: list[CdcFinding] = field(default_factory=list)
    #: why the result does not cover the whole design; empty if it does
    not_checked: list[str] = field(default_factory=list)
    clocks: list[str] = field(default_factory=list)
    registers: int = 0  # register bits
    crossings: int = 0  # register bits that receive data from another clock
    synchronized: int = 0  # of those, how many are the start of a synchroniser
    #: crossings that look right bit by bit and still need a person to judge
    review: list[str] = field(default_factory=list)
    #: registers without any reset; they hold an unknown value after power-up
    unreset: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.findings:
            return FINDINGS
        return NOT_CHECKED if self.not_checked else NO_FINDINGS

    @property
    def summary(self) -> str:
        part = f" Part of the design was not checked: {self.not_checked[0]}" \
            if self.not_checked else ""
        if self.findings:
            n = len(self.findings)
            return (f"{n} clock-domain crossing{'s' if n != 1 else ''} without a "
                    f"two-flop synchroniser.{part}")
        if self.not_checked:
            return f"Not checked: {self.not_checked[0]}"
        seen = f"{self.registers} register bits on " + (
            "one clock" if len(self.clocks) == 1 else f"{len(self.clocks)} clocks")
        if not self.crossings:
            return f"No register-to-register crossing found ({seen})."
        return (f"{self.crossings} crossing bit(s) found, each into a two-flop "
                f"synchroniser ({seen}).")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "summary": self.summary,
            "top": self.top,
            "findings": [vars(f) for f in self.findings],
            "not_checked": self.not_checked,
            "review": self.review,
            "clocks": self.clocks,
            "registers": self.registers,
            "crossings": self.crossings,
            "synchronized": self.synchronized,
            "unreset": self.unreset,
            "limits": list(LIMITS),
        }


def _not_checked(top: str, reason: str) -> CdcReport:
    return CdcReport(top=top, not_checked=[reason])


# --- the netlist as a graph of bits -------------------------------------------


@dataclass
class _Reg:
    """One register bit, or one memory (``q`` is then every read-data bit)."""

    name: str
    clk: Bit
    q: list[Bit]
    #: (pin, bit) for everything sampled at the clock edge
    data: list[tuple[str, Bit]]
    resets: list[Bit] = field(default_factory=list)  # asynchronous controls
    has_reset: bool = False
    rising: bool = True
    src: str = ""
    memory: bool = False
    clock: Optional[str] = None  # resolved clock name


def _flag(cell: dict, name: str) -> bool:
    v = cell.get("parameters", {}).get(name, 0)
    return (int(v, 2) if isinstance(v, str) and re.fullmatch("[01]+", v) else v) == 1


def _bits_param(cell: dict, name: str, n: int) -> list[bool]:
    v = cell.get("parameters", {}).get(name, 0)
    s = v if isinstance(v, str) else format(int(v), "b")
    s = s[::-1].ljust(n, "0")
    return [s[i] == "1" for i in range(n)]


def _outputs(cell: dict[str, Any]) -> list[str]:
    """The output pins of a cell; by name in a netlist without directions."""
    dirs = cell.get("port_directions", {})
    return [p for p in cell.get("connections", {})
            if (dirs.get(p) == "output" if dirs else p in _OUTPUT_PINS)]


class _Graph:
    def __init__(self, module: dict[str, Any], modules: dict[str, Any]):
        self.names = _net_names(module)
        self.regs: list[_Reg] = []
        self.missing: list[str] = []
        #: driven bit -> the bits it depends on, for combinational logic
        self.fanin: dict[Bit, list[Bit]] = {}
        #: driven bit -> the one bit it follows, for buffers and inverters
        self.follows: dict[Bit, Bit] = {}
        self.inverts: set[Bit] = set()
        self.inputs: dict[Bit, str] = {}
        self.sinks: dict[Bit, list[tuple]] = defaultdict(list)
        self.latches = 0
        #: output of a mux -> its data inputs, if there are two different ones
        self.muxes: dict[Bit, tuple[Bit, Bit]] = {}
        self.tristate = False  # some net can be z
        for port, info in module.get("ports", {}).items():
            bits = info.get("bits", [])
            for i, b in enumerate(bits):
                self.tristate |= b == "z"
                if not isinstance(b, int):
                    continue
                if info.get("direction") == "output":
                    self.sinks[b].append(("port", port))
                else:
                    self.inputs[b] = port if len(bits) == 1 else f"{port}[{i}]"
        for name, cell in module.get("cells", {}).items():
            self._add(name, cell, modules)
        self.shorted = self._shorted(module)
        if shorted := self.shorted:
            self.missing.append(f"net {shorted} has more than one driver")
        self.reg_of = {b: r for r in self.regs for b in r.q}
        for r in self.regs:
            for pin, b in r.data:
                self.sinks[b].append(("reg", r, pin))
            for b in r.resets:
                self.sinks[b].append(("reset", r))
            self.sinks[r.clk].append(("clock", r))
        for out, ins in self.fanin.items():
            for b in ins:
                self.sinks[b].append(("logic", out))

    def _shorted(self, module: dict[str, Any]) -> Optional[str]:
        """The name of a net with several drivers, if there is one. Tri-state drivers may
        share a net."""
        seen: set[Bit] = set()
        shared: set[Bit] = set()
        for port, info in module.get("ports", {}).items():
            if info.get("direction") == "input":
                for b in info.get("bits", []):
                    # Yosys merges connected nets, so a short shows up as the same bit.
                    if b in seen or b in ("0", "1"):
                        return port
                    seen.add(b)
        for name, cell in module.get("cells", {}).items():
            conns = cell.get("connections", {})
            shares = cell.get("type") in _TRISTATE or any(
                "z" in bits for bits in conns.values())
            self.tristate |= shares
            for b in (b for p in _outputs(cell) for b in conns[p] if b != "x"):
                if b in ("0", "1") or b in seen and not (shares and b in shared):
                    return self.names.get(b, name)
                seen.add(b)
                if shares:
                    shared.add(b)
        return None

    def _drive(self, bit: Bit, sources: list[Bit]) -> None:
        self.fanin[bit] = self.fanin.get(bit, []) + sources

    def _add(self, name: str, cell: dict[str, Any], modules: dict[str, Any]) -> None:
        ctype = cell.get("type", "")
        conns = cell.get("connections", {})
        if _FF.match(ctype):
            self._add_ff(name, ctype, cell, conns)
        elif ctype in ("$mem", "$mem_v2"):
            self._add_mem(name, cell, conns)
        elif ctype.startswith(("$mem", "$ff", "$_FF_", "$fsm")):
            self.missing.append(f"cell {name} has type {ctype}, which is not supported")
        elif _NO_LOGIC.match(ctype):
            return
        elif not ctype.startswith("$"):
            sub = modules.get(ctype)
            box = sub is None or "blackbox" in sub.get("attributes", {})
            self.missing.append(
                f"the contents of module {ctype} (instance {name}) are not available"
                if box else f"module {ctype} (instance {name}) was not flattened")
        else:
            if _LATCH.match(ctype):
                self.latches += 1  # followed as if it were always open
            self._add_logic(ctype, cell, conns)

    def _add_ff(self, name: str, ctype: str, cell: dict, conns: dict) -> None:
        def pin(*names: str) -> list[Bit]:
            return next((conns[n] for n in names if n in conns), [])

        fine = ctype.startswith("$_")
        sync = ctype.startswith(("$_SDFF", "$sdff"))
        async_pins = ([] if sync else [pin(n)[0] for n in ("R", "S", "L") if pin(n)]) \
            if fine else [b for n in _ASYNC_PINS for b in conns.get(n, [])[:1]]
        shared = [("enable", b) for b in pin("EN", "E")[:1]]
        if sync:
            shared += [("reset", b) for b in pin("SRST", "R")[:1]]
        q, d = pin("Q"), pin("D")
        clk = (pin("CLK", "C") or ["x"])[0]
        rising = ctype.split("_")[2][0] == "P" if fine else _flag(cell, "CLK_POLARITY")
        src = str(cell.get("attributes", {}).get("src", "")).split("|")[0]
        for i, bit in enumerate(q):
            if not isinstance(bit, int):
                continue
            data = [("data", d[i])] + shared
            if pin("AD"):
                data.append(("load data", pin("AD")[i]))
            resets = list(async_pins)
            if ctype.startswith("$dffsr"):  # one set and one clear per bit
                resets = [conns[n][i] for n in ("SET", "CLR") if n in conns]
            self.regs.append(_Reg(
                self.names.get(bit, name), clk, [bit], data, resets,
                has_reset=bool(resets) or sync, rising=rising, src=src))

    def _add_mem(self, name: str, cell: dict, conns: dict) -> None:
        params = cell.get("parameters", {})
        label = str(params.get("MEMID", name)).lstrip("\\")
        src = str(cell.get("attributes", {}).get("src", "")).split("|")[0]
        rd, addr = conns.get("RD_DATA", []), conns.get("RD_ADDR", [])
        wclk, rclk = conns.get("WR_CLK", []), conns.get("RD_CLK", [])
        if not all(_bits_param(cell, "WR_CLK_ENABLE", len(wclk))):
            self.missing.append(f"memory {label} is written without a clock")
            return
        clocked = _bits_param(cell, "RD_CLK_ENABLE", len(rclk))
        width = len(rd) // max(1, len(rclk))
        abits = len(addr) // max(1, len(rclk))
        array = [f"memory {label}:{i}" for i in range(len(wclk))]  # one per write clock
        wwidth = len(conns.get("WR_DATA", [])) // max(1, len(wclk))
        wabits = len(conns.get("WR_ADDR", [])) // max(1, len(wclk))
        for i, clk in enumerate(wclk):
            data = [("write address", b)
                    for b in conns.get("WR_ADDR", [])[i * wabits:(i + 1) * wabits]]
            for p in ("WR_DATA", "WR_EN"):
                data += [("write data" if p == "WR_DATA" else "write enable", b)
                         for b in conns.get(p, [])[i * wwidth:(i + 1) * wwidth]]
            self.regs.append(_Reg(f"memory {label}", clk, [array[i]], data,
                                  has_reset=True, src=src, memory=True))
        for port in range(len(rclk)):
            reads = addr[port * abits:(port + 1) * abits] + array
            for j, bit in enumerate(rd[port * width:(port + 1) * width]):
                if not isinstance(bit, int):
                    continue
                if clocked[port]:
                    self.regs.append(_Reg(
                        self.names.get(bit, name), rclk[port], [bit],
                        [("memory", b) for b in reads], has_reset=True, src=src))
                else:
                    self._drive(bit, reads)

    def _add_logic(self, ctype: str, cell: dict, conns: dict) -> None:
        outs = _outputs(cell)
        ins = {p: b for p, b in conns.items() if p not in outs}
        for p in outs:
            for i, bit in enumerate(conns[p]):
                if not isinstance(bit, int):
                    continue
                if ctype in _WIRE_LIKE:
                    a = conns["A"]
                    src = a[min(i, len(a) - 1)]
                    self._drive(bit, [src])
                    self.follows[bit] = src
                    if ctype in ("$not", "$_NOT_"):
                        self.inverts.add(bit)
                elif ctype in _BITWISE:
                    self._drive(bit, [
                        bits[0] if q in ("S", "EN") and ctype != "$bwmux"
                        else bits[min(i, len(bits) - 1)] for q, bits in ins.items()])
                else:
                    self._drive(bit, [b for bits in ins.values() for b in bits])
                if ctype in _MUX:
                    a, b = conns["A"][i], conns["B"][i]
                    if isinstance(a, int) and isinstance(b, int) and a != b:
                        self.muxes[bit] = (a, b)

    # -- walking --

    def root(self, bit: Bit) -> tuple[Bit, bool]:
        """Follow buffers and inverters back; (first bit, inverted?)."""
        inv, seen = False, set()
        while bit in self.follows and bit not in seen:
            seen.add(bit)
            inv ^= bit in self.inverts
            bit = self.follows[bit]
        return bit, inv

    def cone(self, bit: Bit) -> set[Bit]:
        """``bit`` and every bit it depends on through combinational logic."""
        seen, todo = {bit}, [bit]
        while todo:
            for x in self.fanin.get(todo.pop(), []):
                if x not in seen:
                    seen.add(x)
                    todo.append(x)
        return seen

    def leaves(self, bit: Bit) -> set[Bit]:
        """The register, memory and input bits that ``bit`` depends on."""
        return {b for b in self.cone(bit) if b not in self.fanin}

    def loop(self) -> Optional[str]:
        """The name of a net in a combinational loop, if there is one."""
        waiting = {b: sum(x in self.fanin for x in ins)
                   for b, ins in self.fanin.items()}
        todo = [b for b, n in waiting.items() if n == 0]
        while todo:
            b = todo.pop()
            del waiting[b]
            for s in self.sinks.get(b, []):
                if s[0] == "logic":
                    waiting[s[1]] -= 1
                    if waiting[s[1]] == 0:
                        todo.append(s[1])
        names = [self.names.get(b, str(b)) for b in waiting]
        return min(names, key=lambda n: (n.startswith("$"), n), default=None)

    def readers(self, bit: Bit) -> list[tuple]:
        """Everything that uses ``bit``, looking through buffers and inverters."""
        out, todo, seen = [], [bit], {bit}
        while todo:
            for s in self.sinks.get(todo.pop(), []):
                if s[0] == "logic" and s[1] in self.follows:
                    if s[1] not in seen:
                        seen.add(s[1])
                        todo.append(s[1])
                else:
                    out.append(s)
        return out


def _net_names(module: dict[str, Any]) -> dict[Any, str]:
    """The best name for each bit: a named internal net (usually the register), then
    a port, then a generated name. Bits of a bus get their index."""
    ports = set(module.get("ports", {}))
    best: dict[Any, tuple] = {}
    for net, info in module.get("netnames", {}).items():
        rank = 0 if info.get("hide_name") or net.startswith("$") else \
            1 if net in ports else 2
        bits = info.get("bits", [])
        for i, bit in enumerate(bits):
            if isinstance(bit, int):
                key = (-rank, len(net), net)
                if bit not in best or key < best[bit][0]:
                    idx = i + int(info.get("offset", 0))
                    best[bit] = (key, net if len(bits) == 1 else f"{net}[{idx}]")
    return {b: n for b, (_, n) in best.items()}


# --- clocks -------------------------------------------------------------------


def _resolve_clocks(g: _Graph) -> None:
    """Name the clock of each register.

    Buffers and inverters are looked through, so both edges of a clock are one
    clock. A gated clock counts as the clock it is made from if that is unambiguous.
    A divided or muxed clock is a clock of its own.
    """
    direct: dict[Bit, str] = {}
    for r in g.regs:
        b, _ = g.root(r.clk)
        if b in g.inputs:
            direct[b] = g.inputs[b]
        elif b in g.reg_of:
            direct[b] = g.names.get(b, "?")
    for r in g.regs:
        b, _ = g.root(r.clk)
        if b in direct:
            r.clock = direct[b]
        elif b in g.fanin:
            cone = g.cone(b)
            made_from = {direct[x] for x in cone if x in direct}
            # The other input of the mux may be a clock that no register uses directly.
            muxed = any(g.leaves(x) & direct.keys()
                        for m in cone & g.muxes.keys() for x in g.muxes[m])
            r.clock = made_from.pop() if len(made_from) == 1 and not muxed else \
                g.names.get(b, f"net {b}")


def single_clock(netlist: dict[str, Any], top: str
                 ) -> tuple[Optional[tuple[str, bool]], str]:
    """``((clock input, rising edge?), "")`` if every register of a flattened module
    uses that one edge directly, else ``(None, reason)``. ``(None, "")`` means there
    are no registers.

    The equivalence check depends on this. The solver knows neither clocks nor delays,
    so latches, memories and combinational loops are refused as well: a loop without a
    stable state would make any claim about the design provable.
    """
    modules = netlist.get("modules", {})
    g = _Graph(modules[top], modules)
    if g.missing:
        return None, g.missing[0]
    if g.latches:
        return None, f"{top} contains latches"
    if any(c.get("type") in ("$mem", "$mem_v2")
           for c in modules[top].get("cells", {}).values()):
        return None, f"{top} contains a memory"
    if net := g.loop():
        return None, f"{top} has a combinational loop through {net}"
    edges = set()
    for r in g.regs:
        b, inverted = g.root(r.clk)
        if b not in g.inputs:
            return None, (f"register {r.name} has a gated, generated or missing clock")
        edges.add((g.inputs[b], r.rising ^ inverted))
    if len(edges) > 1:
        return None, f"{top} uses more than one clock or clock edge"
    return (edges.pop() if edges else None), ""


def not_digital(netlist: dict[str, Any], top: str) -> str:
    """Why a flattened module is more than two-valued logic: a net with several drivers
    or a tri-state net. Empty if it is not.

    A SAT solver takes two drivers of one net as a contradiction, from which it can prove
    anything. Give it the netlist before ``opt_clean`` and ``setundef``, which hide both.
    """
    modules = netlist["modules"]
    g = _Graph(modules[top], modules)
    if g.shorted:
        return f"net {g.shorted} has more than one driver"
    return f"{top} has a tri-state net" if g.tristate else ""


# --- the screen ---------------------------------------------------------------


def analyze_netlist(netlist: dict[str, Any], top: Optional[str] = None) -> CdcReport:
    """Screen a flattened netlist (the parsed ``write_json`` output).

    ``top`` defaults to the module marked as top, or the only one with contents.
    """
    modules = netlist.get("modules") or {}
    if top is None:
        real = [m for m, d in modules.items()
                if "blackbox" not in d.get("attributes", {})]
        marked = [m for m in real if "top" in modules[m].get("attributes", {})]
        pick = marked or real
        if len(pick) != 1:
            return _not_checked("", "the netlist does not say which module is the top")
        top = pick[0]
    if top not in modules:
        return _not_checked(top, f"module {top} is not in the netlist")

    g = _Graph(modules[top], modules)
    _resolve_clocks(g)
    rep = CdcReport(top=top, not_checked=list(g.missing))
    rep.registers = sum(not r.memory for r in g.regs)
    unclocked = sorted({r.name for r in g.regs if r.clock is None})
    if unclocked:
        rep.not_checked.append(
            f"no clock is connected to register {_some(unclocked)}")
    if not g.regs and not rep.not_checked:
        rep.not_checked.append("the netlist has no registers")
    rep.clocks = sorted({r.clock for r in g.regs if r.clock})
    rep.unreset = sorted({_bus(r.name) for r in g.regs if not r.has_reset})
    if len(rep.clocks) > 1:
        _find_crossings(g, rep)
    return rep


def _bus(name: str) -> str:
    return re.sub(r"\[\d+\]$", "", name)


def _some(names: Iterable[str], n: int = 3) -> str:
    names = list(names)
    more = f" and {len(names) - n} more" if len(names) > n else ""
    return ", ".join(names[:n]) + more


def _reaching(g: _Graph, clocks: list[str]) -> dict[Bit, int]:
    """For each bit, the clocks of the registers it depends on, as a bit mask.
    A forward worklist, so combinational loops are harmless."""
    index = {c: 1 << i for i, c in enumerate(clocks)}
    mask: dict[Bit, int] = {}
    todo: deque = deque()
    for r in g.regs:
        if r.clock:
            for b in r.q:
                mask[b] = index[r.clock]
                todo.append(b)
    while todo:
        b = todo.popleft()
        for s in g.sinks.get(b, []):
            if s[0] == "logic" and mask.get(s[1], 0) | mask[b] != mask.get(s[1], 0):
                mask[s[1]] = mask.get(s[1], 0) | mask[b]
                todo.append(s[1])
    return mask


def _find_crossings(g: _Graph, rep: CdcReport) -> None:
    mask = _reaching(g, rep.clocks)
    own = {c: 1 << i for i, c in enumerate(rep.clocks)}
    # (register, source clock, clock) -> (problem, source registers, place in source)
    found: dict[tuple[str, str, str], tuple[str, set[str], str]] = {}
    buses: dict[tuple[str, str, str], set[str]] = defaultdict(set)

    def note(r: _Reg, bit: Bit, problem: str) -> None:
        for leaf in g.leaves(bit):
            s = g.reg_of.get(leaf)
            if s is None or s.clock in (None, r.clock):
                continue
            key = (_bus(r.name), s.clock, r.clock)
            found.setdefault(key, (problem, set(), r.src))[1].add(_bus(s.name))

    for r in g.regs:
        if r.clock is None:
            continue
        foreign = [(pin, b) for pin, b in r.data if mask.get(b, 0) & ~own[r.clock]]
        if foreign:
            rep.crossings += 1
            problem = _why_unsafe(g, r, foreign)
            if problem:
                for _, b in foreign:
                    note(r, b, problem)
            else:
                rep.synchronized += 1
                s = g.reg_of[g.root(foreign[0][1])[0]]
                buses[(_bus(s.name), s.clock, r.clock)].add(r.name)
        for b in r.resets:
            if mask.get(b, 0) & ~own[r.clock] and not _in_reset_synchroniser(g, r, b):
                note(r, b, "its asynchronous reset comes from the other clock and is "
                           "not released in step with its own")

    for (reg, src, dst), (problem, sources, where) in sorted(found.items()):
        rep.findings.append(CdcFinding(
            kind="cdc", signal=reg, src_clock=src, dst_clock=dst,
            synchronizer_present=False,
            detail=f"{reg} ({dst}) samples {_some(sorted(sources))} ({src}): {problem}."
                   + (f" [{where}]" if where else "")))
    for (bus, src, dst), regs in sorted(buses.items()):
        if len(regs) > 1:
            rep.review.append(
                f"{bus} crosses from {src} to {dst} as {len(regs)} bits, each with its "
                f"own synchroniser. The bits can arrive in different cycles, so the "
                f"value is only valid if it is gray coded or held still.")
    if g.latches:
        rep.review.append(f"{g.latches} latch cell(s) were treated as always open.")


def _why_unsafe(g: _Graph, r: _Reg, foreign: list[tuple[str, Bit]]) -> Optional[str]:
    """None if ``r`` is the first flop of a two-flop synchroniser."""
    if r.memory:
        return "it is written from the other clock without a synchroniser"
    if [pin for pin, _ in foreign] != ["data"]:
        pin = next(p for p, _ in foreign if p != "data")
        return "it reads a memory that the other clock writes" if pin == "memory" \
            else f"its {pin} comes from the other clock"
    source, _ = g.root(foreign[0][1])
    if source not in g.reg_of:
        through_memory = any(g.reg_of[x].memory for x in g.leaves(source)
                             if x in g.reg_of)
        return "it reads a memory that the other clock writes" if through_memory else \
            "there is logic between the two registers, which can glitch"
    readers = g.readers(r.q[0])
    second = [s for s in readers if s[0] == "reg" and s[2] == "data"
              and s[1].clock == r.clock and not s[1].memory]
    if not second:
        return "there is no second flop behind it on the same clock"
    if len(readers) > 1:
        return "its output is used before the second flop"
    return None


def _in_reset_synchroniser(g: _Graph, r: _Reg, reset: Bit) -> bool:
    """A reset synchroniser is a chain of flops that share the raw reset and shift in
    a constant. Its own flops are allowed to see the raw reset."""
    seen: set[int] = set()
    while id(r) not in seen:
        seen.add(id(r))
        data = next((b for pin, b in r.data if pin == "data"), "x")
        source, _ = g.root(data)
        if source in ("0", "1"):
            return True
        prev = g.reg_of.get(source)
        if prev is None or prev.clock != r.clock or reset not in prev.resets:
            return False
        r = prev
    return False


# --- entry points -------------------------------------------------------------


def analyze_netlist_file(path: Union[str, Path], top: Optional[str] = None) -> CdcReport:
    """Screen a netlist file written by Yosys ``write_json``. Needs no tools."""
    try:
        netlist = json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, RecursionError) as e:
        return _not_checked(top or "", f"{path} is not JSON: {e}")
    try:
        return analyze_netlist(netlist, top=top)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return _not_checked(top or "", f"{path} is not a netlist from Yosys write_json")


def netlist_from_verilog(verilog, top: str, *, yosys: str = "yosys",
                         timeout: Optional[float] = None) -> dict[str, Any]:
    """The flattened generic netlist of one or several Verilog files.

    Raises ``FileNotFoundError`` for a missing file or tool and
    :class:`~mandalathread._yosys.YosysError` if Yosys rejects the design, which
    includes a module that no file defines.
    """
    files = _yosys.as_paths(verilog)
    with tempfile.TemporaryDirectory(prefix="mandalathread-") as tmp:
        out = Path(tmp) / "netlist.json"
        _yosys.run([
            "read_verilog -sv -nodpi " + " ".join(_yosys.quote(f) for f in files),
            f"hierarchy -check -top {_yosys.module_name(top)}",
            # memory_collect without memory_dff keeps the read side visible as
            # logic, so a dual-clock memory shows up as a crossing.
            "proc; flatten; opt; memory_collect; opt_clean",
            f"write_json {_yosys.quote(out)}",
        ], yosys, timeout)
        return json.loads(out.read_text())


def analyze_verilog(verilog, top: str, *, yosys: str = "yosys",
                    timeout: Optional[float] = None) -> CdcReport:
    """Screen one or several Verilog files (a path or a list of paths)."""
    try:
        netlist = netlist_from_verilog(verilog, top, yosys=yosys, timeout=timeout)
    except _yosys.YosysError as e:
        return _not_checked(top, str(e))
    return analyze_netlist(netlist, top=top)
