"""Collect what the tools themselves said about a failed run.

LibreLane's ``error.log`` is the first place to look and often not enough:

* OpenROAD, Odb and Magic steps log only the ``[CODE] message`` line; the
  "Subprocess had a non-zero exit" block is written for the other tools.
* It holds errors from *earlier* steps that did not stop the flow. The usual one
  is ``PSM-0069``, which ``pdn.tcl`` catches.
* A crash or a kill leaves it empty. The cause, if any, is in the step's own log.

So the stopped step's log is read as well, and an ``error.log`` line is attributed
to that step only if the step's log (when there is one) contains it.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from .gates import GATE_BY_DESCRIPTION
from .runstate import RunState, StepDir, load_json, step_dirs

MAX_LOG_BYTES = 2_000_000  # read at most this much from the end of a log
MAX_LINE = 400
MAX_ERRORS = 20
TAIL_LINES = 25

_CHECKER_LINE = re.compile(
    r"^(?P<value>-?[0-9][0-9.eE+-]*) (?P<desc>.+?) found\.(?P<deferred> - deferred)?$")
_ALERT_LINE = re.compile(r"^\[(?P<code>[A-Z]{2,4}-\d{4})\] (?P<msg>.*)$")
_FULL_LOG = re.compile(r"^Full log file: '(?P<path>[^']+)'")
_LAST_LINES = re.compile(r"^Last \d+ line\(s\):$")

# Error lines as the tools print them into a step log.
_OR_ERROR = re.compile(r"^\[(?:ERROR|CRITICAL) (?P<code>[A-Z]{2,4}-\d{4})\] ?(?P<msg>.*)$")
_TCL_ERROR = re.compile(r"^Error: (?P<file>[\w./-]+\.tcl), (?P<line>\d+) (?P<msg>.+)$")
_BARE_CODE = re.compile(r"^[A-Z]{2,4}-\d{4}$")
_VERILATOR = re.compile(r"^%Error(?:-(?P<rule>\w+))?: (?P<msg>.+)$")
_YOSYS = re.compile(r"^(?:(?P<where>\S+:\d+): )?ERROR: (?P<msg>.+)$")
_CRASH = re.compile(
    r"Segmentation fault|Signal \d+ received|std::bad_alloc|core dumped|MemoryError"
    r"|Out of memory")
#: Verilator's own epilogue, which says nothing about the design
_NOISE = re.compile(r"Verilator aborted|Command Failed|Exiting due to|See the manual")

#: codes a script catches, so they can sit in error.log without stopping anything
CAUGHT_CODES = frozenset({"PSM-0069"})


@dataclass
class ToolError:
    message: str
    code: Optional[str] = None  # GPL-0301 ...
    where: Optional[str] = None  # file:line, for lint and elaboration errors

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @property
    def text(self) -> str:
        code = f"[{self.code}] " if self.code else ""
        where = f"{self.where}: " if self.where else ""
        return f"{code}{where}{self.message}"


@dataclass
class ReportedCheck:
    """A checker line from error.log."""

    check: str
    metric: str
    value: Optional[float]
    deferred: bool


@dataclass
class ErrorLog:
    checks: list[ReportedCheck] = field(default_factory=list)
    alerts: list[ToolError] = field(default_factory=list)
    subprocess_log: Optional[str] = None
    subprocess_tail: str = ""
    other: list[str] = field(default_factory=list)


@dataclass
class LvsReport:
    """What Netgen found different between the layout and the netlist, in the top cell."""

    layout_nets: Optional[int] = None
    netlist_nets: Optional[int] = None
    bad_nets: list[str] = field(default_factory=list)  # netlist names where there are any
    #: cell type -> how many the layout and the netlist have, where that differs
    cells: dict[str, tuple[int, int]] = field(default_factory=dict)


@dataclass
class Evidence:
    errors: list[ToolError] = field(default_factory=list)  # from the stopped step
    earlier: list[ToolError] = field(default_factory=list)  # logged, did not stop it
    error_log: ErrorLog = field(default_factory=ErrorLog)
    log_path: Optional[str] = None  # relative to the run directory
    tail: list[str] = field(default_factory=list)
    peak_memory: Optional[str] = None
    crash_line: Optional[str] = None
    # Global placement's own numbers, which decide what a placement fix can be.
    placement_util_pct: Optional[float] = None
    placement_core_um2: Optional[float] = None
    placement_fixed_um2: Optional[float] = None  # macros and tap cells
    placement_movable_um2: Optional[float] = None
    density_raised: bool = False  # GPL-0302: target density was below the minimum
    lvs: Optional[LvsReport] = None  # only if layout and netlist differ

    def codes(self) -> set[str]:
        return {e.code for e in self.errors if e.code}


def clip(s: str, n: int = MAX_LINE) -> str:
    s = s.rstrip()
    return s if len(s) <= n else s[: n - 1] + "…"


def read_tail(path: Path, limit: int = MAX_LOG_BYTES) -> str:
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - limit))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def parse_error_log(text: str) -> ErrorLog:
    """Split ``error.log`` into checker lines, OpenROAD alerts, the
    failed-subprocess block, and everything else."""
    out = ErrorLog()
    tail: list[str] = []
    in_tail = False
    for raw in text.splitlines():
        line = raw.rstrip()
        m = _FULL_LOG.match(line)
        if m:
            out.subprocess_log = m.group("path")
            in_tail = False
            continue
        if in_tail:
            tail.append(clip(raw))
            continue
        if not line.strip():
            continue
        if _LAST_LINES.match(line):
            in_tail, tail = True, []
            continue
        m = _CHECKER_LINE.match(line)
        if m and m.group("desc") in GATE_BY_DESCRIPTION:
            g = GATE_BY_DESCRIPTION[m.group("desc")]
            try:
                value: Optional[float] = float(m.group("value"))
            except ValueError:
                value = None
            out.checks.append(ReportedCheck(
                g.check, g.metric, value, bool(m.group("deferred"))))
            continue
        m = _ALERT_LINE.match(line)
        if m:
            out.alerts.append(ToolError(clip(m.group("msg")), m.group("code")))
            continue
        out.other.append(clip(line))
    out.subprocess_tail = "\n".join(tail[-TAIL_LINES:]).strip("\n")
    return out


def parse_step_log(text: str) -> list[ToolError]:
    """Error lines in a tool log, in order, without duplicates."""
    out: list[ToolError] = []
    seen: set[tuple] = set()

    def add(e: ToolError) -> None:
        key = (e.code, e.where, e.message)
        if key not in seen:
            seen.add(key)
            out.append(e)

    for raw in text.splitlines():
        line = raw.rstrip()
        m = _OR_ERROR.match(line)
        if m:
            add(ToolError(clip(m.group("msg")), m.group("code")))
            continue
        m = _TCL_ERROR.match(line)
        if m:
            # "Error: gpl.tcl, 82 GPL-0301" repeats the line above it.
            if not _BARE_CODE.match(m.group("msg").strip()):
                add(ToolError(clip(m.group("msg")),
                              where=f"{m.group('file')}:{m.group('line')}"))
            continue
        m = _VERILATOR.match(line)
        if m:
            if not _NOISE.search(m.group("msg")):
                rule = f"{m.group('rule')}: " if m.group("rule") else ""
                loc = re.match(r"^(\S+?:\d+)(?::\d+)?: (.*)$", m.group("msg"))
                add(ToolError(clip(rule + (loc.group(2) if loc else m.group("msg"))),
                              where=loc.group(1) if loc else None))
            continue
        m = _YOSYS.match(line)
        if m:
            add(ToolError(clip(m.group("msg")), where=m.group("where")))
    return out


def innermost_step(step: Path) -> Path:
    """Follow a composite step (``OpenROAD.RepairAntennas``) to the part that
    stopped: the last sub-step that did not finish."""
    for _ in range(8):  # LibreLane nests two deep; a damaged tree could go on forever
        subs = [s for s in step_dirs(step) if s.started and not s.finished]
        if not subs:
            break
        step = subs[-1].path
    return step


def step_log(step: Path) -> Optional[Path]:
    logs = sorted(step.glob("*.log"))
    slug = re.sub(r"^\d+-", "", step.name)
    for p in logs:
        if p.stem == slug:
            return p
    # is_file() is False for a broken link, whose size cannot be read
    return max((p for p in logs if p.is_file()), key=lambda p: p.stat().st_size,
               default=None)


def _peak_memory(step: Path) -> Optional[str]:
    for p in step.glob("*.process_stats.json"):
        try:
            v = load_json(p)["peak_resources"]["memory_rss"]
        except (KeyError, TypeError):
            continue
        return str(v)
    return None


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _find_step(steps: list[StepDir], suffix: str) -> Optional[StepDir]:
    hits = [s for s in steps if s.name.endswith(suffix)]
    return hits[-1] if hits else None


def _read_placement(ev: Evidence, steps: list[StepDir]) -> None:
    for suffix in ("-openroad-globalplacement", "-openroad-globalplacementskipio"):
        step = _find_step(steps, suffix)
        log = step_log(step.path) if step else None
        if log is None:
            continue
        text = read_tail(log)

        def last(label: str) -> Optional[float]:
            hits = re.findall(rf"{label}:\s+(\d+(?:\.\d+)?)\s", text)
            return float(hits[-1]) if hits else None

        util = last(r"GPL-0019\] Utilization")
        if util is not None:
            ev.placement_util_pct = util
            ev.placement_core_um2 = last(r"GPL-0016\] Core area")
            ev.placement_fixed_um2 = last(r"GPL-0017\] Fixed instances area")
            ev.placement_movable_um2 = last(r"GPL-0018\] Movable instances area")
            ev.density_raised = "GPL-0302" in text
            return


def read_lvs(steps: list[StepDir]) -> Optional[LvsReport]:
    """LibreLane's ``lvs.netgen.json``: a list of cells, the top one last. Everything in it
    comes in pairs, the layout first."""
    step = _find_step(steps, "-netgen-lvs")
    if step is None:
        return None
    try:
        text = (step.path / "reports" / "lvs.netgen.json").read_text(errors="replace")
        top = json.loads(text)[-1]
        report = LvsReport()
        nets = top.get("nets")
        if nets:
            report.layout_nets, report.netlist_nets = (int(n) for n in nets)
        for layout, netlist in top.get("badnets") or []:
            named = [str(n[0]) for n in (*netlist, *layout) if n[0] != "(no matching net)"]
            if named:  # Verilog's escaped names start with a backslash and end in a space
                report.bad_nets.append(clip(named[0].strip().lstrip("\\"), 120))
        sides = [dict(side) for side in top.get("devices") or ({}, {})]
        for cell in sorted({*sides[0], *sides[1]}):
            pair = (int(sides[0].get(cell, 0)), int(sides[1].get(cell, 0)))
            if pair[0] != pair[1]:
                report.cells[str(cell)] = pair
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        return None  # an unusual report; the advice is then the general one
    return report


def collect(state: RunState) -> Evidence:
    """Gather the evidence for one run. Never raises on missing files."""
    ev = Evidence()
    elog = state.run_dir / "error.log"
    if elog.exists():
        ev.error_log = parse_error_log(read_tail(elog))
    _read_placement(ev, state.steps)
    if state.metrics().get("design__lvs_error__count"):
        ev.lvs = read_lvs(state.steps)

    if state.aborted_step is None:
        ev.earlier = list(ev.error_log.alerts)
        return ev

    step = innermost_step(state.aborted_step.path)
    log = step_log(step)
    text = ""
    if log is not None:
        text = read_tail(log)
        ev.log_path = _rel(log, state.run_dir)
        ev.errors = parse_step_log(text)
        lines = [clip(x) for x in text.splitlines() if x.strip()]
        ev.tail = lines[-TAIL_LINES:]
        m = _CRASH.search(text[-20_000:])
        if m:
            ev.crash_line = next(
                (clip(x) for x in reversed(text.splitlines()) if m.group(0) in x), None)
    elif ev.error_log.subprocess_tail:
        ev.tail = ev.error_log.subprocess_tail.splitlines()
        ev.errors = parse_step_log(ev.error_log.subprocess_tail)
    ev.peak_memory = _peak_memory(step)

    have = {e.code for e in ev.errors if e.code}
    for a in ev.error_log.alerts:
        if a.code in have:
            continue
        # With the step's log at hand the question is settled. Without it (a
        # partial artifact), trust everything but the codes known to be caught.
        mine = (a.code in text) if text else (a.code not in CAUGHT_CODES)
        (ev.errors if mine else ev.earlier).append(a)
    ev.errors = ev.errors[:MAX_ERRORS]
    return ev
