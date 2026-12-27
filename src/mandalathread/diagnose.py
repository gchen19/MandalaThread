"""Explain a LibreLane run from the files it left behind.

``mandalathread diagnose <run_dir>`` answers three questions: which step stopped
the flow or which checks failed, what the tool said, and which change can work
*here*. It needs no LibreLane install, no PDK and no re-run, so it works on a
downloaded CI artifact.

The parts:

* :mod:`~mandalathread.runstate` decides passed / failed checks / aborted / never
  started;
* :mod:`~mandalathread.gates` evaluates the signoff checks as LibreLane does;
* :mod:`~mandalathread.evidence` collects what the tools said;
* :mod:`~mandalathread.targets` knows what a Tiny Tapeout or wafer.space author can
  change;
* :mod:`~mandalathread.rules` maps all that to fixes.

This module joins them and renders the result. Log text is untrusted (it can come
from anyone's pull request), so every renderer escapes it.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from . import doubts
from . import evidence as ev_mod
from . import gates as gt
from . import runstate as rs
from . import settings as st
from . import targets as tg
from .edits import current_value, same_value, suggest_diff
from .rules import CONFIG, INFO_YAML, Context, Fix, build_context, propose

#: bump when a key of :meth:`Diagnosis.to_dict` changes meaning
SCHEMA_VERSION = 1

#: things worth knowing about a check, when there is no rule with a better answer
CHECK_ADVICE = {
    "Checker.MagicDRC": "Open the Magic DRC report. Many errors in one spot usually point "
                        "to a macro or the power grid.",
    "Checker.KLayoutDRC": "Open the KLayout DRC report and see whether Magic agrees.",
    "Checker.PowerGridViolations": "Some power grid nodes are not connected. LibreLane "
                                   "says you may ignore this if LVS passes.",
    "Checker.KLayoutDensity": "Some layer has too much or too little metal. Check that "
                              "fill was inserted.",
    "Checker.NetlistAssignStatements": "The netlist still contains assign statements. A "
                                       "port wired straight to another port causes this.",
}


@dataclass
class Diagnosis:
    run_dir: str
    status: str  # runstate.*: passed | failed_checks | aborted | not_started | not_a_run
    verdict: str  # gates.*: clean | violations | incomplete
    headline: str
    target: str = tg.GENERIC
    tiles: Optional[str] = None
    pdk: Optional[str] = None
    librelane_version: Optional[str] = None
    stopped_step: Optional[str] = None  # step directory name
    stopped_step_id: Optional[str] = None  # LibreLane step id
    failed_checks: list[gt.GateResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[ev_mod.ToolError] = field(default_factory=list)
    error_count: int = 0  # of them all, if the list was cut
    earlier_errors: list[ev_mod.ToolError] = field(default_factory=list)
    log_path: Optional[str] = None  # relative to run_dir
    log_tail: list[str] = field(default_factory=list)
    peak_memory: Optional[str] = None
    placement_util_pct: Optional[float] = None
    fixes: list[Fix] = field(default_factory=list)
    diffs: dict[str, str] = field(default_factory=dict)  # fix name -> unified diff
    advice: list[str] = field(default_factory=list)
    #: the author's settings that act on what failed and that no fix mentions
    settings: list[str] = field(default_factory=list)
    run_time: Optional[str] = None  # when the run started, local time
    #: project files that changed since then, so the run does not show what they do now
    newer_files: list[str] = field(default_factory=list)
    #: settings in the config file that this run certainly did not have
    config_changes: list[str] = field(default_factory=list)
    #: what to check in the design or the config although no check of LibreLane fails for it
    doubts: list[str] = field(default_factory=list)
    #: what changed since the run before this one, if that failed in the same way
    since_last_run: str = ""
    #: without a run: what the project files say (a preflight.Preflight)
    project: Optional[Any] = None

    @property
    def failed(self) -> bool:
        return self.status in (rs.FAILED_CHECKS, rs.ABORTED, rs.NOT_STARTED) \
            or self.verdict == gt.VIOLATIONS

    @property
    def is_run(self) -> bool:
        return self.status != rs.NOT_A_RUN

    def to_dict(self) -> dict[str, Any]:
        """Stable, compact JSON for scripts and agents."""
        d: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION, "run_dir": self.run_dir,
            "status": self.status, "verdict": self.verdict, "headline": self.headline,
            "target": self.target, "tiles": self.tiles, "pdk": self.pdk,
            "librelane_version": self.librelane_version,
            "stopped_step": self.stopped_step, "stopped_step_id": self.stopped_step_id,
            "failed_checks": [g.to_dict() for g in self.failed_checks],
            "warnings": self.warnings,
            "errors": [e.to_dict() for e in self.errors],
            "earlier_errors": [e.to_dict() for e in self.earlier_errors],
            "log_path": self.log_path, "log_tail": self.log_tail,
            "peak_memory": self.peak_memory,
            "placement_util_pct": self.placement_util_pct,
            "fixes": [f.to_dict() | ({"diff": self.diffs[f.name]}
                                     if f.name in self.diffs else {})
                      for f in self.fixes],
            "advice": self.advice, "settings": self.settings,
            "run_time": self.run_time, "newer_files": self.newer_files,
            "config_changes": self.config_changes,
            "error_count": self.error_count if self.error_count > len(self.errors) else None,
            "since_last_run": self.since_last_run or None, "doubts": self.doubts,
            "preflight": self.project.to_dict() if self.project else None,
        }
        return {k: v for k, v in d.items() if v not in (None, [], {})}


def stale_note(d: Diagnosis) -> str:
    """Said right after the headline: a run from before the last edit explains nothing
    about it, and when LibreLane rejects a config it leaves no new run behind."""
    if not d.config_changes:
        return ""
    return (f"The config has changed since this run ({_some(d.config_changes)}), so the run does "
            "not show what the project does now. If you ran LibreLane after that change, it "
            "stopped before it made a new run, and the reason is in its own output.")


def _run_before(run_dir: Path, state: rs.RunState) -> Optional[rs.RunState]:
    """The newest older run of the same design and PDK beside this one."""
    if run_dir.resolve().parent.name != "runs":
        return None
    try:
        mine = rs.run_mtime(run_dir)
        older = sorted(((t, p.name, p) for p in run_dir.resolve().parent.iterdir()
                        if p.name != run_dir.resolve().name and p.is_dir()
                        and (t := rs.run_mtime(p)) < mine), reverse=True)
    except OSError:
        return None
    for _, _, p in older[:5]:
        before = rs.inspect_run(p)
        if before.resolved and all(before.resolved.get(k) == state.resolved.get(k)
                                   for k in ("DESIGN_NAME", "PDK")):
            return before
    return None


def _compare(d: Diagnosis, state: rs.RunState, before: rs.RunState) -> None:
    """If the run before failed in the same way: what was changed since, and what that did.
    A fix that asks for more of a change that did little goes last."""
    changed = [k for k, v in state.resolved.items() if k in before.resolved
               and st.plain_value(v) and st.plain_value(before.resolved[k])
               and not same_value(v, before.resolved[k])]
    if not changed:
        return
    if state.status == rs.ABORTED:
        code = d.errors[0].code if d.errors else None
        if before.status != rs.ABORTED or before.aborted_step is None or not code \
                or before.aborted_step.step_id != d.stopped_step_id:
            return
        old = ev_mod.collect(before).errors
        if not old or old[0].code != code:
            return
        same, result = f"stopped at the same error, {code}", ""
        # with a number in it, the message shows whether anything moved
        little = old[0].message == d.errors[0].message and bool(re.search(r"\d", old[0].message))
        effect = "The numbers in the error are the same, so that had no effect on it." if little else ""
    else:
        was = {r.check: r for r in gt.evaluate(before.metrics(), before.resolved)
               if r.status == gt.FAIL}
        both = [(was[r.check], r) for r in d.failed_checks if r.check in was]
        if before.status == rs.ABORTED or not both:
            return
        a, b = both[0]
        same = f"failed for {b.label} too"
        if a.worst_slack_ns is not None and b.worst_slack_ns is not None:
            x, y = -a.worst_slack_ns, -b.worst_slack_ns
            was_, now_ = f"{-x:.3f}", f"{-y:.3f}"
            result = (f", and the worst slack stayed at {now_} ns" if was_ == now_
                      else f", and the worst slack went from {was_} to {now_} ns")
        elif gt.is_number(a.value) and gt.is_number(b.value):
            x, y = a.value, b.value
            result = (f", and the count stayed at {gt.format_count(y)}" if x == y else
                      f", and the count went from {gt.format_count(x)} to {gt.format_count(y)}")
        else:
            return
        little = y > 0.9 * x > 0
        effect = ("That made it worse." if y > 1.02 * x else "That did little or nothing.") \
            if little else ""
    went = [f"{k} went from {st.show(before.resolved[k])} to {st.show(state.resolved[k])}"
            for k in changed[:3]]
    d.since_last_run = (
        f"The run before this one ({before.run_dir.name}) {same}. Since then " + ", ".join(went)
        + (f" and {len(changed) - 3} more settings changed" if changed[3:] else "") + result + "."
        + (f" {effect} More of the same is unlikely to help."
           if little and len(changed) <= 3 else ""))
    if little and len(changed) <= 3:
        d.fixes.sort(key=lambda f: bool(f.changes) and set(f.changes) <= set(changed)
                     and not f.questions_setting)


def _some(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


#: the clock of a file system can be this coarse, and a script can write config and run at once
_SAME_TIME_S = 2.0


def newer_files(run_dir: Path, tgt: tg.Target, resolved: dict[str, Any]) -> list[str]:
    """The config and source files that are newer than the run. Their content may be the
    same: a checkout renews the times."""
    root = tgt.repo_root
    try:
        started = (run_dir / "resolved.json").stat().st_mtime + _SAME_TIME_S
        top = root.resolve() if root else None
    except OSError:
        return []
    if top is None:
        return []
    files = [tgt.config_path()]
    for key in ("VERILOG_FILES", "VHDL_FILES", "PNR_SDC_FILE", "SIGNOFF_SDC_FILE",
                "FALLBACK_SDC_FILE", "IO_PIN_ORDER_CFG", "PDN_CFG", "MACRO_PLACEMENT_CFG"):
        value = resolved.get(key)
        for v in (value if isinstance(value, list) else [value])[:500]:
            files.append(st.find_file(v, top))
    out = []
    for f in files:
        try:
            if f is None or not f.is_file() or f.stat().st_mtime <= started:
                continue
            name = str(f.resolve().relative_to(top))
        except (OSError, ValueError):
            continue
        if name not in out:
            out.append(name)
    return out


def _run_time(run_dir: Path) -> Optional[str]:
    try:
        t = (run_dir / "resolved.json").stat().st_mtime
        return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return None


#: what a step or a check is about, so which settings can be behind it
_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("resizertimingpostcts", (st.PLACE, st.REPAIR, st.SETUP, st.HOLD)),
    ("resizertimingpostgrt", (st.PLACE, st.ROUTED_REPAIR, st.SETUP, st.HOLD)),
    ("repairdesign", (st.PLACE, st.SLEW)), ("globalplacement", (st.CORE, st.SPREAD)),
    ("placement", (st.CORE, st.PLACE)), ("floorplan", (st.CORE,)),
    ("generatepdn", (st.CORE, st.POWER)), ("globalrouting", (st.CORE, st.ROUTE, st.GLOBAL_ROUTE)),
    ("detailedrouting", (st.ROUTE, st.DETAILED_ROUTE)),
    ("trdrc", (st.ROUTE, st.DETAILED_ROUTE)), ("openroad-cts", (st.PLACE, st.HOLD)),
    ("setupviolations", (st.SETUP,)), ("holdviolations", (st.HOLD,)),
    ("maxslew", (st.SLEW,)), ("maxcap", (st.SLEW,)),
    ("powergrid", (st.POWER, st.LAYOUT)), ("disconnectedpins", (st.POWER,)),
    ("irdrop", (st.POWER,)), ("lvs", (st.LAYOUT, st.POWER)), ("drc", (st.LAYOUT,)),
    ("xor", (st.LAYOUT,)), ("magic-", (st.VIEWS,)), ("klayout-", (st.VIEWS,)),
)


def _settings(state: rs.RunState, d: Diagnosis, ctx: Context) -> list[str]:
    """The author's settings that act on what failed, minus those a fix already names."""
    names = [r.check.replace(".", "-").lower() for r in d.failed_checks]
    step = state.aborted_step
    if step is not None:
        names.append(step.name)
    topics = {t for n in names for part, ts in _TOPICS if part in n for t in ts}
    slew = ("Checker.MaxSlewViolations", "Checker.MaxCapViolations")
    if not topics and any(g.check in slew and g.status == gt.WARN for g in ctx.gates):
        # Not enforced, but a step that was left out makes them more than a detail.
        return [c.text for c in ctx.changed(st.SLEW) if c.setting.worse == st.OFF]
    said = " ".join(f"{f.title} {f.why}" for f in d.fixes)
    out = [c.text for c in ctx.changed(*topics) if c.key not in said] \
        if topics else []
    if step is not None and not d.fixes and not out and not step.is_checker:
        root = ctx.target.repo_root
        out = [f"{k} is {ev_mod.shorten(st.show(v), root.resolve() if root else None)}." for k, v
               in st.other_keys(rs.load_json(step.path / "config.json"), ctx.target)]
    return out[:6]


def _checker_dir(check: str) -> str:
    return "-" + check.replace(".", "-").lower()


def run_gates(state: rs.RunState, evidence: ev_mod.Evidence,
              metrics: Optional[dict[str, Any]] = None) -> list[gt.GateResult]:
    """The gate results of a run, reconciled with what its checkers actually did.

    * In a run that stopped early only the checkers that were reached count: timing
      numbers from half-way through are not signoff numbers.
    * ``error.log`` fills in checks whose metric is missing (a partial artifact).
    * A checker that never finished did fail, whatever the metric says.
    * Zero timing violations count only if signoff timing looked at the design.
    """
    results = gt.evaluate(state.metrics() if metrics is None else metrics, state.resolved)
    if state.status == rs.ABORTED:
        for r in results:
            if not any(s.name.endswith(_checker_dir(r.check)) for s in state.steps):
                r.status, r.value = gt.NOT_REPORTED, None
                r.corners, r.other_corners, r.worst_slack_ns, r.note = [], [], None, ""
    by = {r.check: r for r in results}
    for c in evidence.error_log.checks:
        r = by[c.check]
        if r.status == gt.NOT_REPORTED:
            r.status, r.value = gt.FAIL, c.value
    raised = list(state.deferred_steps)
    if state.aborted_step is not None:
        raised.append(state.aborted_step)
    for step in raised:
        if not step.is_checker:
            continue
        hit = next((r for r in results if step.name.endswith(_checker_dir(r.check))), None)
        if hit is None:
            check = step.step_id or step.name
            results.append(gt.GateResult(check, _plain_check_name(check), "", gt.FAIL))
        elif hit.status != gt.FAIL:
            hit.status = gt.FAIL
    blind = "" if state.status == rs.ABORTED else _blind_spot(evidence)
    for r in results:
        if blind and r.check in (gt.SETUP_CHECK, gt.HOLD_CHECK):
            gt.set_untimed(r, blind)
    supply = None if state.status == rs.ABORTED else doubts.macro_power(state.resolved)
    if supply and by.get(gt.LVS_CHECK):
        # The netlist that LVS compares with has the same mistake.
        gt.set_untimed(by[gt.LVS_CHECK], f"{supply.instance} {supply.says}, and LVS cannot see it")
    return results


def _blind_spot(evidence: ev_mod.Evidence) -> str:
    n = evidence.coverage.unclocked
    if n:
        return (f"{n} register clock pins have no clock, so nothing checks their timing" if n > 1
                else "1 register clock pin has no clock, so nothing checks its timing")
    if evidence.untimed_macros:
        inst, macro = next(iter(evidence.untimed_macros.items()))
        more = len(evidence.untimed_macros) - 1
        return (f"{macro} has no timing model at some corner, so nothing checks the paths through "
                f"{inst}" + (f" and {more} more" if more else ""))
    if evidence.no_register_ends:
        return "not one path that ends in a register was checked"
    if evidence.ideal_clocks:
        return (f"signoff timed {', '.join(evidence.ideal_clocks)} as an ideal clock, without the "
                "delay and skew of the real clock tree")
    return ""


def run_verdict(state: rs.RunState, results: list[gt.GateResult]) -> str:
    """The signoff verdict. A run that LibreLane failed is never clean, even if no check
    that we know of says why."""
    verdict = gt.verdict(results)
    return gt.INCOMPLETE if state.failed and verdict == gt.CLEAN else verdict


def _plain_check_name(check: str) -> str:
    name = check.split(".", 1)[-1]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower()


def _no_run(path: Path, target: str, root: Optional[Path]) -> Diagnosis:
    """LibreLane makes the run directory only after it has accepted the config, so a
    project without one often has the reason in its own files."""
    from . import preflight as pf  # which imports this module

    d = Diagnosis(str(path), rs.NOT_A_RUN, gt.INCOMPLETE,
                  f"{path} is not a LibreLane run directory.",
                  advice=["Point at runs/<tag>, the directory that holds resolved.json and the "
                          "numbered step directories."])
    if root is None:
        inside = next((p for p in (path, *path.parents[:2]) if p.name == "runs"), None)
        root = inside.parent if inside is not None else path
        root = root.parent if root.name == "librelane" else root
    if target in ("", "auto") and pf.find_config(root) \
            and not (root / "src" / "config.json").exists() \
            and pf.detect_project(root) == tg.TINYTAPEOUT:
        target = tg.GENERIC  # it has an info.yaml, but its config is one for LibreLane itself
    pre = pf.preflight(root, target)
    if not pre.is_project:
        return d
    d.project, d.target = pre, pre.target
    found = pre.stoppers
    if found:
        sure = found[0].level == pf.ERROR
        d.headline = ("There is no LibreLane run here. "
                      + ("An error in the project files stops a run before it starts: "
                         if sure else "A possible reason: ")
                      + f"{found[0].message} ({found[0].where}).")
        d.advice = []
    else:
        d.headline = "There is no LibreLane run here."
        d.advice = ["If LibreLane was started, it stopped before it made a run directory. The "
                    "reason is in the last lines that it printed."]
    return d


def diagnose(run_dir: str | Path, target: str = "auto",
             repo_root: Optional[str | Path] = None) -> Diagnosis:
    """Explain one run directory. Never raises on partial or damaged input."""
    run_dir = Path(run_dir)
    state = rs.inspect_run(run_dir)
    if state.status == rs.NOT_A_RUN:
        return _no_run(run_dir, target, Path(repo_root) if repo_root else None)

    tgt = tg.detect(run_dir, state.resolved, target,
                    Path(repo_root) if repo_root else None)
    evidence = ev_mod.collect(state)
    metrics = state.metrics()
    results = run_gates(state, evidence, metrics)
    ctx = build_context(state, evidence, results, tgt)
    d = Diagnosis(
        str(run_dir), state.status, run_verdict(state, results), "",
        target=tgt.key, tiles=tgt.tiles, pdk=state.pdk,
        librelane_version=state.librelane_version,
        failed_checks=[r for r in results if r.status in gt.BAD],
        errors=evidence.errors, error_count=evidence.error_count,
        earlier_errors=evidence.earlier,
        peak_memory=evidence.peak_memory, log_path=evidence.log_path,
        placement_util_pct=evidence.placement_util_pct,
    )
    d.run_time = _run_time(run_dir)
    d.newer_files = newer_files(run_dir, tgt, state.resolved)
    config = tgt.config_path()
    if config and any(f == config.name or f.endswith("/" + config.name) for f in d.newer_files):
        d.config_changes = st.config_drift(config, state.resolved)
    if state.status == rs.NOT_STARTED:
        d.headline = "LibreLane stopped before its first step."
        d.advice.append("There is nothing in the run directory to read. The reason is in "
                        "the output of the command that started LibreLane: usually a "
                        "missing source file, a wrong top module or a bad config key.")
        d.errors = [ev_mod.ToolError(x) for x in evidence.error_log.other[:5]]
        d.error_count = len(evidence.error_log.other)
        return d

    if state.status == rs.ABORTED:
        step = state.aborted_step
        if step is not None:
            d.stopped_step, d.stopped_step_id = step.name, step.step_id
        # A message that was understood makes the raw tail noise.
        if not d.errors and not (step and step.is_checker):
            d.log_tail = evidence.tail
        if not d.errors and evidence.error_log.other:
            d.errors = [ev_mod.ToolError(x) for x in evidence.error_log.other[:5]]
            d.error_count = len(evidence.error_log.other)
    _show_findings(d, state, evidence)
    d.fixes = propose(ctx)
    d.doubts = doubts.find(state, tgt.repo_root)
    d.settings = _settings(state, d, ctx)
    d.warnings = _warnings(results, metrics, state)
    if d.failed:
        d.warnings += [f"{e.text.rstrip('.')}. That is from an earlier step and did not stop the "
                       "flow." for e in d.earlier_errors[:3]]
        d.warnings += [f"error.log also has a line from {name}: {line}"
                       for name, line in evidence.elsewhere[:1]]
        before = _run_before(run_dir, state)
        if before is not None:
            _compare(d, state, before)
    if d.newer_files and not d.config_changes:
        d.warnings.append(f"{_some(d.newer_files)} {'are' if d.newer_files[1:] else 'is'} newer "
                          "than this run. After a change to the content, the run does not show it.")
    loose = evidence.coverage.unconstrained
    if loose and not evidence.coverage.unclocked and not any(f.name in (
            "false_path_too_wide", "no_timed_paths") for f in d.fixes):
        d.warnings.append(f"{loose} endpoint{'s have' if loose > 1 else ' has'} no timing "
                          "constraint, so no check covers "
                          f"{'them' if loose > 1 else 'it'}. That is right for a false path. "
                          "checks.rpt of the signoff timing step names "
                          f"{'them' if loose > 1 else 'it'}.")
    d.headline = _headline(state, d, results, evidence)
    covered = {f.name for f in d.fixes}
    for r in d.failed_checks:
        if r.note:
            d.advice.append(f"{r.check}: {r.note}.")
        if r.check in CHECK_ADVICE and not covered:
            d.advice.append(CHECK_ADVICE[r.check])
    skipped = any(f.name.startswith("check_setting_run_") for f in d.fixes)
    if state.status == rs.ABORTED and not d.errors and not d.failed_checks and not skipped:
        if evidence.tail and not evidence.crash_line:
            d.advice.append(
                "Look at the last lines of the log above. A process that ran out of memory or hit "
                "the CI job's time limit leaves no message.")
        else:
            d.advice.append(
                "The tool stopped without an error message. Common reasons are running out "
                "of memory and hitting the CI job's time limit."
                + (f" It had used {evidence.peak_memory} at its peak."
                   if evidence.peak_memory else ""))
    _attach_diffs(d, tgt, state.resolved)
    return d


def _show_findings(d: Diagnosis, state: rs.RunState, evidence: ev_mod.Evidence) -> None:
    """For a failed check, the errors are what the step that counted wrote."""
    if state.status == rs.ABORTED and not (state.aborted_step and state.aborted_step.is_checker):
        return
    checks = [r.check for r in d.failed_checks if r.check in evidence.findings]
    if not checks:
        return
    d.errors = [e for c in checks for e in evidence.findings[c]]
    d.error_count = len(d.errors)
    d.log_tail = []
    d.log_path = evidence.finding_logs[checks[0]]


def _warnings(results: list[gt.GateResult], metrics: dict[str, Any],
              state: rs.RunState) -> list[str]:
    out = []
    for r in results:
        if r.status == gt.WAIVED:
            out.append(f"{r.text}: {r.control} stops this from failing the run, but it is "
                       "still there.")
        elif r.status in (gt.WARN, gt.NOT_REPORTED) and r.other_corners:
            if r.check in ("Checker.SetupViolations", "Checker.HoldViolations"):
                out.append(f"{r.text} at {', '.join(r.other_corners)}, which this flow "
                           "does not enforce.")
            else:  # off by default, on every design
                per = gt.by_corner(metrics, r.metric)
                worst = max(r.other_corners, key=lambda c: per.get(c, 0))
                out.append(f"{r.text} at {worst}. LibreLane does not enforce these unless "
                           f"{r.control} is set.")
        elif r.status == gt.WARN and r.note:
            out.append(f"{r.text}: {r.note}.")
    if state.status != rs.ABORTED:
        ant = next(r for r in results if r.check == gt.ANTENNA)
        if ant.status == gt.UNCHECKED:
            out.append(f"{ant.text}. LibreLane does not fail for these.")
        elif ant.value is None and state.steps:
            out.append("No antenna result was reported.")
    return out


def _headline(state: rs.RunState, d: Diagnosis, results: list[gt.GateResult],
              evidence: ev_mod.Evidence) -> str:
    failed = [r for r in results if r.status == gt.FAIL]
    if state.status == rs.ABORTED:
        step = state.aborted_step
        if step is None:
            last = state.steps[-1].name if state.steps else "?"
            return f"The run ends after {last}, with no error and no final results."
        where = d.stopped_step_id or step.name
        if step.is_checker:
            mine = next((r for r in failed if step.name.endswith(_checker_dir(r.check))
                         or r.check == step.step_id), None)
            return f"The flow stopped at {where}" + (f": {mine.text}." if mine else ".")
        if d.errors:
            n = max(len(d.errors), d.error_count)
            more = f" (and {n - 1} more)" if n > 1 else ""
            return f"The flow stopped at {where}: {_sentence(d.errors[0].text)}{more}"
        if evidence.crash_line:
            return f"The flow stopped at {where}: the tool crashed."
        last = evidence.tail[-1].strip() if evidence.tail else ""
        if re.match(r"[A-Z][a-z]+ [a-z]+ [a-z]+", last):  # words, not a row of a table
            return (f"The flow stopped at {where}. No line of its log is marked as an error. It "
                    f"ends with: {_sentence(last)}")
        return f"The flow stopped at {where} without an error message."
    if failed:
        n = len(failed)
        return (f"The flow ran to the end, but {n} check{'s' if n != 1 else ''} failed: "
                + "; ".join(r.text for r in failed) + ".")
    if state.status == rs.FAILED_CHECKS:
        return "The flow ran to the end but LibreLane reported a failure."
    if d.verdict == gt.VIOLATIONS:
        waived = [r for r in d.failed_checks if r.status == gt.WAIVED]
        if not waived:
            return ("The flow finished, but it left "
                    + "; ".join(r.text for r in d.failed_checks) + ".")
        return ("The flow passed only because checks were turned off or narrowed: "
                + "; ".join(r.text for r in waived) + ".")
    if d.verdict == gt.INCOMPLETE:
        lvs = next((r for r in results if r.check == gt.LVS_CHECK
                    and r.status == gt.NOT_REPORTED and r.note), None)
        if lvs:
            return f"The flow finished, but {lvs.note}."
        notes = [r.note for r in results if r.status == gt.NOT_REPORTED and r.note
                 and r.check in (gt.SETUP_CHECK, gt.HOLD_CHECK)]
        if notes:
            rest = [m for m in gt.missing_evidence(results)
                    if m not in {r.label for r in results if r.note}]
            return ("The flow finished, but its timing was not really checked: "
                    + "; ".join(dict.fromkeys(notes)) + "."
                    + (f" There is also no result for {', '.join(rest)}." if rest else ""))
        return ("No check failed, but there is no result for "
                + ", ".join(gt.missing_evidence(results)) + ".")
    loose = [r.label for r in results if r.status == gt.WARN and r.other_corners
             and r.check in ("Checker.SetupViolations", "Checker.HoldViolations")]
    if not loose and any(r.status == gt.WARN and r.other_corners for r in results):
        return "The flow finished and every enforced check passed."
    if loose:
        return ("The flow finished and every enforced check passed, but there are "
                f"{' and '.join(loose)} at corners that this flow does not enforce.")
    return "The flow finished and signoff is clean."


def _sentence(s: str) -> str:
    return s if s.endswith((".", "!", "?", "…")) else s + "."


def _attach_diffs(d: Diagnosis, tgt: tg.Target, resolved: dict[str, Any]) -> None:
    """Show each fix as a diff, unless the file no longer says what the run used: with an
    override, another config file or an edit since, the diff would contradict the fix."""
    for f in d.fixes:
        if f.kind == CONFIG:
            path, label, used = tgt.config_path(), tgt.config_file, resolved
        elif f.kind == INFO_YAML and tgt.repo_root:
            path, label, used = tgt.repo_root / "info.yaml", "info.yaml", {"tiles": tgt.tiles}
        else:
            continue
        if path is None or not f.changes:
            continue
        stale = False
        for key in f.changes:
            now, then = current_value(path, key), used.get(key)
            if now is None or then is None or same_value(now, then):
                continue
            stale = True
            if "::" not in str(now):  # an expression, which the run evaluated
                note = (f"{label} sets {key} to {now}, but this run used {then}, so there is "
                        "no diff for it.")
                if note not in d.advice:
                    d.advice.append(note)
        diff = None if stale else suggest_diff(path, f.changes, label,
                                               nested=f.kind == INFO_YAML)
        if diff:
            d.diffs[f.name] = diff


# --------------------------------------------------------------- output

_EVIDENCE_TEXT = {
    "measured": "this kind of fix worked on another design that we hardened",
    "observed": "this kind of fix worked in a public project",
    "documented": "from the LibreLane or OpenROAD source",
    "inferred": "reasoned from the message, not tested",
}


def _where_to_edit(f: Fix, d: Diagnosis) -> str:
    if f.kind == INFO_YAML:
        return "info.yaml"
    return {tg.TINYTAPEOUT: "src/config.json", tg.WAFER_SPACE: "librelane/config.yaml"
            }.get(d.target, "your LibreLane config")


def to_text(d: Diagnosis) -> str:
    """For a terminal."""
    out = [_plain(d.headline)]
    meta = [x for x in (d.pdk, d.librelane_version and f"LibreLane {d.librelane_version}",
                        d.target != tg.GENERIC and tg.Target(d.target).title,
                        d.tiles and f"{d.tiles} tiles") if x]
    if meta:
        out.append("  " + _plain(", ".join(str(x) for x in meta)))
    for note in (stale_note(d), d.since_last_run):
        if note:
            out += ["", _plain(note)]
    if _list_errors(d):
        out += ["", "Errors:"] + [f"  {_plain(e.text)}" for e in d.errors[:8]]
        if _more_errors(d):
            out.append(f"  and {_more_errors(d)} more")
    if d.doubts:
        out += ["", _DOUBTS_TITLE + ":"] + [f"  {_plain(x)}" for x in d.doubts]
    if d.log_tail:
        out += ["", "Last lines of the log:"] + [f"  {_plain(x)}" for x in d.log_tail[-12:]]
    for i, f in enumerate(d.fixes, 1):
        out += ["", f"Fix {i}: {_plain(f.title)}", f"  {_plain(f.why)}"]
        if f.caution:
            out.append(f"  Note: {_plain(f.caution)}")
        out.append(f"  Evidence: {_EVIDENCE_TEXT[f.evidence]}.")
        if f.name in d.diffs:
            out += [f"    {_plain(x)}" for x in d.diffs[f.name].splitlines()]
    if d.settings:
        out += ["", _SETTINGS_TITLE + ":"] + [f"  {_plain(x)}" for x in d.settings]
    if d.advice:
        out += [""] + [_plain(a) for a in d.advice]
    if d.warnings:
        out += ["", "Also:"] + [f"  {_plain(w)}" for w in d.warnings]
    if d.failed and not d.fixes and d.is_run and d.status != rs.NOT_STARTED:
        out += ["", "No known fix matches this failure."]
    if d.project:
        from .preflight import to_text as project_text

        out += ["", project_text(d.project).rstrip("\n")]
    if d.log_path:
        out += ["", _plain(f"Full log: {Path(d.run_dir) / d.log_path}")]
    elif d.run_time:
        out += ["", _plain(f"Run: {d.run_dir}, started {d.run_time}")]
    return "\n".join(out) + "\n"


_DOUBTS_TITLE = "Check this, no signoff check covers it"
_SETTINGS_TITLE = "Your settings that act here"


def _list_errors(d: Diagnosis) -> bool:
    """One error of a tool is in the headline already. What a check objects to is not."""
    return len(d.errors) > 1 or bool(d.errors) and (
        d.status != rs.ABORTED or "-checker-" in (d.stopped_step or ""))


def _more_errors(d: Diagnosis) -> int:
    return max(len(d.errors), d.error_count) - min(len(d.errors), 8)


def _plain(s: str) -> str:
    """Drop control characters, so a log line cannot drive the reader's terminal or
    show its text in another order."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "",
                  str(s)).replace("\n", " ")


def _code(s: str) -> str:
    """Inline code that its content cannot break out of."""
    return "`" + _plain(s).replace("`", "'") + "`"


def _md(s: str) -> str:
    """Plain text for Markdown: no markup, links, HTML or mentions from log text."""
    s = _plain(s)
    s = re.sub(r"([\\`*{}\[\]<>|#~]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9]))", r"\\\1", s)
    s = re.sub(r"(?i)(?<=www)(?=\.)|(?<=:)(?=//)", "\u200b", s)  # GitHub links bare addresses
    return s.replace("@", "@\u200b")


def _fence(lines: list[str], lang: str = "") -> list[str]:
    body = [_plain(x) for x in lines]
    longest = max((len(m) for x in body for m in re.findall(r"`+", x)), default=0)
    tick = "`" * max(3, longest + 1)
    return [tick + lang, *body, tick]


def to_markdown(d: Diagnosis, title: str = "LibreLane doctor") -> str:
    """A GitHub job summary: the answer first, then the evidence."""
    icon = "❌" if d.failed else ("⚠️" if d.verdict != gt.CLEAN else "✅")
    out = [f"## {icon} {_md(title)}", "", _md(d.headline)]
    for note in (stale_note(d), d.since_last_run):
        if note:
            out += ["", f"**Note:** {_md(note)}"]
    if _list_errors(d):
        out += ["", "**Errors**", ""] + [f"- {_code(e.text)}" for e in d.errors[:8]]
        if _more_errors(d):
            out.append(f"- and {_more_errors(d)} more")
    if d.doubts:
        out += ["", f"**{_DOUBTS_TITLE}**", ""] + [f"- {_md(x)}" for x in d.doubts]
    for i, f in enumerate(d.fixes, 1):
        out += ["", f"### Fix {i}: {_md(f.title)}", "", _md(f.why)]
        if f.caution:
            out += ["", f"**Note:** {_md(f.caution)}"]
        if f.name in d.diffs:
            out += ["", *_fence(d.diffs[f.name].splitlines(), "diff")]
        elif f.kind == CONFIG and f.changes:
            import json
            out += ["", f"In {_code(_where_to_edit(f, d))}:", "",
                    *_fence([f"{json.dumps(k)}: {json.dumps(v)}"
                             for k, v in f.changes.items()], "json")]
        src = f" ([source]({f.source}))" if f.source.startswith("https://") else ""
        out += ["", f"<sub>Evidence: {_EVIDENCE_TEXT[f.evidence]}{src}.</sub>"]
    if d.failed and not d.fixes and d.is_run and d.status != rs.NOT_STARTED:
        out += ["", "No known fix matches this failure."]
    if d.settings:
        out += ["", f"**{_SETTINGS_TITLE}**", ""] + [f"- {_md(x)}" for x in d.settings]
    for a in d.advice:
        out += ["", _md(a)]
    if d.warnings:
        out += ["", "**Also**", ""] + [f"- {_md(w)}" for w in d.warnings]
    if d.log_tail:
        out += ["", "<details><summary>Last lines of the log</summary>", "",
                *_fence(d.log_tail), "", "</details>"]
    meta = []
    if d.stopped_step:
        meta.append(f"step {_code(d.stopped_step)}")
    if d.log_path:
        meta.append(f"log {_code(d.log_path)}")
    if d.pdk:
        meta.append(_md(d.pdk))
    if d.librelane_version:
        meta.append(f"LibreLane {_md(d.librelane_version)}")
    if d.project:
        from .preflight import to_markdown as project_markdown

        out += ["", project_markdown(d.project, heading=False).rstrip("\n")]
    if meta:
        out += ["", "<sub>" + " · ".join(meta) + "</sub>"]
    return "\n".join(out) + "\n"


def github_annotation(d: Diagnosis) -> str:
    """One workflow command, so the answer shows on the pull request's checks page."""
    level = "error" if d.failed else (
        "notice" if d.verdict == gt.CLEAN and not d.doubts else "warning")
    text = d.headline
    if d.config_changes:
        text += f" (The config has changed since this run: {_some(d.config_changes)}.)"
    if d.fixes:
        text += f" Fix: {d.fixes[0].title}"
    elif d.doubts:
        text += f" Check this: {d.doubts[0]}"
    text = _plain(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::{level} title=LibreLane doctor::{text}"
