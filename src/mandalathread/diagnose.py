"""Explain why a LibreLane run failed, from the run directory alone.

``mandalathread diagnose <run_dir>`` is the CI-facing entry point: point it at the
``runs/<tag>`` directory a failed job left behind (or uploaded as an artifact)
and it says which step stopped the flow, which signoff checks failed and why,
and the config change MandalaThread's recipes would make. No LibreLane install,
no PDK and no re-run are needed: it reads files the flow already wrote.

Everything here is keyed to what LibreLane 3.0.4 actually writes. The source
lines are cited so a version bump can be re-checked against them:

* ``error.log`` holds only ERROR-level records, message text only (the file
  handler has no formatter; ``flows/flow.py`` start()).
* A step writes ``state_in.json`` and ``config.json`` (with ``meta.step``, the
  step id) before it runs, and ``state_out.json`` and ``runtime.txt`` only
  when it finishes (``steps/step.py`` start()). So the step that stopped the
  flow is the one with a ``state_in.json`` and no ``state_out.json`` — not
  simply the last directory.
* Step directories are ``<zero-padded ordinal>-<slugified step id>``
  (``flows/flow.py`` dir_for_step).
* A metric checker logs ``"<value> <description> found."``, with
  ``" - deferred"`` appended when the error is deferred to the end of the flow
  (``steps/checker.py`` MetricChecker.run). Deferred errors let the flow run
  on, so ``final/`` is still written (``flows/sequential.py``).
* Timing checkers raise their deferred error without logging it, so setup,
  hold, slew and cap failures are recovered from ``final/metrics.json`` and
  the ``*_VIOLATION_CORNERS`` wildcards in ``resolved.json``.
* A failed subprocess logs ``"Subprocess had a non-zero exit."``, the last
  lines of output and ``"Full log file: '<path>'"`` (``steps/step.py``
  run_subprocess). OpenROAD errors arrive as ``"[CODE] message"``
  (``steps/openroad_alerts.py``).
"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from .flow import classify_flow_error
from .models import FlowErrorKind

# LibreLane 3.0.4 steps/checker.py: metric_description -> (checker id, metric,
# the ERROR_ON_* variable that turns the failure into a warning). Copied from
# that file; tests/test_diagnose.py re-checks it against a LibreLane source tree
# when one is available.
CHECKERS: dict[str, tuple[str, str, Optional[str]]] = {
    "Unmapped Yosys instances": (
        "Checker.YosysUnmappedCells", "design__instance_unmapped__count",
        "ERROR_ON_UNMAPPED_CELLS"),
    "Yosys check errors": (
        "Checker.YosysSynthChecks", "synthesis__check_error__count",
        "ERROR_ON_SYNTH_CHECKS"),
    "Routing DRC errors": (
        "Checker.TrDRC", "route__drc_errors", "ERROR_ON_TR_DRC"),
    "Magic DRC errors": (
        "Checker.MagicDRC", "magic__drc_error__count", "ERROR_ON_MAGIC_DRC"),
    "Magic Illegal Overlap errors": (
        "Checker.IllegalOverlap", "magic__illegal_overlap__count",
        "ERROR_ON_ILLEGAL_OVERLAPS"),
    "critical disconnected pins": (
        "Checker.DisconnectedPins", "design__critical_disconnected_pin__count",
        "ERROR_ON_DISCONNECTED_PINS"),
    "Threshold-surpassing long wires": (
        "Checker.WireLength", "route__wirelength__max", "ERROR_ON_LONG_WIRE"),
    "XOR differences": (
        "Checker.XOR", "design__xor_difference__count", "ERROR_ON_XOR_ERROR"),
    "LVS errors": (
        "Checker.LVS", "design__lvs_error__count", "ERROR_ON_LVS_ERROR"),
    "power grid violations (as reported by OpenROAD PSM- you may ignore these "
    "if LVS passes)": (
        "Checker.PowerGridViolations", "design__power_grid_violation__count",
        "ERROR_ON_PDN_VIOLATIONS"),
    "Lint errors": (
        "Checker.LintErrors", "design__lint_error__count",
        "ERROR_ON_LINTER_ERRORS"),
    "Lint warnings": (
        "Checker.LintWarnings", "design__lint_warning__count",
        "ERROR_ON_LINTER_WARNINGS"),
    "Lint Timing Errors": (
        "Checker.LintTimingConstructs", "design__lint_timing_construct__count",
        "ERROR_ON_LINTER_TIMING_CONSTRUCTS"),
    "KLayout DRC errors": (
        "Checker.KLayoutDRC", "klayout__drc_error__count",
        "ERROR_ON_KLAYOUT_DRC"),
    "KLayout density errors": (
        "Checker.KLayoutDensity", "klayout__density_error__count",
        "ERROR_ON_KLAYOUT_DENSITY"),
    "KLayout antenna errors": (
        "Checker.KLayoutAntenna", "klayout__antenna_error__count",
        "ERROR_ON_KLAYOUT_ANTENNA"),
}

# What to look at next for each failed check, in plain words. Only advice that
# follows from what the check measures; config fixes come from the recipes.
CHECK_ADVICE: dict[str, str] = {
    "Checker.MagicDRC": "Open the Magic DRC report in the signoff step's "
                        "reports/ directory; clustered errors usually point at "
                        "one macro or the PDN.",
    "Checker.KLayoutDRC": "Open the KLayout DRC report; compare with Magic DRC "
                          "to see whether both decks agree.",
    "Checker.LVS": "Open the Netgen LVS report; a missing or extra net is "
                   "usually an unconnected pin or a power-pin naming mismatch.",
    "Checker.TrDRC": "Routing left DRC errors; this usually means congestion. "
                     "Lowering FP_CORE_UTIL or PL_TARGET_DENSITY_PCT gives the "
                     "router room.",
    "Checker.DisconnectedPins": "A cell pin is left unconnected after routing; "
                                "check the netlist for floating inputs.",
    "Checker.XOR": "The Magic and KLayout stream-outs differ; usually a "
                   "PDK or macro GDS mismatch rather than a design bug.",
    "Checker.LintErrors": "Fix the Verilator lint errors in the RTL; they are "
                          "listed in the linter step's log.",
    "Checker.LintTimingConstructs": "The RTL uses timing constructs (#delays, "
                                    "initial blocks) that synthesis ignores.",
    "Checker.YosysUnmappedCells": "Synthesis left cells it could not map to "
                                  "the standard-cell library.",
    "Checker.YosysSynthChecks": "Yosys `check` found errors (e.g. multiple "
                                "drivers or combinational loops) in the RTL.",
    "Checker.PowerGridViolations": "OpenROAD PSM found unconnected power grid "
                                   "nodes; LibreLane notes these may be "
                                   "ignored if LVS passes.",
}

# (checker id, metric basename, config var holding the corner wildcards)
TIMING_CHECKERS = (
    ("Checker.SetupViolations", "timing__setup_vio__count",
     "SETUP_VIOLATION_CORNERS"),
    ("Checker.HoldViolations", "timing__hold_vio__count",
     "HOLD_VIOLATION_CORNERS"),
    ("Checker.MaxSlewViolations", "design__max_slew_violation__count",
     "MAX_SLEW_VIOLATION_CORNERS"),
    ("Checker.MaxCapViolations", "design__max_cap_violation__count",
     "MAX_CAP_VIOLATION_CORNERS"),
)

_CHECKER_LINE = re.compile(
    r"^(?P<value>-?[0-9][0-9.eE+-]*) (?P<desc>.+?) found\.(?P<deferred> - deferred)?$")
_ALERT_LINE = re.compile(r"^\[(?P<code>[A-Z]{2,4}-\d{4})\] (?P<msg>.*)$")
_FULL_LOG = re.compile(r"^Full log file: '(?P<path>[^']+)'")
_LAST_LINES = re.compile(r"^Last \d+ line\(s\):$")


@dataclass
class CheckFailure:
    check: str  # LibreLane step id, e.g. Checker.MagicDRC
    metric: str
    value: Optional[float]
    deferred: bool
    config_var: Optional[str]  # ERROR_ON_* switch, or the corner-wildcard var
    advice: str = ""
    corners: list[str] = field(default_factory=list)  # timing checks only


@dataclass
class Diagnosis:
    run_dir: str
    state: str  # clean | failed_checks | aborted | not_a_run
    headline: str
    failed_step: Optional[str] = None  # step directory name
    failed_step_id: Optional[str] = None  # LibreLane step id
    flow_error_kind: Optional[str] = None
    checks: list[CheckFailure] = field(default_factory=list)
    alerts: list[dict[str, str]] = field(default_factory=list)
    subprocess_log: Optional[str] = None
    subprocess_tail: str = ""
    error_lines: list[str] = field(default_factory=list)
    proposed_config: dict[str, Any] = field(default_factory=dict)
    recipe: Optional[str] = None
    next_steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def failed(self) -> bool:
        return self.state in ("failed_checks", "aborted")


# --------------------------------------------------------------- parsing


def parse_error_log(text: str) -> dict[str, Any]:
    """Split a LibreLane ``error.log`` into checker failures, OpenROAD alerts,
    the failed-subprocess block, and everything else."""
    checks: list[CheckFailure] = []
    alerts: list[dict[str, str]] = []
    other: list[str] = []
    sub_log: Optional[str] = None
    tail: list[str] = []
    in_tail = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if in_tail:
            # The tail block runs until the next record LibreLane writes,
            # which in run_subprocess is always the "Full log file" line.
            m = _FULL_LOG.match(line)
            if m:
                sub_log = m.group("path")
                in_tail = False
            else:
                tail.append(raw)
            continue
        if not line.strip():
            continue
        if _LAST_LINES.match(line):
            in_tail = True
            continue
        m = _FULL_LOG.match(line)
        if m:
            sub_log = m.group("path")
            continue
        m = _CHECKER_LINE.match(line)
        if m and m.group("desc") in CHECKERS:
            check, metric, waiver = CHECKERS[m.group("desc")]
            try:
                value: Optional[float] = float(m.group("value"))
            except ValueError:
                value = None
            checks.append(CheckFailure(
                check=check, metric=metric, value=value,
                deferred=bool(m.group("deferred")), config_var=waiver,
                advice=CHECK_ADVICE.get(check, "")))
            continue
        m = _ALERT_LINE.match(line)
        if m:
            alerts.append({"code": m.group("code"), "message": m.group("msg")})
            continue
        other.append(line)
    return {"checks": checks, "alerts": alerts, "subprocess_log": sub_log,
            "subprocess_tail": "\n".join(tail).rstrip(), "other": other}


def step_dirs(run_dir: Path) -> list[Path]:
    return sorted(p for p in run_dir.iterdir()
                  if p.is_dir() and re.match(r"^\d+-", p.name))


def stopped_step(run_dir: Path) -> Optional[Path]:
    """The step that started and never finished, or None if all finished."""
    for p in step_dirs(run_dir):
        if (p / "state_in.json").exists() and not (p / "state_out.json").exists():
            return p
    return None


def step_id(step_dir: Path) -> Optional[str]:
    try:
        cfg = json.loads((step_dir / "config.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    meta = cfg.get("meta") if isinstance(cfg, dict) else None
    return meta.get("step") if isinstance(meta, dict) else None


def _wildcard_match(corner: str, wildcards: list[str]) -> bool:
    """LibreLane common/misc.py Filter: fnmatch, '!' prefixes exclude."""
    inc = [w for w in wildcards if w and not w.startswith("!")]
    exc = [w[1:] for w in wildcards if w.startswith("!")]
    return (any(fnmatch.fnmatch(corner, w) for w in inc)
            and not any(fnmatch.fnmatch(corner, w) for w in exc))


def timing_failures(metrics: dict[str, Any],
                    resolved: dict[str, Any]) -> list[CheckFailure]:
    """Timing checks that would have failed, from final metrics + config.

    A corner violates when its count is above zero; it fails the flow only if
    it matches the checker's corner wildcards (falling back to
    TIMING_VIOLATION_CORNERS, as TimingViolations.get_corner_wildcards does).
    """
    out: list[CheckFailure] = []
    fallback = resolved.get("TIMING_VIOLATION_CORNERS") or []
    for check, base, var in TIMING_CHECKERS:
        wildcards = resolved.get(var) or fallback
        prefix = f"{base}__corner:"
        bad = sorted(
            k[len(prefix):] for k, v in metrics.items()
            if k.startswith(prefix) and isinstance(v, (int, float)) and v > 0
            and _wildcard_match(k[len(prefix):], wildcards))
        if bad:
            out.append(CheckFailure(
                check=check, metric=base, value=metrics.get(base),
                deferred=True, config_var=var, corners=bad))
    return out


# --------------------------------------------------------------- diagnose


def diagnose(run_dir: str | Path) -> Diagnosis:
    run_dir = Path(run_dir)
    if not run_dir.is_dir() or not (
            (run_dir / "resolved.json").exists() or step_dirs(run_dir)):
        return Diagnosis(
            run_dir=str(run_dir), state="not_a_run",
            headline=f"{run_dir} is not a LibreLane run directory",
            next_steps=["Point at runs/<tag>, the directory holding "
                        "resolved.json and the numbered step directories"])

    resolved = _load_json(run_dir / "resolved.json")
    elog = run_dir / "error.log"
    parsed = parse_error_log(elog.read_text(errors="replace")) if elog.exists() \
        else parse_error_log("")
    metrics_path = run_dir / "final" / "metrics.json"
    metrics = _load_json(metrics_path)
    stopped = stopped_step(run_dir)

    d = Diagnosis(run_dir=str(run_dir), state="clean", headline="",
                  alerts=parsed["alerts"],
                  subprocess_log=parsed["subprocess_log"],
                  subprocess_tail=parsed["subprocess_tail"],
                  error_lines=parsed["other"][:20])

    if stopped is not None or not metrics_path.exists():
        _diagnose_abort(d, run_dir, stopped, parsed, resolved)
        return d

    checks = list(parsed["checks"])
    seen = {c.check for c in checks}
    checks += [c for c in timing_failures(metrics, resolved) if c.check not in seen]
    d.checks = checks
    if not checks:
        d.headline = "The flow finished and no signoff check failed."
        return d

    d.state = "failed_checks"
    names = ", ".join(_short(c) for c in checks)
    d.headline = (f"The flow ran to the end, but {len(checks)} signoff "
                  f"check{'s' if len(checks) != 1 else ''} failed: {names}.")
    _attach_metric_recipe(d, run_dir)
    for c in checks:
        if c.corners:
            d.next_steps.append(
                f"{c.check}: violations at {', '.join(c.corners)}")
        elif c.advice:
            d.next_steps.append(f"{c.check}: {c.advice}")
    return d


def _diagnose_abort(d: Diagnosis, run_dir: Path, stopped: Optional[Path],
                    parsed: dict, resolved: dict) -> None:
    d.state = "aborted"
    if stopped is None:
        dirs = step_dirs(run_dir)
        stopped = dirs[-1] if dirs else None
    if stopped is not None:
        d.failed_step = stopped.name
        d.failed_step_id = step_id(stopped)
    fe = classify_flow_error(run_dir)
    d.flow_error_kind = fe.kind.value
    where = d.failed_step_id or d.failed_step or "an unknown step"
    if parsed["checks"]:
        c = parsed["checks"][0]
        d.checks = parsed["checks"]
        d.headline = f"The flow stopped at {where}: {_short(c)}."
        if c.advice:
            d.next_steps.append(c.advice)
    elif fe.kind is not FlowErrorKind.UNKNOWN:
        d.headline = (f"The flow stopped at {where}: "
                      f"{fe.kind.value.replace('_', ' ')} ({fe.detail}).")
    elif parsed["alerts"]:
        a = parsed["alerts"][0]
        d.headline = f"The flow stopped at {where}: [{a['code']}] {a['message']}"
    else:
        d.headline = f"The flow stopped at {where}."
    from .patterns import match_flow_error_recipe

    recipe = match_flow_error_recipe(fe.kind)
    if recipe is not None:
        proposal = recipe.propose(resolved)
        if proposal:
            d.recipe = recipe.name
            d.proposed_config = proposal
            d.next_steps.append(f"{recipe.rationale} Proposed: "
                                + ", ".join(f"{k}={v}" for k, v in proposal.items()))
    if d.subprocess_log:
        d.next_steps.append(f"Full tool log: {d.subprocess_log}")


def _attach_metric_recipe(d: Diagnosis, run_dir: Path) -> None:
    """Reuse the iterate loop's metric recipes for a completed run."""
    from .ingest import ingest_run
    from .patterns import match_recipes

    try:
        rm = ingest_run(run_dir)
    except Exception:  # noqa: BLE001 - diagnosis must not die on a partial run
        return
    for r in match_recipes(rm):
        if not r.auto:
            continue
        proposal = r.propose(rm)
        if proposal:
            d.recipe = r.name
            d.proposed_config = proposal
            d.next_steps.insert(0, f"{r.rationale} Proposed: "
                                + ", ".join(f"{k}={v}" for k, v in proposal.items()))
            return


def _short(c: CheckFailure) -> str:
    name = c.check.split(".", 1)[-1]
    if c.corners:
        return f"{name} ({len(c.corners)} corner{'s' if len(c.corners) != 1 else ''})"
    if c.value is not None:
        v = int(c.value) if float(c.value).is_integer() else c.value
        return f"{name} ({v})"
    return name


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


# --------------------------------------------------------------- output


def to_markdown(d: Diagnosis) -> str:
    """A GitHub step summary: headline first, then the evidence."""
    icon = {"clean": "✅", "failed_checks": "❌", "aborted": "❌"}.get(d.state, "⚠️")
    lines = [f"### {icon} LibreLane run: {d.headline}"]
    if d.failed_step:
        lines += ["", f"- **Stopped at:** `{d.failed_step}`"
                  + (f" ({d.failed_step_id})" if d.failed_step_id else "")]
    if d.checks:
        lines += ["", "| Check | Value | Corners | Controlled by |", "|---|---|---|---|"]
        for c in d.checks:
            v = "" if c.value is None else (int(c.value) if float(c.value).is_integer()
                                             else c.value)
            waive = f"`{c.config_var}`" if c.config_var else ""
            lines.append(f"| {c.check} | {v} | {', '.join(c.corners)} | {waive} |")
    if d.proposed_config:
        lines += ["", "**Proposed config change** (recipe `" + str(d.recipe) + "`):",
                  "```json", json.dumps(d.proposed_config, indent=2), "```"]
    if d.alerts:
        lines += ["", "**Tool errors:**"]
        lines += [f"- `[{a['code']}]` {a['message']}" for a in d.alerts[:10]]
    if d.subprocess_tail:
        lines += ["", "<details><summary>Last lines of the failing tool</summary>",
                  "", "```", d.subprocess_tail, "```", "</details>"]
    if d.next_steps:
        lines += ["", "**Next:**"] + [f"- {s}" for s in d.next_steps]
    return "\n".join(lines) + "\n"


def github_annotation(d: Diagnosis) -> str:
    """One workflow command line, so the failure shows on the PR checks page."""
    def esc(s: str) -> str:
        return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    level = "error" if d.failed else ("warning" if d.state == "not_a_run" else "notice")
    return f"::{level} title=LibreLane::{esc(d.headline)}"
