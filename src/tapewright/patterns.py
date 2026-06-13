"""Pattern layer: violation-class -> conservative fix-recipe table (spec §4).

Each :class:`FixRecipe` pairs a *detector* (a predicate over the typed
:class:`~tapewright.models.RunMetrics`) with a *proposer* (returns a config-mutation
dict for :func:`tapewright.config.mutate_config`). Recipes are deliberately
conservative and auditable; ambiguous cases are left to the judgment layer.

The config variables referenced here are real LibreLane variables, verified
against a 3.0.4 ``spm`` run (``FP_CORE_UTIL``, ``CLOCK_PERIOD``,
``RUN_HEURISTIC_DIODE_INSERTION``, ``RUN_POST_GRT_RESIZER_TIMING``). Validate the
full set against ``Flow.get_all_config_variables()`` before trusting a recipe on a
new PDK/flow.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .models import OutcomeClass, RunMetrics

# A "small" setup violation we believe a resizer pass can close, vs. a large gap
# that needs a human/LLM decision on the clock target or architecture (ns).
SMALL_SETUP_SLACK_NS = 0.5
# Utilisation (%) above which routing is likely to congest.
HIGH_UTILISATION_PCT = 80.0
# Below this instance count a "successful" run almost certainly optimised the
# design away — usually unconnected top-level I/O, not a flow bug.
SUSPICIOUS_INSTANCE_COUNT = 5


def _cfg(metrics: RunMetrics, key: str, default: Any = None) -> Any:
    return metrics.provenance.config_snapshot.get(key, default)


@dataclass
class FixRecipe:
    name: str
    description: str
    detects: Callable[[RunMetrics], bool]
    propose: Callable[[RunMetrics], dict[str, Any]]
    rationale: str
    config_vars: list[str] = field(default_factory=list)
    auto: bool = True  # False => classification only; escalate to judgment

    def matches(self, metrics: RunMetrics) -> bool:
        try:
            return bool(self.detects(metrics))
        except Exception:  # noqa: BLE001 - a detector must never crash the loop
            return False


# --- detectors -------------------------------------------------------------

def _has_antenna(m: RunMetrics) -> bool:
    a = m.routing.antenna_violations
    if a is not None and a > 0:
        return True
    return m.signoff.antenna_pass is False


def _small_setup_violation(m: RunMetrics) -> bool:
    wns = m.timing.wns_ns
    return wns is not None and -SMALL_SETUP_SLACK_NS <= wns < 0


def _large_setup_violation(m: RunMetrics) -> bool:
    wns = m.timing.wns_ns
    return wns is not None and wns < -SMALL_SETUP_SLACK_NS


def _congested(m: RunMetrics) -> bool:
    util = m.area.utilization_pct
    drc = m.routing.drc_violations
    return (util is not None and util >= HIGH_UTILISATION_PCT) or (
        drc is not None and drc > 0
    )


def _near_zero_cells(m: RunMetrics) -> bool:
    n = m.area.instance_count
    return n is not None and n < SUSPICIOUS_INSTANCE_COUNT


# --- proposers -------------------------------------------------------------

def _enable_diode_insertion(m: RunMetrics) -> dict[str, Any]:
    return {"RUN_HEURISTIC_DIODE_INSERTION": True}


def _enable_postgrt_resizer(m: RunMetrics) -> dict[str, Any]:
    # Add the post-global-route timing-repair passes (off by default in Classic).
    return {"RUN_POST_GRT_RESIZER_TIMING": True, "RUN_POST_GRT_DESIGN_REPAIR": True}


def _relax_clock(m: RunMetrics) -> dict[str, Any]:
    current = _cfg(m, "CLOCK_PERIOD")
    period = m.timing.clock_period_ns if m.timing.clock_period_ns else current
    if period is None:
        return {}
    return {"CLOCK_PERIOD": round(float(period) * 1.10, 4)}  # +10% headroom


def _lower_utilisation(m: RunMetrics) -> dict[str, Any]:
    current = _cfg(m, "FP_CORE_UTIL", 45)
    try:
        return {"FP_CORE_UTIL": max(5, int(current) - 5)}
    except (TypeError, ValueError):
        return {}


# --- the seeded recipe table ----------------------------------------------

RECIPES: list[FixRecipe] = [
    FixRecipe(
        name="antenna_diode_insertion",
        description="Antenna violation present",
        detects=_has_antenna,
        propose=_enable_diode_insertion,
        rationale="Enable heuristic antenna-diode insertion to neutralise charge "
        "on long routes (RUN_ANTENNA_REPAIR already handles diode resizing).",
        config_vars=["RUN_HEURISTIC_DIODE_INSERTION"],
    ),
    FixRecipe(
        name="setup_slack_resizer",
        description="Small negative setup slack",
        detects=_small_setup_violation,
        propose=_enable_postgrt_resizer,
        rationale="A small setup gap is usually closeable by the post-global-route "
        "resizer/timing-repair pass without touching the clock target.",
        config_vars=["RUN_POST_GRT_RESIZER_TIMING", "RUN_POST_GRT_DESIGN_REPAIR"],
    ),
    FixRecipe(
        name="setup_relax_clock",
        description="Large negative setup slack",
        detects=_large_setup_violation,
        propose=_relax_clock,
        rationale="A large setup gap exceeds what a resizer fixes; relaxing the "
        "clock target is a deliberate PPA tradeoff — surface, don't auto-apply.",
        config_vars=["CLOCK_PERIOD"],
        auto=False,
    ),
    FixRecipe(
        name="congestion_lower_util",
        description="High utilisation / routing DRCs (congestion)",
        detects=_congested,
        propose=_lower_utilisation,
        rationale="Lower core utilisation to give the router room; conservative "
        "5-point step, repeatable.",
        config_vars=["FP_CORE_UTIL"],
    ),
    FixRecipe(
        name="near_zero_cells",
        description="Design optimised to near-zero cells",
        detects=_near_zero_cells,
        propose=lambda m: {},
        rationale="Almost no instances usually means unconnected top-level I/O was "
        "optimised away — a design bug, not a flow bug. Flag for human review.",
        config_vars=[],
        auto=False,
    ),
]


def match_recipes(metrics: RunMetrics) -> list[FixRecipe]:
    """All recipes whose detector fires for this run."""
    return [r for r in RECIPES if r.matches(metrics)]


def classify(metrics: RunMetrics) -> OutcomeClass:
    """Route a completed run (spec §4): clean / pattern-known / needs-judgment.

    ``FLOW_ERROR`` is decided by the flow wrapper (did the flow finish?), not
    here — this function assumes a completed run whose metrics were ingested.
    """
    clean_signoff = metrics.signoff.clean
    setup_met = metrics.timing.setup_met
    if clean_signoff and setup_met:
        return OutcomeClass.CLEAN

    matched = match_recipes(metrics)
    if any(r.auto for r in matched):
        return OutcomeClass.PATTERN_KNOWN
    return OutcomeClass.NEEDS_JUDGMENT
