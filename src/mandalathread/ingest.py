"""Ingest LibreLane's structured surfaces into the typed model (spec §4).

Primary source is the **aggregated** ``<run>/final/metrics.json`` (METRICS 2.1
style: ``__``-delimited names, optional ``__corner:<c>`` suffixes). We do *not*
scrape step logs for anything available here (spec §4 acceptance).

Key facts verified against a real LibreLane 3.0.4 ``spm`` run:
  * Worst-negative-slack keys are ``timing__setup__wns`` / ``timing__hold__wns``
    (0.0 when met; negative on violation). ``__ws`` is worst *slack* (may be +).
  * Signoff counts: ``magic__drc_error__count``, ``klayout__drc_error__count``,
    ``design__lvs_error__count``, ``route__antenna_violation__count``.
  * Area: ``design__die__area`` / ``design__core__area`` /
    ``design__instance__area`` (cell) / ``design__instance__utilization`` (0-1).
  * STA emits ``1.7976931348623157e+308`` (float max) as an "infinite slack"
    sentinel — we normalise it to ``None``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from .models import (
    Area,
    Power,
    Provenance,
    Routing,
    RunMetrics,
    Signoff,
    Timing,
    TimingPath,
    Violation,
)
from . import runstate
from .gates import counts_for_signoff, untimed
from .timing_paths import parse_failing_paths

# STA "no path / infinite slack" sentinel (IEEE-754 double max).
_INF_SENTINEL = 1.7976931348623157e308


def find_latest_run(design_or_runs_dir: str | Path) -> Path:
    """The newest run at or below a run, runs, design or project directory."""
    runs = runstate.find_runs(design_or_runs_dir)
    if not runs:
        raise FileNotFoundError(f"no LibreLane run found under {design_or_runs_dir}")
    return runs[-1]


def load_metrics(run_dir: str | Path) -> dict[str, Any]:
    """Load the aggregated ``final/metrics.json`` from a run directory."""
    path = Path(run_dir) / "final" / "metrics.json"
    if not path.exists() or runstate.inspect_run(run_dir).status == runstate.ABORTED:
        raise FileNotFoundError(f"{run_dir} has no final metrics: the run stopped early, or "
                                "this is not a run. `mandalathread diagnose` says why.")
    return _load_object(path)


def load_resolved_config(run_dir: str | Path) -> dict[str, Any]:
    """Load the resolved config snapshot (``resolved.json``), if present."""
    path = Path(run_dir) / "resolved.json"
    if not path.exists():
        return {}
    return _load_object(path)


def _load_object(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (ValueError, RecursionError) as e:
        raise ValueError(f"{path} is damaged: {str(e)[:100]}") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} is damaged: it does not hold an object")
    return data


def _num(metrics: dict[str, Any], key: str) -> Optional[float]:
    """Fetch a numeric metric, mapping the inf sentinel and missing key to None."""
    value = metrics.get(key)
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if abs(value) >= _INF_SENTINEL:
        return None
    return value


def _int(metrics: dict[str, Any], key: str) -> Optional[int]:
    value = _num(metrics, key)
    return None if value is None or value != value else int(value)


def _wns(value: Optional[float]) -> Optional[float]:
    """Worst *negative* slack: LibreLane reports 0.0 when met; keep as-is."""
    return value


def timing_from_metrics(metrics: dict[str, Any]) -> Timing:
    return Timing(
        wns_ns=None if untimed(metrics, "setup") else _wns(_num(metrics, "timing__setup__wns")),
        tns_ns=_num(metrics, "timing__setup__tns"),
        setup_violations=_int(metrics, "timing__setup_vio__count"),
        hold_violations=_int(metrics, "timing__hold_vio__count"),
        clock_period_ns=None,  # not a metric; comes from config (see provenance)
    )


def find_report_checks(run_dir: str | Path) -> list[Path]:
    """Locate OpenROAD ``report_checks`` reports in a run dir, best-corner-last.

    LibreLane writes per-corner STA reports as ``<NN>-openroad-stapostpnr/<corner>/
    checks.rpt`` (the post-PnR signoff STA). Some captured fixtures keep a single
    renamed ``report_checks.rpt`` next to the run. We return every match so the
    caller can pick the one with the most failing paths (the worst corner).
    """
    run_dir = Path(run_dir)
    hits: list[Path] = []
    # Prefer the latest post-PnR STA step; fall back to any STA checks report.
    sta_steps = [s.path for s in runstate.step_dirs(run_dir)
                 if s.name.endswith("-openroad-stapostpnr")]
    for step in reversed(sta_steps):
        hits.extend(sorted(step.glob("*/checks.rpt")))
        hits.extend(sorted(step.glob("checks.rpt")))
        if hits:
            break
    # Fixtures / alternate layouts: a renamed report_checks.rpt anywhere in the run.
    hits.extend(sorted(run_dir.glob("**/report_checks.rpt")))
    if not hits:
        hits.extend(sorted(run_dir.glob("**/checks.rpt")))
    # De-dupe preserving order.
    seen: set[Path] = set()
    out: list[Path] = []
    for h in hits:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def newest_timing(run_dir: str | Path) -> tuple[Path, list[Path]]:
    """The last step that analysed timing, and its reports. The flow repairs timing on
    the way, so what an earlier step reported may be fixed by now."""
    run_dir = Path(run_dir)
    reports = find_report_checks(run_dir)
    for step in reversed(runstate.step_dirs(run_dir)):
        inside = [r for r in reports if step.path in r.parents]
        if inside:
            return step.path, inside
    return run_dir, reports


def failing_paths_from_run(
    run_dir: str | Path, resolved: Optional[dict[str, Any]] = None
) -> list[TimingPath]:
    """The setup-violating paths of the corner with the worst slack.

    Corners that LibreLane enforces come first: a path that fails only at an
    unenforced corner did not fail the run. ``[]`` when every path met. Only the last
    timing analysis of the run counts.
    """
    resolved = resolved or {}
    best: list[TimingPath] = []
    best_key: tuple = ()
    for rpt in newest_timing(run_dir)[1]:
        try:
            paths = parse_failing_paths(rpt.read_text(errors="replace"))
        except OSError:
            continue
        if not paths:
            continue
        # signoff has a directory per corner; earlier analyses use one corner
        corner = str(resolved.get("DEFAULT_CORNER") or "") \
            if runstate.is_step_name(rpt.parent.name) else rpt.parent.name
        key = (not counts_for_signoff(corner, "SETUP_VIOLATION_CORNERS", resolved),
               paths[0].slack_ns)
        if not best or key < best_key:
            for p in paths:
                p.corner = corner or None if rpt.name == "checks.rpt" else None
            best, best_key = paths, key
    return best


def macro_area_from_metrics(metrics: dict[str, Any]) -> Optional[float]:
    """Total placed-macro area, from whichever structured key the flow emits.

    Macro-area metric naming varies across OpenROAD/LibreLane builds, so we try
    a few known surfaces and fall back to None (a standard-cell-only run emits
    none of them). Confirm the exact key on the runner during sub-deliverable C.
    """
    for key in (
        "design__instance__area__macros",
        "design__macro__area",
        "floorplan__design__macro__area",
    ):
        v = _num(metrics, key)
        if v is not None:
            return v
    return None


def macro_count_from_resolved(resolved: dict[str, Any]) -> Optional[int]:
    """Number of placed macro instances, from the resolved config's MACROS dict.

    LibreLane 3.x stores macros under ``MACROS`` (module -> {gds, lef, instances}).
    We count instances across all macro modules. Returns 0 when MACROS is
    present-but-empty (a standard-cell run) and None when the key is absent.
    """
    macros = resolved.get("MACROS")
    if macros is None:
        return None
    if not isinstance(macros, dict):
        return 0
    total = 0
    for spec in macros.values():
        insts = spec.get("instances") if isinstance(spec, dict) else None
        if isinstance(insts, dict):
            total += len(insts)
        else:
            total += 1  # a macro declared without explicit instances still counts
    return total


def area_from_metrics(metrics: dict[str, Any]) -> Area:
    util = _num(metrics, "design__instance__utilization")
    return Area(
        die_area_um2=_num(metrics, "design__die__area"),
        core_area_um2=_num(metrics, "design__core__area"),
        cell_area_um2=_num(metrics, "design__instance__area"),
        utilization_pct=None if util is None else round(util * 100, 4),
        instance_count=_int(metrics, "design__instance__count"),
        macro_count=_int(metrics, "design__instance__count__macros"),
        macro_area_um2=macro_area_from_metrics(metrics),
    )


def routing_from_metrics(metrics: dict[str, Any]) -> Routing:
    wl = _num(metrics, "route__wirelength__estimated")
    if wl is None:
        wl = _num(metrics, "global_route__wirelength")
    return Routing(
        wirelength_um=wl,
        drc_violations=_int(metrics, "route__drc_errors"),
        antenna_violations=_int(metrics, "route__antenna_violation__count"),
    )


def find_congestion_report(run_dir: str | Path) -> Optional[Path]:
    """Locate the OpenROAD GRT congestion report in a run dir (arc O-5).

    The GRT-0096 "Final congestion report" is emitted into the global-routing
    step's log; the captured fixtures keep it as ``congestion.rpt``. Prefer a
    standalone ``congestion.rpt`` if present (the committed-fixture shape), else
    the global-routing step log. Returns None when neither exists.
    """
    run_dir = Path(run_dir)
    direct = run_dir / "congestion.rpt"
    if direct.is_file():
        return direct
    for step in reversed(runstate.step_dirs(run_dir)):
        log = step.path / "openroad-globalrouting.log"
        if log.is_file():
            return log
    return None


def hotspots_from_run(run_dir: str | Path) -> list:
    """Parse ranked congestion hotspots from a run dir's GRT report (arc O-5).

    Empty when no congestion report is present or the report is clean (zero
    overflow). Imported lazily to keep :mod:`mandalathread.spatial` off the hot path
    for runs that never look at congestion.
    """
    report = find_congestion_report(run_dir)
    if report is None:
        return []
    from .spatial import parse_congestion_report

    return parse_congestion_report(report)


def signoff_from_metrics(metrics: dict[str, Any]) -> Signoff:
    magic_drc = _int(metrics, "magic__drc_error__count")
    klayout_drc = _int(metrics, "klayout__drc_error__count")
    lvs_err = _int(metrics, "design__lvs_error__count")
    ant_nets = _int(metrics, "antenna__violating__nets")
    ant_route = _int(metrics, "route__antenna_violation__count")

    drc_counts = [c for c in (magic_drc, klayout_drc) if c is not None]
    drc_total = sum(drc_counts) if drc_counts else None
    drc_pass = None if drc_total is None else drc_total == 0

    lvs_pass = None if lvs_err is None else lvs_err == 0

    # Two names for the same count (nets), so take one rather than the sum.
    ant_total = ant_route if ant_route is not None else ant_nets
    antenna_pass = None if ant_total is None else ant_total == 0

    violations: list[Violation] = []
    if magic_drc:
        violations.append(Violation(kind="drc", source="magic", count=magic_drc))
    if klayout_drc:
        violations.append(Violation(kind="drc", source="klayout", count=klayout_drc))
    if lvs_err:
        violations.append(Violation(kind="lvs", source="netgen", count=lvs_err))
    if ant_total:
        violations.append(Violation(kind="antenna", count=ant_total))

    return Signoff(
        drc_pass=drc_pass,
        lvs_pass=lvs_pass,
        antenna_pass=antenna_pass,
        drc_violation_count=drc_total,
        lvs_error_count=lvs_err,
        violations=violations,
    )


def power_from_metrics(metrics: dict[str, Any]) -> Power:
    return Power(
        total_w=_num(metrics, "power__total"),
        internal_w=_num(metrics, "power__internal__total"),
        switching_w=_num(metrics, "power__switching__total"),
        leakage_w=_num(metrics, "power__leakage__total"),
    )


def _step_status(run_dir: Path) -> dict[str, str]:
    """Ordered map of step-directory name -> ``ran`` / ``failed`` / ``skipped``."""
    return {
        s.name: "ran" if s.finished else ("failed" if s.started else "skipped")
        for s in runstate.step_dirs(run_dir)
    }


def provenance_from_run(
    run_dir: str | Path,
    resolved: Optional[dict[str, Any]] = None,
    librelane_version: Optional[str] = None,
) -> Provenance:
    run_dir = Path(run_dir)
    resolved = resolved if resolved is not None else load_resolved_config(run_dir)
    meta = resolved.get("meta") if isinstance(resolved.get("meta"), dict) else {}
    # Per-step wall-time / peak memory (arc O-8): parse each step's
    # ``*.process_stats.json``. Empty for a fixture run without step-stats.
    from .steptiming import step_timings_from_run

    runtimes, peaks = step_timings_from_run(run_dir)
    return Provenance(
        pdk=resolved.get("PDK"),
        flow=meta.get("flow"),
        librelane_version=librelane_version or meta.get("librelane_version"),
        run_dir=str(run_dir),
        config_snapshot=resolved,
        per_step_status=_step_status(run_dir),
        per_step_runtime=runtimes,
        per_step_peak_mem=peaks,
    )


def ingest_run(
    run_dir: str | Path, librelane_version: Optional[str] = None
) -> RunMetrics:
    """Assemble the full typed :class:`RunMetrics` from a completed run directory."""
    run_dir = Path(run_dir)
    metrics = load_metrics(run_dir)
    resolved = load_resolved_config(run_dir)

    from .spatial import drc_violations_from_run

    timing = timing_from_metrics(metrics)
    # Pull the clock target from the resolved config if available.
    clk = resolved.get("CLOCK_PERIOD")
    if clk is not None:
        try:
            timing.clock_period_ns = float(clk)
        except (TypeError, ValueError, OverflowError):
            pass
    # Upgrade the WNS/TNS scalars with the actual failing paths (arc O-4), parsed
    # from the run's report_checks STA report. Best-effort: a missing/clean report
    # leaves failing_paths empty, which is correct for a clean run.
    timing.failing_paths = failing_paths_from_run(run_dir, resolved)

    area = area_from_metrics(metrics)
    # Macro count comes from the metric (design__instance__count__macros); if the
    # flow didn't emit it, fall back to counting the resolved config's MACROS.
    if area.macro_count is None:
        area.macro_count = macro_count_from_resolved(resolved)

    routing = routing_from_metrics(metrics)
    # Spatial congestion view (arc O-5): parse the GRT-0096 report from the run
    # dir; empty for a clean (zero-overflow) or report-less run.
    routing.hotspots = hotspots_from_run(run_dir)

    signoff = signoff_from_metrics(metrics)
    boxes = drc_violations_from_run(run_dir)
    if boxes and any(v.source == "magic" for v in signoff.violations):
        # the same violations as Magic's total, one by one and with their place
        signoff.violations = [v for v in signoff.violations if v.source != "magic"] + boxes

    return RunMetrics(
        timing=timing,
        area=area,
        routing=routing,
        signoff=signoff,
        power=power_from_metrics(metrics),
        provenance=provenance_from_run(run_dir, resolved, librelane_version),
        raw=metrics,
    )


def run_metrics(run_dir: str | Path) -> RunMetrics:
    """Typed metrics of a run, also of one that stopped early: then they are what the
    last finished step handed on. Raises ValueError if no step reported any."""
    run_dir = Path(run_dir)
    state = runstate.inspect_run(run_dir)
    if state.has_final:
        return ingest_run(run_dir)
    m = state.metrics()
    if not m:
        raise ValueError(f"{run_dir.name} has no metrics: it stopped before a step reported "
                         "any. `mandalathread diagnose` says why.")
    return RunMetrics(
        timing=timing_from_metrics(m), area=area_from_metrics(m),
        routing=routing_from_metrics(m), signoff=signoff_from_metrics(m),
        power=power_from_metrics(m), raw=m,
        provenance=provenance_from_run(run_dir, state.resolved))
