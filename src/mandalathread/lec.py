"""Equivalence check between RTL and a netlist, with Yosys.

Three answers are possible, and only two of them are verdicts:

* **equivalent**: Yosys proved it. For a combinational design a SAT solver shows that
  no input makes the outputs differ. For a sequential design ``equiv_simple`` and
  ``equiv_induct`` prove that registers and outputs that agree keep agreeing in every
  later cycle, for all inputs, reset included.
* **not equivalent**: there is an input sequence from power-up, with every register
  unknown, after which an output has a definite and different value in the two designs.
  The sequence is returned.
* **inconclusive**: anything else, with the reason. A proof that does not close is not
  a difference.

A design with several clocks or clock edges, latches, tri-state nets or a net with
several drivers is inconclusive. :data:`ASSUMES` goes with every result.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import _yosys
from .cdc import not_digital, single_clock

ASSUMES = (
    "Asynchronous resets change in step with the clock.",
    "Initial values in the source are ignored, because a chip does not have them.",
    "Where an RTL output is unknown (x), the netlist may do anything.",
)

#: how far the search for a difference goes, in clock cycles
SEARCH_CYCLES = 20

# "SAT proof finished - no model found: SUCCESS!"  -> the assertion holds
# "SAT proof finished - model found: FAIL!"        -> a counterexample follows
_HOLDS = re.compile(r"SAT proof finished - no model found:\s*SUCCESS")
_FAILS = re.compile(r"SAT proof finished - model found:\s*FAIL")
_BASE_HOLDS = re.compile(r"Reached maximum number of time steps -> proved base case")
_BASE_FAILS = re.compile(r"SAT temporal induction proof finished - model found for base "
                         r"case: FAIL")
# A row of the SAT model table: [time] \name  dec  hex  bin
_ROW = re.compile(r"^\s*(?:(init|\d+)\s+)?\\(\S+)\s+\S+\s+\S+\s+([01xz]+)\s*$")
_EQUIV = re.compile(
    r"Found (\d+) \$equiv cells in equiv:\s+Of those cells (\d+) are proven and (\d+) "
    r"are unproven")


@dataclass
class LecResult:
    """``equivalent`` is None when there is no verdict; ``error`` then says why."""

    equivalent: Optional[bool] = None
    #: the inputs in the cycle where the outputs differ
    counterexample: Optional[dict[str, int]] = None
    #: the inputs of every cycle from power-up to the difference
    trace: list[dict[str, int]] = field(default_factory=list)
    #: output -> (RTL value, netlist value) in that cycle, as binary strings
    differing_outputs: dict[str, tuple[str, str]] = field(default_factory=dict)
    top: Optional[str] = None
    method: str = ""
    raw_log: str = field(default="", repr=False)
    error: str = ""

    @property
    def conclusive(self) -> bool:
        return self.equivalent is not None

    @property
    def status(self) -> str:
        return {True: "equivalent", False: "not equivalent", None: "inconclusive"}[
            self.equivalent]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "equivalent": self.equivalent,
            "conclusive": self.conclusive,
            "counterexample": self.counterexample,
            "trace": self.trace,
            "differing_outputs": {k: list(v) for k, v in self.differing_outputs.items()},
            "top": self.top,
            "method": self.method,
            "assumes": list(ASSUMES),
            "error": self.error,
        }


def parse_lec_log(log: str, top: Optional[str] = None) -> LecResult:
    """Read the verdict from the log of a combinational miter and ``sat -prove-asserts``.

    Do not use it for a sequential design: without a time axis the solver may start the
    registers in any state, and a "difference" found there means nothing. The inputs of
    a bus are given bit by bit.
    """
    if _HOLDS.search(log):
        return LecResult(True, top=top, method="SAT proof", raw_log=log)
    if _FAILS.search(log):
        rows = _model(log).get(None, {})
        cex = {k if len(v) == 1 else f"{k}[{i}]": int(bit)
               for k, v in rows.items() if k != "trigger"
               for i, bit in enumerate(reversed(v)) if bit in "01"}
        return LecResult(False, cex, top=top, method="SAT proof", raw_log=log)
    return LecResult(top=top, raw_log=log,
                     error=_yosys.error_line(log) or "the log has no SAT verdict")


def _model(log: str) -> dict[Optional[int], dict[str, str]]:
    """The SAT model table: cycle -> signal -> bits. The cycle is None in a table
    without a time column."""
    out: dict[Optional[int], dict[str, str]] = {}
    for line in log.splitlines():
        m = _ROW.match(line)
        if m and m.group(1) != "init":
            cycle = int(m.group(1)) if m.group(1) else None
            out.setdefault(cycle, {})[m.group(2)] = m.group(3)
    return out


# --- scripts ------------------------------------------------------------------


def _prepare(files, top: str, name: str, tmp: Path, sv: bool, liberty: list[Path]
             ) -> list[str]:
    """Read one side, flatten it and save it as ``<name>.il`` for the solver and
    as JSON for our own checks, before (``.raw.json``) and after the clean-up."""
    q = _yosys.quote
    return [
        "design -reset",
        *(f"read_liberty -ignore_miss_func {q(lib)}" for lib in liberty),
        ("read_verilog -nodpi -sv " if sv else "read_verilog -nodpi ") + " ".join(q(f) for f in files),
        # Tap, fill and decap cells have no signal pins and often no model. A cell
        # that touches no wire cannot change an output.
        f"delete {_yosys.module_name(top)}/c:* {top}/w:* %x1 %d",
        f"hierarchy -check -top {top}",
        "proc; flatten; memory_map",
        f"write_json {q(tmp / (name + '.raw.json'))}",
        "opt_clean",
        # Netlists name register bits "count[3]"; split the RTL registers to match.
        "splitnets",
        # Checks and messages are not part of the chip, and the solver rejects some.
        "delete " + " ".join(f"t:${c}" for c in (
            "assert", "assume", "cover", "live", "fair", "check", "print")),
        # An undriven net is unknown. Left alone, the solver would pick its value and
        # call that a difference.
        "setundef -undriven -undef",
        "setattr -unset init w:*",
        f"write_json {q(tmp / (name + '.json'))}",
        "async2sync; opt_clean",
        f"rename {top} {name}",
        f"write_rtlil {q(tmp / (name + '.il'))}",
    ]


def _load(tmp: Path) -> list[str]:
    return [f"read_rtlil {_yosys.quote(tmp / 'gold.il')}",
            f"read_rtlil {_yosys.quote(tmp / 'gate.il')}"]


def _difference_module(ports: dict[str, dict]) -> str:
    """Both designs side by side, and ``differs``, which is 1 only if some output bit
    has a defined value in both and the values differ."""
    decl, wires, gold, gate, diff = [], [], [], [], []
    for i, (name, p) in enumerate(ports.items()):
        w = len(p["bits"])
        esc = f"\\{name} "
        if p["direction"] == "input":
            decl.append(f"input [{w - 1}:0] {esc}")
            gold.append(f".{esc}({esc})")
            gate.append(f".{esc}({esc})")
        else:
            wires.append(f"  wire [{w - 1}:0] rtl_{i}, net_{i};")
            gold.append(f".{esc}(rtl_{i})")
            gate.append(f".{esc}(net_{i})")
            diff.append(f"(|(rtl_{i} ^ net_{i}))")
    return "\n".join([
        f"module difference({', '.join(decl)});", *wires,
        f"  gold u_gold({', '.join(gold)});", f"  gate u_gate({', '.join(gate)});",
        f"  wire differs = ({' | '.join(diff)}) === 1'b1;",
        "endmodule", ""])


# --- the check ----------------------------------------------------------------


def run_lec(rtl, netlist, top: str, yosys: str = "yosys", *, liberty=(),
            timeout: Optional[float] = 600) -> LecResult:
    """Compare ``rtl`` with ``netlist``. Each is one Verilog file or a list of files.

    A netlist of library cells needs the models of those cells: pass the library's
    ``.lib`` file(s) as ``liberty``, or add Verilog models Yosys can read to
    ``netlist``. ``timeout`` limits each Yosys run, in seconds.

    Raises ``FileNotFoundError`` if Yosys or an input file is missing. Every other
    problem gives an inconclusive result.
    """
    sides = {"gold": _yosys.as_paths(rtl), "gate": _yosys.as_paths(netlist)}
    libs = _yosys.as_paths(liberty) if liberty else []
    result = LecResult(top=top)
    logs: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="mandalathread-lec-") as d:
            _compare(sides, top, libs, Path(d), yosys, timeout, result, logs)
    except _yosys.YosysError as e:
        logs.append(e.log)
        result.error = result.error or str(e)
    result.raw_log = "\n".join(logs)
    return result


def _compare(sides: dict[str, list[Path]], top: str, libs: list[Path], tmp: Path,
             yosys: str, timeout: Optional[float], out: LecResult, logs: list[str]
             ) -> None:
    def run(script: list[str]) -> str:
        logs.append(_yosys.run(script, yosys, timeout))
        return logs[-1]

    label = {"gold": "RTL", "gate": "netlist"}
    ports, clocks, floating = {}, {}, []
    for name, files in sides.items():
        try:
            log = run(_prepare(files, top, name, tmp, name == "gold", libs))
        except _yosys.YosysError as e:
            hint = (" Pass the cell library's .lib file."
                    if "not part of the design" in str(e) and not libs else "")
            raise _yosys.YosysError(f"{label[name]}: {e}{hint}", e.log) from None
        if "Complex async reset" in log:
            # Yosys 0.33 gives the reset priority here, whatever the source says.
            out.error = (f"{label[name]}: a register has both an asynchronous set and an "
                         f"asynchronous reset, which Yosys may read wrongly")
            return
        data = json.loads((tmp / f"{name}.json").read_text())
        if "blackbox" in data["modules"][top].get("attributes", {}):
            out.error = f"{label[name]}: module {top} is empty"
            return
        ports[name] = data["modules"][top]["ports"]
        floating = _floating(data["modules"][top])
        clocks[name], why = single_clock(data, top)
        why = not_digital(json.loads((tmp / f"{name}.raw.json").read_text()), top) or why
        if why:
            out.error = f"{label[name]}: {why}, which this check does not handle"
            return

    shape = {n: {k: (p["direction"], len(p["bits"])) for k, p in ps.items()}
             for n, ps in ports.items()}
    if shape["gold"] != shape["gate"]:
        odd = sorted(k for k in shape["gold"].keys() | shape["gate"].keys()
                     if shape["gold"].get(k) != shape["gate"].get(k))
        out.error = f"the ports of {top} differ between RTL and netlist: {', '.join(odd)}"
        return
    if not any(d == "output" for d, _ in shape["gold"].values()) or \
            any(d == "inout" for d, _ in shape["gold"].values()):
        out.error = f"{top} has no output to compare, or has inout ports"
        return
    if clocks["gold"] and clocks["gate"] and clocks["gold"] != clocks["gate"]:
        out.error = "RTL and netlist use a different clock or clock edge"
        return

    sequential = bool(clocks["gold"] or clocks["gate"])
    if _prove_sequential(run, tmp, floating, out) if sequential else \
            _prove_combinational(run, tmp, out):
        return
    _search(run, tmp, ports["gold"], sequential, out)


def _prove_combinational(run, tmp: Path, out: LecResult) -> bool:
    log = run(_load(tmp) + [
        "miter -equiv -ignore_gold_x -make_assert -flatten gold gate miter",
        "sat -prove-asserts -enable_undef -set-def-inputs miter"])
    if _HOLDS.search(log):
        out.equivalent, out.method = True, "SAT proof"
    return out.conclusive


def _floating(module: dict[str, Any]) -> list[str]:
    """The internal nets of a netlist that nothing drives.

    Synthesis drops unused register bits but may keep their names. Compared with the bit
    in the RTL, such a name can never agree, and then the induction proves nothing.
    """
    return [n for n, net in module.get("netnames", {}).items()
            if net["bits"] == ["x"] and not net.get("hide_name") and n not in module["ports"]
            and re.fullmatch(r"[\w.$\[\]]+", n)]


def _prove_sequential(run, tmp: Path, floating: list[str], out: LecResult) -> bool:
    # A hidden name is not matched. The outputs are always matched, so this can only
    # make the proof harder, never wrong.
    hide = ["rename -hide " + " ".join(f"gate/w:{n}" for n in floating)] if floating else []
    try:
        log = run(_load(tmp) + hide + [
            "equiv_make gold gate equiv", "hierarchy -top equiv",
            # Never add -short: with -undef it "proves" designs that differ (Yosys 0.33
            # and 0.62), because it assumes that unknown nets are known.
            "equiv_simple -undef", "equiv_induct -undef", "equiv_status"])
    except _yosys.YosysError as e:
        out.error = f"the proof did not finish: {e}"
        return False
    m = _EQUIV.findall(log)
    found, proven, unproven = (int(x) for x in m[-1]) if m else (0, 0, 0)
    if found and proven == found and not unproven:
        out.equivalent = True
        out.method = f"induction over {found} matched points"
        return True
    out.error = f"the proof did not close for {unproven} of {found} matched points"
    return False


def _search(run, tmp: Path, ports: dict[str, dict], sequential: bool, out: LecResult
            ) -> None:
    """Look for a real difference, and record it only if there is one."""
    (tmp / "difference.v").write_text(_difference_module(ports))
    outputs = {i: k for i, (k, p) in enumerate(ports.items())
               if p["direction"] == "output"}
    show = " ".join(f"-show rtl_{i} -show net_{i}" for i in outputs)
    depth = (f"-tempinduct-baseonly -maxsteps {SEARCH_CYCLES} -set-init-undef "
             if sequential else "")
    try:
        log = run(_load(tmp) + [
            f"read_verilog {_yosys.quote(tmp / 'difference.v')}",
            "hierarchy -top difference; proc; flatten",
            f"sat {depth}-prove differs 0 -enable_undef -set-def-inputs -show-inputs "
            f"{show} difference"])
    except _yosys.YosysError as e:
        out.error = f"{out.error or 'the proof did not close'}; the search for a " \
                    f"difference did not finish: {e}"
        return
    model = _model(log)
    if (_BASE_FAILS if sequential else _FAILS).search(log) and model:
        cycles = [model[c] for c in sorted(model, key=lambda c: c or 0)]
        last = cycles[-1]
        for i, name in outputs.items():
            a, b = last.get(f"rtl_{i}", ""), last.get(f"net_{i}", "")
            if any({x, y} == {"0", "1"} for x, y in zip(a, b)):
                out.differing_outputs[name] = (a, b)
        if out.differing_outputs:
            inputs = [k for k, p in ports.items() if p["direction"] == "input"]
            out.trace = [{k: int(c[k], 2) for k in inputs if set(c.get(k, "x")) <= {"0", "1"}}
                         for c in cycles]
            out.counterexample = out.trace[-1]
            out.equivalent, out.error = False, ""
            out.method = f"difference found in cycle {len(cycles)} after power-up" \
                if sequential else "SAT counterexample"
            return
    if (_BASE_HOLDS if sequential else _HOLDS).search(log):
        out.error = (f"{out.error}; no difference shows in the first {SEARCH_CYCLES} "
                     f"cycles after power-up. This is also the result if synthesis "
                     f"changed the encoding of a state machine" if sequential else
                     "an output of the netlist is undefined where the RTL output is not")
    else:
        out.error = "Yosys gave no verdict"
