from mandalathread.models import Area, FlowErrorKind, Provenance, RunMetrics, Signoff, Timing
from mandalathread.patterns import (
    OutcomeClass,
    classify,
    match_flow_error_recipe,
    match_recipes,
)


def _clean_run() -> RunMetrics:
    return RunMetrics(
        timing=Timing(wns_ns=0.0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
    )


def test_clean_run_classifies_clean():
    assert classify(_clean_run()) is OutcomeClass.CLEAN
    assert match_recipes(_clean_run()) == []


def test_antenna_violation_is_pattern_known():
    rm = _clean_run()
    rm.signoff.antenna_pass = False
    rm.routing.antenna_violations = 3
    names = [r.name for r in match_recipes(rm)]
    assert "antenna_diode_insertion" in names
    assert classify(rm) is OutcomeClass.PATTERN_KNOWN
    recipe = next(r for r in match_recipes(rm) if r.name == "antenna_diode_insertion")
    assert recipe.propose(rm) == {"RUN_HEURISTIC_DIODE_INSERTION": True}


def test_small_setup_violation_proposes_resizer():
    rm = _clean_run()
    rm.timing.wns_ns = -0.2  # small negative
    recipe = next(r for r in match_recipes(rm) if r.name == "setup_slack_resizer")
    assert recipe.auto is True
    assert recipe.propose(rm) == {
        "RUN_POST_GRT_RESIZER_TIMING": True,
        "RUN_POST_GRT_DESIGN_REPAIR": True,
    }
    assert classify(rm) is OutcomeClass.PATTERN_KNOWN


def test_large_setup_violation_needs_judgment_and_relaxes_clock():
    rm = _clean_run()
    rm.timing.wns_ns = -2.0  # large negative
    rm.timing.clock_period_ns = 10.0
    names = [r.name for r in match_recipes(rm)]
    assert "setup_relax_clock" in names
    recipe = next(r for r in match_recipes(rm) if r.name == "setup_relax_clock")
    assert recipe.auto is False  # deliberate PPA tradeoff -> escalate
    assert recipe.propose(rm) == {"CLOCK_PERIOD": 11.0}
    # No *auto* recipe matches -> needs judgment.
    assert classify(rm) is OutcomeClass.NEEDS_JUDGMENT


def test_congestion_lowers_utilisation():
    rm = RunMetrics(
        timing=Timing(wns_ns=0.0),
        area=Area(utilization_pct=88.0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        provenance=Provenance(config_snapshot={"FP_CORE_UTIL": 45}),
    )
    recipe = next(r for r in match_recipes(rm) if r.name == "congestion_lower_util")
    assert recipe.propose(rm) == {"FP_CORE_UTIL": 40}


def test_near_zero_cells_flags_for_review():
    rm = RunMetrics(area=Area(instance_count=1))
    recipe = next(r for r in match_recipes(rm) if r.name == "near_zero_cells")
    assert recipe.auto is False
    assert recipe.propose(rm) == {}


def test_placement_overflow_flow_error_recipe_lowers_util():
    recipe = match_flow_error_recipe(FlowErrorKind.PLACEMENT_OVERFLOW)
    assert recipe is not None and recipe.name == "placement_overflow_relax_util"
    assert recipe.propose({"FP_CORE_UTIL": 90}) == {"FP_CORE_UTIL": 80}  # step 10
    assert recipe.propose({"FP_CORE_UTIL": 8}) == {"FP_CORE_UTIL": 5}  # clamps at floor


def test_route_congestion_flow_error_has_recipe():
    assert match_flow_error_recipe(FlowErrorKind.ROUTE_CONGESTION) is not None


def test_unrecoverable_flow_errors_have_no_recipe():
    for kind in (FlowErrorKind.TOOL_CRASH, FlowErrorKind.OOM, FlowErrorKind.UNKNOWN):
        assert match_flow_error_recipe(kind) is None


# --- macro-aware recipe (order 09: SRAM macro) -----------------------------
import json as _json
from pathlib import Path as _Path

from mandalathread import ingest as _ingest

_FIX = _Path(__file__).parent / "fixtures"


def _macro_run() -> RunMetrics:
    """A macro-bearing, congested run built from the SRAM fixtures."""
    metrics = _json.loads((_FIX / "sram_metrics.json").read_text())
    resolved = _json.loads((_FIX / "sram_resolved.json").read_text())
    area = _ingest.area_from_metrics(metrics)
    area.macro_count = _ingest.macro_count_from_resolved(resolved)
    return RunMetrics(
        timing=Timing(wns_ns=0.0),
        area=area,
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        provenance=Provenance(config_snapshot=resolved),
    )


def test_macro_congestion_fires_macro_recipe():
    rm = _macro_run()
    assert rm.area.macro_count == 1
    names = [r.name for r in match_recipes(rm)]
    assert "macro_halo_relief" in names
    recipe = next(r for r in match_recipes(rm) if r.name == "macro_halo_relief")
    proposal = recipe.propose(rm)
    # widens the macro halo a conservative step and ensures PDN-over-macro
    assert proposal["FP_MACRO_HORIZONTAL_HALO"] == 15
    assert proposal["FP_MACRO_VERTICAL_HALO"] == 15
    assert proposal["PDN_CONNECT_MACROS_TO_GRID"] is True


def test_macro_recipe_does_not_fire_without_a_macro():
    # same congestion symptom but NO macro -> macro recipe must stay silent
    rm = RunMetrics(
        timing=Timing(wns_ns=0.0),
        area=Area(utilization_pct=85.0, macro_count=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
    )
    names = [r.name for r in match_recipes(rm)]
    assert "macro_halo_relief" not in names
    assert "congestion_lower_util" in names      # the generic congestion recipe still fires
