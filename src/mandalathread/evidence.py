"""Collect what the tools themselves said about a failed run.

LibreLane's ``error.log`` is the first place to look and often not enough:

* OpenROAD, Odb and Magic steps log only the ``[CODE] message`` line; the
  "Subprocess had a non-zero exit" block is written for the other tools.
* It holds errors from *earlier* steps that did not stop the flow. The usual one
  is ``PSM-0069``, which ``pdn.tcl`` catches.
* A crash or a kill leaves it empty. The cause, if any, is in the step's own log.

So the stopped step's log is read as well, and an ``error.log`` line is attributed
to that step only if the step's log (when there is one) contains it.

A checker is the exception: it only compares a count, so what it objects to is read from
the step that counted (:mod:`~mandalathread.reports`).

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import reports
from .gates import GATE_BY_DESCRIPTION, by_corner, counts_for_signoff, is_number, no_path
from .runstate import ABORTED, RunState, StepDir, load_json, step_dirs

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
_SDC_ERROR = re.compile(r"^(?P<kind>Error|Warning): (?P<file>[\w./+-]+) line (?P<line>\d+), (?P<msg>.+)$")
_SCRIPT_ERROR = re.compile(r"^\[ERROR\] (?P<msg>.+)$")  # LibreLane's own Odb scripts
_OPENMP = re.compile(r"^OMP: Error #\d+: (?P<msg>.+)$")
_OUTSIDE = re.compile(r"GRT-0039\] Found pin (\S+) outside die area in instance (\S+?)\.?$", re.M)
_NO_INSTANCE = re.compile(r"No macro instance (\S+) found")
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
    error_count: int = 0  # how many there were before the list was cut
    #: error.log lines that the stopped step did not print: (step that did, line)
    elsewhere: list[tuple[str, str]] = field(default_factory=list)
    #: macro -> its instances in the netlist, if one that the config names was not found
    macro_instances: dict[str, list[str]] = field(default_factory=dict)
    pins_outside: dict[str, int] = field(default_factory=dict)  # macro instance -> pins
    #: the worst hold path ends at a clock gate: (the gate, where the enable comes from)
    clock_gate: Optional[tuple[str, str]] = None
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
    #: checker id -> what the step that counted named, and the file it is in
    findings: dict[str, list[ToolError]] = field(default_factory=dict)
    finding_logs: dict[str, str] = field(default_factory=dict)
    open_pins: list[reports.OpenPins] = field(default_factory=list)
    route: Optional[reports.RouteErrors] = None
    setup_path: Optional[reports.SetupPath] = None  # the worst, if setup is violated
    # What signoff timing did not look at.
    coverage: reports.Coverage = field(default_factory=reports.Coverage)
    clock_nets: list[str] = field(default_factory=list)  # what drives the unclocked pins
    latches: list[ToolError] = field(default_factory=list)  # which are unclocked by nature
    untimed_macros: dict[str, str] = field(default_factory=dict)  # instance -> macro
    ideal_clocks: list[str] = field(default_factory=list)  # timed without their clock tree
    no_register_ends: bool = False  # every path that was checked ends at an output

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
    warned: dict[str, str] = {}  # place in an SDC file -> the warning just before the error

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
        m = _SDC_ERROR.match(line)
        if m:
            place = f"{m.group('file')}:{m.group('line')}"
            if m.group("kind") == "Warning":
                warned[place] = m.group("msg").rstrip(".")
            else:
                before = f" ({warned[place]})" if place in warned else ""
                add(ToolError(clip(m.group("msg").rstrip(".") + before), where=place))
            continue
        m = _SCRIPT_ERROR.match(line) or _OPENMP.match(line)
        if m:
            add(ToolError(clip(m.group("msg").rstrip(": "))))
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


def _project_of(run_dir: Path) -> Optional[Path]:
    from .targets import _root_of

    return _root_of(Path(run_dir).resolve())


def shorten(where: Optional[str], root: Optional[Path]) -> Optional[str]:
    """``/abs/project/src/a.v:3`` as ``src/a.v:3``."""
    prefix = f"{root}/" if root else ""
    return where[len(prefix):] if where and prefix and where.startswith(prefix) else where


MAX_NETLIST_BYTES = 40_000_000
MAX_REPORT = 64_000_000  # of a timing report that lists every register


def _netlist(state: RunState, *places: str) -> str:
    for place in places:
        for p in sorted(state.run_dir.glob(place)):
            text = read_tail(p, MAX_NETLIST_BYTES)
            if text:
                return text
    return ""


def _read_findings(ev: Evidence, state: RunState, metrics: dict[str, Any]) -> None:
    """For each failed check, what the step that counted wrote about it."""
    root = _project_of(state.run_dir)
    raised = [s.name for s in [*state.deferred_steps, state.aborted_step] if s is not None]

    def failed(check: str, metric: str) -> bool:
        v = metrics.get(metric)
        slug = "-" + check.replace(".", "-").lower()
        return (is_number(v) and v > 0) or any(n.endswith(slug) for n in raised)

    def report(step_suffix: str, name: str) -> Optional[Path]:
        step = _find_step(state.steps, step_suffix)
        if step is None:
            return None
        return step_log(step.path) if not name else next(iter(sorted(step.path.glob(name))), None)

    def keep(check: str, path: Path, found: list[ToolError]) -> None:
        if found:
            ev.findings[check] = [
                ToolError(clip(e.message), e.code, shorten(e.where, root))
                for e in found[:MAX_ERRORS]]
            ev.finding_logs[check] = _rel(path, state.run_dir)

    lint = report("-verilator-lint", "")
    for check, metric, delays in (
        ("Checker.LintErrors", "design__lint_error__count", False),
        ("Checker.LintTimingConstructs", "design__lint_timing_construct__count", True),
    ):
        if lint is not None and failed(check, metric):
            found = parse_step_log(read_tail(lint))
            keep(check, lint, [e for e in found
                               if e.message.startswith("NEEDTIMINGOPT") == delays])
    for check, metric, name, reader in (
        ("Checker.YosysSynthChecks", "synthesis__check_error__count",
         "reports/pre_synth_chk.rpt", reports.yosys_checks),
        ("Checker.YosysUnmappedCells", "design__instance_unmapped__count",
         "reports/latch.rpt", reports.latches),
    ):
        path = report("-yosys-synthesis", name) if failed(check, metric) else None
        if path is not None:
            keep(check, path, [ToolError(m, where=w) for m, w in reader(read_tail(path))])
    check, metric = "Checker.DisconnectedPins", "design__critical_disconnected_pin__count"
    path = report("-odb-reportdisconnectedpins", "full_disconnected_pins_table.txt") \
        if failed(check, metric) else None
    if path is not None:
        ev.open_pins = reports.disconnected_pins(read_tail(path))
        lines = []
        for p in ev.open_pins:
            for kind, pins in (("power", p.power), ("signal", p.signal)):
                if pins:
                    more = f" and {len(pins) - 8} more" if len(pins) > 8 else ""
                    lines.append(ToolError(f"{p.instance}: {kind} pins not connected: "
                                           f"{', '.join(pins[:8])}{more}"))
        keep(check, path, lines)
    if failed("Checker.TrDRC", "route__drc_errors"):
        path = report("-openroad-detailedrouting", "*.drc")
        found = reports.route_errors(read_tail(path)) if path else reports.RouteErrors()
        if path is not None and found.total:
            ev.route = found
            keep("Checker.TrDRC", path, [ToolError(f"routing: {found.text}")])


def _read_timing(ev: Evidence, state: RunState, metrics: dict[str, Any]) -> None:
    """The worst setup path, and what signoff timing did not look at."""
    sta = _find_step(state.steps, "-openroad-stapostpnr")
    if sta is None:
        return
    slacks = {c: v for c, v in by_corner(metrics, "timing__setup__ws").items()
              if v < 0 and not no_path(v)}
    counted = [c for c in slacks
               if counts_for_signoff(c, "SETUP_VIOLATION_CORNERS", state.resolved)]
    if slacks:
        worst = min(counted or slacks, key=lambda c: slacks[c])
        # the first path is the worst one, so the start of the file is enough
        ev.setup_path = reports.worst_path(_read_head(sta.path / _plain_name(worst) / "max.rpt"))
    hold = {c: v for c, v in by_corner(metrics, "timing__hold__ws").items()
            if v < 0 and not no_path(v)}
    if hold:
        worst = min(hold, key=lambda c: hold[c])
        ev.clock_gate = reports.gated_by(_read_head(sta.path / _plain_name(worst) / "min.rpt"))
    for p in sorted(sta.path.glob("*/checks.rpt")):
        # Not the tail: two lists of every register can be long, and the count is above them.
        c = reports.coverage(_read_head(p, MAX_REPORT))
        if (c.unclocked, c.unconstrained) > (ev.coverage.unclocked, ev.coverage.unconstrained):
            ev.coverage = c
    if ev.coverage.unclocked:
        # Synthesis names nets as the RTL does; later steps put buffers in front.
        text = _netlist(state, "*-yosys-synthesis/*.nl.v")
        ev.clock_nets = reports.clock_nets(ev.coverage.unclocked_pins, text)
        synth = _find_step(state.steps, "-yosys-synthesis")
        root = _project_of(state.run_dir)
        if synth is not None:
            ev.latches = [ToolError(clip(m), where=shorten(w, root)) for m, w in
                          reports.latches(read_tail(synth.path / "reports" / "latch.rpt"))]
    for p in sorted(sta.path.glob("*/unpropagated.rpt"))[:1]:
        # A virtual clock only times the ports, and has no tree to leave out.
        virtual = reports.virtual_clocks(_read_head(p.with_name("clock.rpt"), MAX_REPORT))
        ev.ideal_clocks = [clip(x, 80) for x in _read_head(p, 10_000).split()
                           if x not in virtual][:5]
    regs = metrics.get("design__instance__count__class:sequential_cell")
    if is_number(regs) and regs > 0:
        ends = [reports.endpoints(_read_head(p, MAX_REPORT))
                for name in ("max.rpt", "min.rpt") for p in sorted(sta.path.glob(f"*/{name}"))[:1]]
        # LibreLane lists the worst 1000 paths, so only a shorter list is complete.
        ev.no_register_ends = len(ends) == 2 and all(
            0 < total < 1000 and total == at_output for total, at_output in ends)
    ev.untimed_macros = _untimed_macros(state, sorted(
        p.parent.name for p in sta.path.glob("*/checks.rpt")), sta.path)


def _plain_name(s: str) -> str:
    return re.sub(r"[^\w.-]", "_", s)


def _read_head(path: Path, limit: int = 400_000) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _untimed_macros(state: RunState, corners: list[str], sta: Path) -> dict[str, str]:
    """Macros with signals that some corner had no timing model for: no lib, and no
    netlist with parasitics instead. OpenSTA then knows nothing about paths through them.
    Its log says so too, which also covers macros that are not under MACROS."""
    if not corners:
        return {}
    text = None
    out = {}
    cells = str(state.resolved.get("STD_CELL_LIBRARY") or "")
    for c in corners:
        boxes = reports.black_boxes(_read_head(sta / c / "sta.log", 4_000_000))
        for inst, module in list(boxes.items())[:50]:
            if inst in out or cells and module.startswith(cells):
                continue
            if text is None:
                text = _netlist(state, "final/nl/*.nl.v", "*-yosys-synthesis/*.nl.v")
            if reports.instance_has_nets(inst, text):
                out[inst] = module
    macros = state.resolved.get("MACROS")
    if out or not isinstance(macros, dict) or state.resolved.get("EXTRA_LIBS"):
        return out
    for name, macro in macros.items():
        if not isinstance(macro, dict) or not isinstance(macro.get("instances"), dict):
            continue

        def covers(view: str, corner: str) -> bool:
            files = macro.get(view)
            if not isinstance(files, dict):
                return bool(files)
            return any(v and fnmatch.fnmatch(corner, str(k)) for k, v in files.items())

        if all(covers("lib", c) or (macro.get("nl") and covers("spef", c)) for c in corners):
            continue
        if text is None:
            text = _netlist(state, "final/nl/*.nl.v", "*-yosys-synthesis/*.nl.v")
        for inst in macro["instances"]:
            if reports.instance_has_nets(str(inst), text):
                out[str(inst)] = str(name)
    return out


def collect(state: RunState) -> Evidence:
    """Gather the evidence for one run. Never raises on missing files."""
    ev = Evidence()
    elog = state.run_dir / "error.log"
    if elog.exists():
        ev.error_log = parse_error_log(read_tail(elog))
    _read_placement(ev, state.steps)
    if state.metrics().get("design__lvs_error__count"):
        ev.lvs = read_lvs(state.steps)
    metrics = state.metrics()
    _read_findings(ev, state, metrics)
    if state.status != ABORTED:
        _read_timing(ev, state, metrics)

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
        named = (ev.error_log.subprocess_log or "").rpartition(f"/{state.aborted_step.name}/")
        if named[1] and ".." not in named[2]:
            ev.log_path = f"{state.aborted_step.name}/{named[2]}"
    ev.peak_memory = _peak_memory(step)

    have = {e.code for e in ev.errors if e.code}
    for a in ev.error_log.alerts:
        if a.code in have:
            continue
        # With the step's log at hand the question is settled. Without it (a
        # partial artifact), trust everything but the codes known to be caught.
        mine = (a.code in text) if text else (a.code not in CAUGHT_CODES)
        (ev.errors if mine else ev.earlier).append(a)
    ev.error_count = len(ev.errors)
    ev.errors = ev.errors[:MAX_ERRORS]
    root = _project_of(state.run_dir)
    for e in ev.errors:
        e.where = shorten(e.where, root)
    if any(_NO_INSTANCE.match(e.message) for e in ev.errors):
        ev.macro_instances = _instances(state)
    for _, inst in _OUTSIDE.findall(text):
        ev.pins_outside[inst] = ev.pins_outside.get(inst, 0) + 1
    if not ev.errors and text:
        _place_other_lines(ev, state, text)
    return ev


def _instances(state: RunState) -> dict[str, list[str]]:
    """macro -> its instances in the netlist of synthesis."""
    macros = state.resolved.get("MACROS")
    text = _netlist(state, "*-yosys-synthesis/*.nl.v") if isinstance(macros, dict) else ""
    out = {}
    for macro in list(macros)[:20] if text else ():
        found = re.findall(rf"^\s*{re.escape(str(macro))}\s+(\\\S+|\w+)\s*\(", text, re.M)
        out[str(macro)] = [x.lstrip("\\") for x in found[:5]]
    return out


def _place_other_lines(ev: Evidence, state: RunState, text: str) -> None:
    """error.log collects lines of every step. Those that the stopped step did not print
    say nothing about why it stopped, so they are kept apart, with the step they are from."""
    own = [x for x in ev.error_log.other if x.rstrip("…") in text]
    foreign = [x for x in dict.fromkeys(ev.error_log.other) if x not in own]
    if not foreign:
        return
    ev.error_log.other = own
    wanted = {line: line.rstrip("…") for line in foreign[:3]}
    for step in state.steps:
        if not wanted or step is state.aborted_step:
            break
        for log in sorted(step.path.glob("*.log")):  # some steps write more than one
            said = read_tail(log) if wanted else ""
            for line in [x for x, start in wanted.items() if start in said]:
                ev.elsewhere.append((step.name, line))
                del wanted[line]
    if not ev.elsewhere:  # nobody printed them, so they can belong to this step after all
        ev.error_log.other = own + foreign
