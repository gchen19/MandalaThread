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
    Violation,
)

# STA "no path / infinite slack" sentinel (IEEE-754 double max).
_INF_SENTINEL = 1.7976931348623157e308


def find_latest_run(design_or_runs_dir: str | Path) -> Path:
    """Return the newest ``RUN_*`` directory under a design dir (or a runs dir)."""
    base = Path(design_or_runs_dir)
    runs = base / "runs" if (base / "runs").is_dir() else base
    candidates = sorted(p for p in runs.glob("RUN_*") if p.is_dir())
    if not candidates:
        raise FileNotFoundError(f"no RUN_* directories under {runs}")
    return candidates[-1]


def load_metrics(run_dir: str | Path) -> dict[str, Any]:
    """Load the aggregated ``final/metrics.json`` from a run directory."""
    path = Path(run_dir) / "final" / "metrics.json"
    return json.loads(path.read_text())


def load_resolved_config(run_dir: str | Path) -> dict[str, Any]:
    """Load the resolved config snapshot (``resolved.json``), if present."""
    path = Path(run_dir) / "resolved.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _num(metrics: dict[str, Any], key: str) -> Optional[float]:
    """Fetch a numeric metric, mapping the inf sentinel and missing key to None."""
    value = metrics.get(key)
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if abs(value) >= _INF_SENTINEL:
        return None
    return value


def _int(metrics: dict[str, Any], key: str) -> Optional[int]:
    value = _num(metrics, key)
    return None if value is None else int(value)


def _wns(value: Optional[float]) -> Optional[float]:
    """Worst *negative* slack: LibreLane reports 0.0 when met; keep as-is."""
    return value


def timing_from_metrics(metrics: dict[str, Any]) -> Timing:
    return Timing(
        wns_ns=_wns(_num(metrics, "timing__setup__wns")),
        tns_ns=_num(metrics, "timing__setup__tns"),
        setup_violations=_int(metrics, "timing__setup_vio__count"),
        hold_violations=_int(metrics, "timing__hold_vio__count"),
        clock_period_ns=None,  # not a metric; comes from config (see provenance)
    )


def area_from_metrics(metrics: dict[str, Any]) -> Area:
    util = _num(metrics, "design__instance__utilization")
    return Area(
        die_area_um2=_num(metrics, "design__die__area"),
        core_area_um2=_num(metrics, "design__core__area"),
        cell_area_um2=_num(metrics, "design__instance__area"),
        utilization_pct=None if util is None else round(util * 100, 4),
        instance_count=_int(metrics, "design__instance__count"),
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

    ant_counts = [c for c in (ant_nets, ant_route) if c is not None]
    ant_total = sum(ant_counts) if ant_counts else None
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
    """Ordered map of step-directory name -> 'ran' (derived from the run dir)."""
    steps = sorted(
        p.name for p in run_dir.iterdir() if p.is_dir() and p.name[:2].isdigit()
    )
    return {name: "ran" for name in steps}


def provenance_from_run(
    run_dir: str | Path,
    resolved: Optional[dict[str, Any]] = None,
    librelane_version: Optional[str] = None,
) -> Provenance:
    run_dir = Path(run_dir)
    resolved = resolved if resolved is not None else load_resolved_config(run_dir)
    meta = resolved.get("meta") if isinstance(resolved.get("meta"), dict) else {}
    return Provenance(
        pdk=resolved.get("PDK"),
        flow=meta.get("flow"),
        librelane_version=librelane_version or meta.get("librelane_version"),
        run_dir=str(run_dir),
        config_snapshot=resolved,
        per_step_status=_step_status(run_dir),
    )


def ingest_run(
    run_dir: str | Path, librelane_version: Optional[str] = None
) -> RunMetrics:
    """Assemble the full typed :class:`RunMetrics` from a completed run directory."""
    run_dir = Path(run_dir)
    metrics = load_metrics(run_dir)
    resolved = load_resolved_config(run_dir)

    timing = timing_from_metrics(metrics)
    # Pull the clock target from the resolved config if available.
    clk = resolved.get("CLOCK_PERIOD")
    if clk is not None:
        try:
            timing.clock_period_ns = float(clk)
        except (TypeError, ValueError):
            pass

    return RunMetrics(
        timing=timing,
        area=area_from_metrics(metrics),
        routing=routing_from_metrics(metrics),
        signoff=signoff_from_metrics(metrics),
        power=power_from_metrics(metrics),
        provenance=provenance_from_run(run_dir, resolved, librelane_version),
        raw=metrics,
    )
