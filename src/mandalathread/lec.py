"""Logical-equivalence checking — RTL vs synthesized netlist (Arc O-7).

Simulation can pass while synthesis quietly changes behaviour (don't-cares,
X-optimism, mis-inferred logic). LEC is the standard guard: it proves the
netlist computes the *same* boolean function as the RTL, independent of how the
testbench happens to exercise it.

The flow is a yosys **miter + SAT** check (the engine behind ``equiv_*`` /
SymbiYosys), built top-down so each piece is independently testable:

* :func:`build_lec_script` — emit the yosys script (pure string; no tool).
* :func:`parse_lec_log`    — parse a captured yosys log into a :class:`LecResult`
  (pure; this is what the always-run CI gate exercises against committed
  fixtures, since yosys is not on PATH in the test job).
* :func:`run_lec`          — run yosys live and parse its output (guarded by
  ``shutil.which("yosys")`` at the call site / in tests).

The oracle is stronger than "not equivalent": on a mismatch the SAT solver
returns a concrete input vector — the **counterexample** — that drives the two
models to different outputs. A counterexample that does not actually distinguish
the models would itself be a bug, so callers should verify it does (see
:func:`mandalathread.lec` tests, which re-evaluate the two tiny gate models).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# yosys reports the miter's distinguishing signal under this name; it is an
# artifact of the equivalence harness, not a design input, so it is excluded
# from the counterexample input vector.
_TRIGGER_SIGNAL = "trigger"

# "SAT proof finished - no model found: SUCCESS!"  -> equivalent (no distinguishing input)
# "SAT proof finished - model found: FAIL!"        -> NOT equivalent (counterexample follows)
_EQUIVALENT_RE = re.compile(r"SAT proof finished - no model found:\s*SUCCESS")
_DIVERGENT_RE = re.compile(r"SAT proof finished - model found:\s*FAIL")

# Rows of the yosys SAT model table, e.g.  "  \in_a   0   0   0".
# Captures the (escaped) signal name and its binary value column.
_MODEL_ROW_RE = re.compile(r"^\s*\\(\S+)\s+\S+\s+\S+\s+([01xz]+)\s*$")


@dataclass
class LecResult:
    """The verdict of an RTL-vs-netlist logical-equivalence check.

    ``equivalent`` is ``None`` when the check could not reach a verdict (the
    yosys run errored or produced no recognisable proof line) — distinct from a
    definitive ``False``.

    ``counterexample`` (only on a ``False`` verdict) maps each design input to
    the value that drives the two models to different outputs. The miter
    ``trigger`` signal is stripped out so the vector is purely design inputs.
    """

    equivalent: Optional[bool] = None
    counterexample: Optional[dict[str, int]] = None
    top: Optional[str] = None
    raw_log: str = ""
    error: str = ""

    @property
    def conclusive(self) -> bool:
        return self.equivalent is not None

    def to_dict(self) -> dict:
        return {
            "equivalent": self.equivalent,
            "conclusive": self.conclusive,
            "counterexample": self.counterexample,
            "top": self.top,
            "error": self.error,
        }


def build_lec_script(rtl: str | Path, netlist: str | Path, top: str) -> str:
    """Emit a yosys script that miters the RTL ``top`` against the netlist and
    SAT-proves the assertion that their outputs always agree.

    The two modules are read with the same name (``top``) and renamed to
    ``gold``/``gate`` so a structurally different netlist still compares against
    the RTL by interface. ``sat`` (without ``-verify``) reports SUCCESS when no
    distinguishing input exists and FAIL — with the input model — when one does;
    both are normal, parseable outcomes (``-verify`` would instead abort the run
    on a mismatch, which we do not want).
    """
    rtl = Path(rtl)
    netlist = Path(netlist)
    return "\n".join(
        [
            f"read_verilog {rtl}",
            f"rename {top} gold",
            f"read_verilog {netlist}",
            f"rename {top} gate",
            "miter -equiv -make_assert gold gate miter",
            "flatten miter",
            "hierarchy -top miter",
            "sat -prove-asserts -show-inputs -show-outputs miter",
            "",
        ]
    )


def parse_lec_log(log: str, top: Optional[str] = None) -> LecResult:
    """Parse a captured yosys miter+SAT log into a typed :class:`LecResult`.

    Pure and tool-free: this is what the always-run CI gate calls on committed
    fixtures. The counterexample is read from the yosys model table that follows
    a FAIL verdict (with the miter ``trigger`` signal removed).
    """
    if _EQUIVALENT_RE.search(log):
        return LecResult(equivalent=True, counterexample=None, top=top, raw_log=log)
    if _DIVERGENT_RE.search(log):
        return LecResult(
            equivalent=False,
            counterexample=_parse_counterexample(log),
            top=top,
            raw_log=log,
        )
    return LecResult(
        equivalent=None,
        top=top,
        raw_log=log,
        error="no SAT proof verdict found in yosys output",
    )


def _parse_counterexample(log: str) -> dict[str, int]:
    """Extract the distinguishing input vector from a yosys SAT model table."""
    vector: dict[str, int] = {}
    for line in log.splitlines():
        m = _MODEL_ROW_RE.match(line)
        if not m:
            continue
        name, bits = m.group(1), m.group(2)
        if name == _TRIGGER_SIGNAL:
            continue
        # Single-bit design inputs only carry 0/1 here; skip any unknowns.
        if bits in ("0", "1"):
            vector[name] = int(bits, 2)
    return vector


def run_lec(
    rtl: str | Path,
    netlist: str | Path,
    top: str,
    yosys: str = "yosys",
) -> LecResult:
    """Run yosys live to check ``rtl`` against ``netlist`` and parse the verdict.

    Requires yosys on PATH (or an explicit ``yosys`` path); raises
    ``FileNotFoundError`` if it is absent so callers can guard with
    ``shutil.which``. The CI test job never calls this — it parses committed
    fixtures via :func:`parse_lec_log` instead.
    """
    exe = shutil.which(yosys) or (yosys if Path(yosys).exists() else None)
    if exe is None:
        raise FileNotFoundError(
            f"yosys not found ('{yosys}'); LEC needs yosys/SBY in the env"
        )
    script = build_lec_script(rtl, netlist, top)
    with tempfile.NamedTemporaryFile(
        "w", suffix=".ys", delete=False
    ) as fh:
        fh.write(script)
        script_path = fh.name
    try:
        proc = subprocess.run(
            [exe, "-s", script_path],
            capture_output=True,
            text=True,
        )
    finally:
        Path(script_path).unlink(missing_ok=True)
    log = proc.stdout + "\n" + proc.stderr
    result = parse_lec_log(log, top=top)
    if not result.conclusive and proc.returncode != 0 and not result.error:
        result.error = f"yosys exited {proc.returncode}"
    return result
