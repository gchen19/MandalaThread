from tapewright.models import Area, Provenance, RunMetrics, Signoff, Timing
from tapewright.patterns import OutcomeClass, classify, match_recipes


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
