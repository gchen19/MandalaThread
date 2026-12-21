"""Pattern layer: violation-class -> conservative fix-recipe table (spec §4).

Each :class:`FixRecipe` pairs a *detector* (a predicate over the typed
:class:`~mandalathread.models.RunMetrics`) with a *proposer* (returns a config-mutation
dict for :func:`mandalathread.config.mutate_config`). Recipes are deliberately
conservative and auditable; ambiguous cases are left to the judgment layer.

The config variables referenced here are real LibreLane variables, verified
against a 3.0.4 ``spm`` run (``FP_CORE_UTIL``, ``CLOCK_PERIOD``,
``RUN_HEURISTIC_DIODE_INSERTION``, ``RUN_POST_GRT_RESIZER_TIMING``). They act on
OpenROAD/LibreLane flow variables that exist across PDKs, but their numeric tuning
(the util step, the +10% clock, the small-slack threshold) was validated only on
**sky130** — each recipe records its ``validated_pdks`` and
:func:`recipe_pdk_warning` surfaces (does not block) a run on an unvalidated PDK
(roadmap P4b; profiles in :mod:`mandalathread.pdk`). Validate the full set against
``Flow.get_all_config_variables()`` before trusting a recipe on a new PDK/flow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .models import FlowErrorKind, OutcomeClass, RunMetrics
from .pdk import resolve_family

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


# PDK families a recipe's numeric tuning is proven on, until shown otherwise.
DEFAULT_VALIDATED_PDKS: tuple[str, ...] = ("sky130",)


@dataclass
class FixRecipe:
    name: str
    description: str
    detects: Callable[[RunMetrics], bool]
    propose: Callable[[RunMetrics], dict[str, Any]]
    rationale: str
    config_vars: list[str] = field(default_factory=list)
    auto: bool = True  # False => classification only; escalate to judgment
    validated_pdks: tuple[str, ...] = DEFAULT_VALIDATED_PDKS  # P4b: proven-on set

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


def _path_aware_setup(m: RunMetrics) -> bool:
    """A small setup violation *with* a localized worst path to scope the fix to.

    Path-aware variant of ``_small_setup_violation``: it additionally requires that
    the ingested ``report_checks`` gave us the worst failing path's cells, so the
    repair can be constrained to that path (arc O-4). Falls back to the plain
    resizer recipe when no path detail was ingested.
    """
    if not _small_setup_violation(m):
        return False
    wp = m.timing.worst_path
    return wp is not None and bool(wp.stages)


def _congested(m: RunMetrics) -> bool:
    util = m.area.utilization_pct
    drc = m.routing.drc_violations
    return (util is not None and util >= HIGH_UTILISATION_PCT) or (
        drc is not None and drc > 0
    )


def _has_congestion_hotspots(m: RunMetrics) -> bool:
    """Real GRT routing overflow localized to one or more layers (arc O-5).

    Distinct from :func:`_congested` (a util/DRC *heuristic*): this fires on the
    actual GRT-0096 overflow parsed into :attr:`Routing.hotspots`, so it only
    triggers when the router genuinely could not place the demand — the precise,
    spatial congestion signal."""
    return bool(getattr(m.routing, "hotspots", None))


def _near_zero_cells(m: RunMetrics) -> bool:
    n = m.area.instance_count
    return n is not None and n < SUSPICIOUS_INSTANCE_COUNT


def _has_macro(m: RunMetrics) -> bool:
    return bool(m.area.macro_count)


def _macro_congestion(m: RunMetrics) -> bool:
    """A hard macro is present AND the run shows a macro-induced symptom:
    routing congestion (high util / routing DRCs). Macros most often fail the
    flow via congestion in their halo and routing over/around them."""
    return _has_macro(m) and _congested(m)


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


def _path_aware_setup_fix(m: RunMetrics) -> dict[str, Any]:
    """Path-aware setup repair scoped to the *worst failing path's* cells (arc O-4).

    The plain ``setup_slack_resizer`` recipe turns on the global post-GRT
    timing-repair pass. This recipe is *path-aware*: it reads the worst failing
    :class:`~mandalathread.models.TimingPath` (from the ingested ``report_checks``) and
    constrains the repair to that path's own cells via ``RSZ_DONT_TOUCH_RX`` — the
    OpenROAD/LibreLane don't-touch *exclusion* regex that protects everything
    **except** the worst path, so the resizer spends its effort where the violation
    actually is instead of perturbing the whole design.

    Conservative & auditable: it only proposes when a worst path with named stages
    exists, and it never relaxes the clock (no PPA tradeoff). The proposed
    don't-touch regex names the exact cells, so a reviewer can see precisely what
    the resizer is allowed to touch.
    """
    wp = m.timing.worst_path
    if wp is None or not wp.stages:
        return {}
    # Protect everything whose name is NOT one of the worst-path cells: an anchored
    # negative-lookahead over the path's instance names. The resizer is then free to
    # resize only the listed cells. (Names are STA leaf-instance names, e.g. _061_.)
    escaped = "|".join(re.escape(c) for c in wp.stages)
    dont_touch = f"^(?!({escaped})$).*$"
    return {
        "RUN_POST_GRT_RESIZER_TIMING": True,
        "RUN_POST_GRT_DESIGN_REPAIR": True,
        "RSZ_DONT_TOUCH_RX": dont_touch,
    }


def _macro_halo_relief(m: RunMetrics) -> dict[str, Any]:
    """Conservative macro relief: widen the macro placement halo (more keepout +
    routing room around the macro) and ensure the PDN is connected over it. Key
    names verified against a real LibreLane 3.0.4 resolved config."""
    def _bump(key: str, default: int, step: int) -> int:
        cur = _cfg(m, key, default)
        try:
            return int(cur) + step
        except (TypeError, ValueError):
            return default + step

    return {
        "FP_MACRO_HORIZONTAL_HALO": _bump("FP_MACRO_HORIZONTAL_HALO", 10, 5),
        "FP_MACRO_VERTICAL_HALO": _bump("FP_MACRO_VERTICAL_HALO", 10, 5),
        "PDN_CONNECT_MACROS_TO_GRID": True,
    }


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
        name="congestion_hotspot_relief",
        description="Localized GRT routing overflow (congestion hotspots, arc O-5)",
        detects=_has_congestion_hotspots,
        propose=_lower_utilisation,
        rationale="The GRT-0096 report shows real routing overflow on one or more "
        "layers — the router could not place the demand. Give it room with a "
        "conservative 5-point utilisation drop; the worst hotspot layer localizes "
        "where the relief is needed.",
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
    FixRecipe(
        name="setup_path_aware_resizer",
        description="Small negative setup slack with a localized worst path (arc O-4)",
        detects=_path_aware_setup,
        propose=_path_aware_setup_fix,
        rationale="A small setup gap with a known worst path: scope the post-GRT "
        "resizer to that path's own cells (via an RSZ_DONT_TOUCH_RX that protects "
        "everything else) so repair effort lands on the actual violation, not the "
        "whole design — no clock relaxation.",
        config_vars=[
            "RUN_POST_GRT_RESIZER_TIMING",
            "RUN_POST_GRT_DESIGN_REPAIR",
            "RSZ_DONT_TOUCH_RX",
        ],
    ),
    FixRecipe(
        name="macro_halo_relief",
        description="Hard macro present with routing congestion around it",
        detects=_macro_congestion,
        propose=_macro_halo_relief,
        rationale="A placed macro that congests usually needs a wider halo "
        "(keepout + routing room around the macro) and the PDN connected over it; "
        "widen the macro halo a conservative 5µm and ensure PDN-over-macro before "
        "touching utilisation.",
        config_vars=[
            "FP_MACRO_HORIZONTAL_HALO",
            "FP_MACRO_VERTICAL_HALO",
            "PDN_CONNECT_MACROS_TO_GRID",
        ],
    ),
]


def match_recipes(metrics: RunMetrics) -> list[FixRecipe]:
    """All recipes whose detector fires for this run."""
    return [r for r in RECIPES if r.matches(metrics)]


# --- path-aware fix verification (arc O-4 recipe sub-gate) -----------------

def fix_targets_worst_path(proposal: dict[str, Any], metrics: RunMetrics) -> bool:
    """Does a path-aware ``proposal`` actually scope to the worst path's cells?

    The recipe sub-gate from the O-4 gate philosophy: a fix that *helps a
    different path* must fail. The proposal scopes via ``RSZ_DONT_TOUCH_RX`` (a
    don't-touch regex that protects everything **except** the targeted cells), so
    we verify that every worst-path cell is left resizable by the regex and at
    least one off-path cell is protected — i.e. the fix is aimed at *this* path,
    not the whole design and not some other path.
    """
    wp = metrics.timing.worst_path
    if wp is None or not wp.stages:
        return False
    rx = proposal.get("RSZ_DONT_TOUCH_RX")
    if not rx:
        return False
    pat = re.compile(rx)
    # "don't-touch" matches => protected (NOT resized). Worst-path cells must be
    # resizable (not matched); an off-path sentinel must be protected (matched).
    on_path_resizable = all(not pat.match(c) for c in wp.stages)
    off_path_protected = bool(pat.match("__some_other_cell__"))
    return on_path_resizable and off_path_protected


# --- per-PDK validation (roadmap P4b) --------------------------------------

def recipe_pdk_warning(recipe: "FixRecipe | FlowErrorRecipe", pdk: Optional[str]) -> Optional[str]:
    """A warning if ``recipe`` is being applied outside its validated PDK set.

    Returns ``None`` when the PDK is in the recipe's validated set (or when no PDK
    is recorded — we can't tell, so we don't cry wolf). Recipes still apply on an
    unvalidated PDK; this only surfaces that their tuning is unproven there, so the
    loop/agent can audit. The recipe's config variables themselves are flow-level
    (PDK-agnostic) — it is the *numbers* that may need re-tuning.
    """
    if not pdk:
        return None
    proven = ", ".join(recipe.validated_pdks)
    family = resolve_family(pdk)
    if family is None:
        return (
            f"{recipe.name}: PDK {pdk!r} is unrecognised (validated on {proven}); "
            "verify the recipe's tuning before trusting its proposal."
        )
    if family not in recipe.validated_pdks:
        return (
            f"{recipe.name}: validated on {proven}, not {family}; the proposed "
            "change is a starting point — re-tune/verify on this PDK."
        )
    return None


def pdk_recipe_warnings(metrics: RunMetrics) -> list[str]:
    """PDK-validation warnings for every recipe that matches this run."""
    pdk = metrics.provenance.pdk
    warnings = [recipe_pdk_warning(r, pdk) for r in match_recipes(metrics)]
    return [w for w in warnings if w]


def classify(metrics: RunMetrics) -> OutcomeClass:
    """Route a completed run (spec §4): clean / pattern-known / needs-judgment.

    ``FLOW_ERROR`` is decided by the flow wrapper (did the flow finish?), not
    here — this function assumes a completed run whose metrics were ingested.
    """
    # Structured lint escalation (observability arc O-1): an inferred latch /
    # undriven / multiply-driven net is a functional RTL bug no physical metric
    # will reveal — a run can be "signoff clean + timing met" and still be wrong.
    # Such a run must not be reported CLEAN; surface it to judgment. Lower-signal
    # lint (width truncation, implicit net) informs the report but doesn't escalate.
    from .lintwarn import escalating_warnings

    if escalating_warnings(getattr(metrics, "lint", []) or []):
        return OutcomeClass.NEEDS_JUDGMENT

    clean_signoff = metrics.signoff.clean
    setup_met = metrics.timing.setup_met
    if clean_signoff and setup_met:
        return OutcomeClass.CLEAN

    matched = match_recipes(metrics)
    if any(r.auto for r in matched):
        return OutcomeClass.PATTERN_KNOWN
    return OutcomeClass.NEEDS_JUDGMENT


# --- flow-error recipes ----------------------------------------------------
# A flow *abort* produces no metrics, so these recipes are keyed on the parsed
# :class:`~mandalathread.models.FlowErrorKind` and propose a mutation from the live
# *config* (not metrics). Recoverable aborts get an auto recipe + retry; the rest
# have no entry and the loop escalates to judgment.

# An abort overflowed the core, so step utilisation down harder than the in-signoff
# congestion recipe (5) — a placement that won't even start needs real room.
FLOW_ERROR_UTIL_STEP = 10


def _relax_util_after_abort(config: dict[str, Any]) -> dict[str, Any]:
    current = config.get("FP_CORE_UTIL", 50)
    try:
        lowered = max(5, int(current) - FLOW_ERROR_UTIL_STEP)
    except (TypeError, ValueError):
        return {}
    return {"FP_CORE_UTIL": lowered}


@dataclass
class FlowErrorRecipe:
    name: str
    kind: FlowErrorKind
    propose: Callable[[dict[str, Any]], dict[str, Any]]  # takes the live config
    rationale: str
    config_vars: list[str] = field(default_factory=list)
    auto: bool = True  # False => classification only; escalate to judgment
    validated_pdks: tuple[str, ...] = DEFAULT_VALIDATED_PDKS  # P4b: proven-on set


FLOW_ERROR_RECIPES: dict[FlowErrorKind, FlowErrorRecipe] = {
    FlowErrorKind.PLACEMENT_OVERFLOW: FlowErrorRecipe(
        name="placement_overflow_relax_util",
        kind=FlowErrorKind.PLACEMENT_OVERFLOW,
        propose=_relax_util_after_abort,
        rationale="Placement aborted because the design overflows the core area; "
        "lower FP_CORE_UTIL to give it room, then retry.",
        config_vars=["FP_CORE_UTIL"],
    ),
    FlowErrorKind.ROUTE_CONGESTION: FlowErrorRecipe(
        name="route_congestion_relax_util",
        kind=FlowErrorKind.ROUTE_CONGESTION,
        propose=_relax_util_after_abort,
        rationale="Routing failed to converge (congestion); lower FP_CORE_UTIL to "
        "spread cells and ease routing, then retry.",
        config_vars=["FP_CORE_UTIL"],
    ),
}


def match_flow_error_recipe(kind: FlowErrorKind) -> Optional[FlowErrorRecipe]:
    """The auto recipe for a recoverable flow-error kind, or ``None`` (escalate).

    ``OOM`` / ``TOOL_CRASH`` / ``UNKNOWN`` have no recipe — retrying with a config
    tweak won't help, so the loop surfaces them to judgment instead of looping.
    """
    recipe = FLOW_ERROR_RECIPES.get(kind)
    return recipe if recipe is not None and recipe.auto else None
