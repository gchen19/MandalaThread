"""Routing a finished run to clean / known fix / judgment."""

import json
from pathlib import Path

import pytest
from captured_runs import edit_metrics, unpack

from mandalathread import diagnose, ingest
from mandalathread.models import Area, Provenance, RunMetrics, Signoff, Timing
from mandalathread.patterns import OutcomeClass, classify, match_recipes, summarize


def _clean_run(**config) -> RunMetrics:
    return RunMetrics(
        timing=Timing(wns_ns=0.0, hold_violations=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        provenance=Provenance(config_snapshot=config),
    )


def _fix(rm, name):
    return next(r for r in match_recipes(rm) if r.name == name)


def test_clean_run_classifies_clean():
    assert classify(_clean_run()) is OutcomeClass.CLEAN
    assert match_recipes(_clean_run()) == []


def test_missing_result_is_not_clean():
    rm = _clean_run()
    rm.timing.hold_violations = None
    assert classify(rm) is OutcomeClass.NEEDS_JUDGMENT


def test_antenna_repair_is_escalated_in_steps():
    rm = _clean_run()
    rm.routing.antenna_violations = 3
    assert classify(rm) is OutcomeClass.PATTERN_KNOWN
    first = _fix(rm, "antenna_repair_effort")
    assert first.auto and first.changes["DRT_ANTENNA_REPAIR_ITERS"] == 10
    rm.provenance.config_snapshot = dict(first.changes)  # tried, still there
    assert _fix(rm, "antenna_heuristic_diodes").changes == {
        "RUN_HEURISTIC_DIODE_INSERTION": True}


def test_small_setup_violation_gets_a_repair_pass_first():
    rm = _clean_run(CLOCK_PERIOD=10.0)
    rm.timing.wns_ns = -0.05
    f = _fix(rm, "setup_repair_after_routing")
    # RUN_POST_GRT_DESIGN_REPAIR stays out: it caused DPL-0036 on full designs.
    assert f.auto and f.changes == {"RUN_POST_GRT_RESIZER_TIMING": True}
    assert classify(rm) is OutcomeClass.PATTERN_KNOWN


def test_large_setup_violation_needs_judgment_and_relaxes_clock():
    rm = _clean_run()
    rm.timing.wns_ns = -2.0
    rm.timing.clock_period_ns = 10.0
    f = _fix(rm, "relax_clock")
    assert f.auto is False  # it changes what the chip does
    assert f.changes == {"CLOCK_PERIOD": 12.6}  # (10 + 2) * 1.05
    assert classify(rm) is OutcomeClass.NEEDS_JUDGMENT


def test_routing_drc_lowers_utilization_only_on_a_relative_die():
    rm = _clean_run(FP_CORE_UTIL=45)
    rm.routing.drc_violations = 12
    assert _fix(rm, "lower_core_util").changes == {"FP_CORE_UTIL": 40}
    rm.provenance.config_snapshot["FP_SIZING"] = "absolute"
    assert all("FP_CORE_UTIL" not in f.changes for f in match_recipes(rm))


def test_high_utilization_alone_is_not_a_problem():
    """Fill cells take a finished design to ~100 %, so this used to misfire."""
    rm = _clean_run(FP_CORE_UTIL=45)
    rm.area.utilization_pct = 96.0
    assert match_recipes(rm) == []


def test_near_zero_cells_flags_for_review():
    f = _fix(RunMetrics(area=Area(instance_count=1)), "near_zero_cells")
    assert f.auto is False and f.config_changes == {}


@pytest.mark.parametrize("name,outcome", [
    ("clean", OutcomeClass.CLEAN), ("setup_deferred", OutcomeClass.NEEDS_JUDGMENT)])
def test_classify_agrees_with_diagnose_on_real_runs(tmp_path, name, outcome):
    run = unpack(name, tmp_path)
    rm = ingest.ingest_run(run)
    assert classify(rm) is outcome
    d = diagnose.diagnose(run)
    assert [f.to_dict() for f in match_recipes(rm)] == [f.to_dict() for f in d.fixes]
    assert summarize(rm)["signoff"] == d.verdict


@pytest.mark.parametrize("metric", [
    "design__xor_difference__count", "design__critical_disconnected_pin__count",
    "design__power_grid_violation__count", "route__drc_errors"])
def test_no_check_is_silently_ignored(tmp_path, metric):
    run = unpack("clean", tmp_path)
    edit_metrics(run, **{metric: 3})
    rm = ingest.ingest_run(run)
    assert classify(rm) is not OutcomeClass.CLEAN
    assert summarize(rm)["failed_checks"]


def test_macro_run_is_not_blamed_on_its_macro():
    fix = Path(__file__).parent / "fixtures"
    metrics = json.loads((fix / "sram_metrics.json").read_text())
    resolved = json.loads((fix / "sram_resolved.json").read_text())
    rm = RunMetrics(raw=metrics, provenance=Provenance(config_snapshot=resolved))
    assert all("HALO" not in str(f.changes) for f in match_recipes(rm))
