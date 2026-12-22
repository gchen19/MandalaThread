"""Route a finished run: clean, a known fix, or a decision for someone else.

The knowledge lives in :mod:`mandalathread.rules` (what may fix what) and
:mod:`mandalathread.gates` (what counts as failed). This module applies both to a
:class:`~mandalathread.models.RunMetrics`, for the callers that hold one: the
iterate loop, the report card, the optimizer and the MCP tools.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from . import evidence, gates, rules, runstate
from .models import OutcomeClass, RunMetrics
from .pdk import resolve_family
from .rules import Fix


def _metrics_dict(m: RunMetrics) -> dict[str, Any]:
    """LibreLane metric names for a RunMetrics.

    An ingested run carries them verbatim in ``raw``. For one built field by field
    (a stub, or another tool's numbers) they are derived from the typed fields.
    """
    if m.raw:
        return m.raw
    out: dict[str, Any] = {}

    def put(key: str, value: Any) -> None:
        if value is not None:
            out[key] = value

    s, t = m.signoff, m.timing
    if t.wns_ns is not None:
        out["timing__setup__ws"] = t.wns_ns
        out["timing__setup_vio__count"] = t.setup_violations or int(t.wns_ns < 0)
    put("timing__hold_vio__count", t.hold_violations)
    if s.drc_pass is not None:
        out["magic__drc_error__count"] = s.drc_violation_count or int(not s.drc_pass)
    if s.lvs_pass is not None:
        out["design__lvs_error__count"] = s.lvs_error_count or int(not s.lvs_pass)
    put("route__drc_errors", m.routing.drc_violations)
    put("route__antenna_violation__count", m.routing.antenna_violations)
    put("design__instance__count", m.area.instance_count)
    put("design__core__area", m.area.core_area_um2)
    if m.area.utilization_pct is not None:
        out["design__instance__utilization"] = m.area.utilization_pct / 100
    return out


def run_context(m: RunMetrics) -> rules.Context:
    """Everything the rules may look at. Reads the run directory when there is one,
    so that ``classify`` and ``diagnose`` give the same answer."""
    run_dir = m.provenance.run_dir
    if m.raw and run_dir and runstate.step_dirs(Path(run_dir)):
        from .diagnose import run_gates

        state = runstate.inspect_run(run_dir)
        ev = evidence.collect(state)
        return rules.build_context(state, ev, run_gates(state, ev))
    resolved = dict(m.provenance.config_snapshot)
    if m.timing.clock_period_ns is not None:
        resolved.setdefault("CLOCK_PERIOD", m.timing.clock_period_ns)
    return rules.context_from_metrics(_metrics_dict(m), resolved)


def match_recipes(metrics: RunMetrics) -> list[Fix]:
    """The fixes that apply to a completed run, best first."""
    return rules.propose(run_context(metrics))


def signoff_verdict(metrics: RunMetrics) -> str:
    """``clean`` / ``violations`` / ``incomplete``, antenna included.

    LibreLane has no checker for antenna violations, but a foundry does care.
    """
    ctx = run_context(metrics)
    v = gates.verdict(ctx.gates)
    ant = ctx.metrics.get("route__antenna_violation__count")
    if v == gates.CLEAN and gates.is_number(ant) and ant > 0:
        return gates.VIOLATIONS
    return v


def failed_checks(metrics: RunMetrics) -> list[str]:
    return [r.text for r in run_context(metrics).gates
            if r.status in (gates.FAIL, gates.WAIVED)]


def classify(metrics: RunMetrics) -> OutcomeClass:
    """Route a run whose metrics were ingested.

    ``CLEAN`` needs positive evidence for every required check; a missing result is
    a question for judgment, not a pass.
    """
    # A latch or an undriven net is a functional bug that no layout metric shows.
    from .lintwarn import escalating_warnings

    if escalating_warnings(getattr(metrics, "lint", []) or []):
        return OutcomeClass.NEEDS_JUDGMENT
    fixes = match_recipes(metrics)
    if signoff_verdict(metrics) == gates.CLEAN and not fixes:
        return OutcomeClass.CLEAN
    if any(f.auto and f.config_changes for f in fixes):
        return OutcomeClass.PATTERN_KNOWN
    return OutcomeClass.NEEDS_JUDGMENT


def summarize(rm: RunMetrics) -> dict[str, Any]:
    """The one-screen summary the CLI and the MCP server both print."""
    return {
        "pdk": rm.provenance.pdk,
        "librelane_version": rm.provenance.librelane_version,
        "signoff": signoff_verdict(rm),
        "failed_checks": failed_checks(rm),
        "wns_ns": rm.timing.wns_ns,
        "setup_violations": rm.timing.setup_violations,
        "hold_violations": rm.timing.hold_violations,
        "drc": rm.signoff.drc_violation_count,
        "lvs_pass": rm.signoff.lvs_pass,
        "antenna": rm.routing.antenna_violations,
        "instances": rm.area.instance_count,
        "utilization_pct": rm.area.utilization_pct,
        "wirelength_um": rm.routing.wirelength_um,
        "power_w": rm.power.total_w,
    }


def recipe_pdk_warning(fix: Fix, pdk: Optional[str]) -> Optional[str]:
    """A caveat when a fix was measured, but on another PDK.

    The variables are flow-level and act everywhere; it is the numbers that may need
    tuning. Fixes that nobody measured already say so through their evidence level.
    """
    if not pdk or not fix.validated_pdks:
        return None
    family = resolve_family(pdk)
    if family in fix.validated_pdks:
        return None
    proven = ", ".join(fix.validated_pdks)
    return (f"{fix.name}: measured on {proven}, not on {family or pdk}; treat the "
            "numbers as a starting point and check the result.")


def pdk_recipe_warnings(metrics: RunMetrics) -> list[str]:
    warnings = [recipe_pdk_warning(r, metrics.provenance.pdk)
                for r in match_recipes(metrics)]
    return [w for w in warnings if w]
