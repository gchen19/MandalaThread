from mandalathread.flow import RunResult
from mandalathread.iterate import iterate
from mandalathread.judgment import heuristic_judge
from mandalathread.models import Area, RunMetrics, Signoff, Timing
from mandalathread.diagnose import Diagnosis
from mandalathread.models import OutcomeClass
from mandalathread.rules import Fix
from mandalathread.verify import TestCase as Case, TestResults as Results  # aliased: avoid pytest Test* collection


def _clean() -> RunMetrics:
    return RunMetrics(
        timing=Timing(wns_ns=0.0, hold_violations=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        area=Area(instance_count=1226),
    )


def _antenna() -> RunMetrics:
    m = _clean()
    m.signoff.antenna_pass = False
    m.routing.antenna_violations = 2
    return m


def _ok(metrics) -> RunResult:
    return RunResult(success=True, returncode=0, metrics=metrics)


def test_loop_converges_after_applying_recipe():
    def run_fn(config):
        # Once antenna repair tries harder, the antenna violation is gone.
        return _ok(_clean()) if config.get("DRT_ANTENNA_REPAIR_ITERS") else _ok(_antenna())

    result = iterate(run_fn, base_config={"DESIGN_NAME": "x"}, budget=5)

    assert result.converged is True
    assert result.final_outcome is OutcomeClass.CLEAN
    assert len(result.iterations) == 2
    first = result.iterations[0]
    assert first.decision == "antenna_repair_effort"
    assert first.config_changes["DRT_ANTENNA_REPAIR_ITERS"] == 10
    assert result.iterations[1].decision == "accepted"


def _congested(util_pct: float, drc: int, fp_core_util: int) -> RunMetrics:
    """A completed run with routing DRCs (congestion), setup met, otherwise clean."""
    m = _clean()
    m.area.utilization_pct = util_pct
    m.routing.drc_violations = drc
    m.signoff.drc_pass = drc == 0
    m.provenance.config_snapshot = {"FP_CORE_UTIL": fp_core_util}
    return m


def test_congestion_loop_converges_by_lowering_util():
    # Routing DRCs at high utilisation; the congestion recipe steps FP_CORE_UTIL
    # down 5 points at a time until the router has room and signoff goes clean.
    # (Mirrors the live designs/congestion_demo run, where util stepped
    # 87.8% -> 81.6% -> 75.3%; here the DRCs clear once util drops below 65 so the
    # loop reaches CLEAN deterministically.)
    def run_fn(config):
        util = int(config.get("FP_CORE_UTIL", 70))
        if util >= 65:
            return _ok(_congested(util_pct=88.0, drc=12, fp_core_util=util))
        m = _clean()
        m.area.utilization_pct = 74.0
        m.provenance.config_snapshot = {"FP_CORE_UTIL": util}
        return _ok(m)

    result = iterate(
        run_fn, base_config={"DESIGN_NAME": "dotprod4", "FP_CORE_UTIL": 70}, budget=5
    )

    assert result.converged is True
    assert result.final_outcome is OutcomeClass.CLEAN
    # 70 -> 65 (still congested) -> 60 (clean) -> accepted.
    assert result.iterations[0].decision == "lower_core_util"
    assert result.iterations[0].config_changes == {"FP_CORE_UTIL": 65}
    assert result.iterations[1].decision == "lower_core_util"
    assert result.iterations[1].config_changes == {"FP_CORE_UTIL": 60}
    assert result.iterations[-1].decision == "accepted"


def test_regression_guard_reverts_when_fix_worsens_timing():
    # iter0 is congested (DRC) -> congestion recipe lowers util; the re-run comes
    # back with WORSE timing. The guard reverts + escalates instead of marching on.
    m0 = _congested(util_pct=88.0, drc=12, fp_core_util=70)  # wns 0.0
    m1 = _congested(util_pct=83.0, drc=12, fp_core_util=65)
    m1.timing.wns_ns = -1.0  # the fix regressed setup timing
    runs = iter([m0, m1])

    result = iterate(lambda c: _ok(next(runs)), base_config={"FP_CORE_UTIL": 70}, budget=5)

    assert result.converged is False
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert result.iterations[0].decision == "lower_core_util"
    assert result.iterations[-1].decision == "revert"
    assert "WNS +0.000 → -1.000 ns" in result.iterations[-1].rationale


def test_loop_stops_on_flow_error():
    def run_fn(config):
        return RunResult(success=False, returncode=1, metrics=None, log_tail="boom")

    result = iterate(run_fn, base_config={}, budget=3)
    assert result.converged is False
    assert result.final_outcome is OutcomeClass.FLOW_ERROR
    assert result.iterations[0].decision == "flow_error"


def _abort(*fixes: Fix) -> RunResult:
    return RunResult(
        success=False, returncode=2, metrics=None,
        diagnosis=Diagnosis("runs/x", "aborted", "incomplete", "[GPL-0301] too full.",
                            fixes=list(fixes)))


def _lower_util(to: int) -> Fix:
    return Fix("lower_core_util", "Lower it.", "No room.",
               changes={"FP_CORE_UTIL": to}, auto=True)


def test_abort_recovers_through_the_diagnosis():
    def run_fn(config):
        util = int(config["FP_CORE_UTIL"])
        return _abort(_lower_util(util - 10)) if util > 75 else _ok(_clean())

    result = iterate(run_fn, base_config={"FP_CORE_UTIL": 90}, budget=5)
    assert result.converged is True
    assert [it.config_changes for it in result.iterations] == [
        {"FP_CORE_UTIL": 80}, {"FP_CORE_UTIL": 70}, {}]
    assert result.iterations[0].outcome is OutcomeClass.FLOW_ERROR
    assert "GPL-0301" in result.iterations[0].rationale


def test_abort_without_a_known_fix_stops():
    result = iterate(lambda c: _abort(), base_config={}, budget=3)
    assert result.final_outcome is OutcomeClass.FLOW_ERROR
    assert [it.decision for it in result.iterations] == ["flow_error"]


def test_abort_with_only_a_manual_fix_escalates_and_names_it():
    tiles = Fix("tt_more_tiles", "Use 1x2.", "Too full.", "info.yaml", {"tiles": "1x2"})
    result = iterate(lambda c: _abort(tiles), base_config={}, budget=3)
    assert [it.decision for it in result.iterations] == ["escalate"]
    assert "Use 1x2." in result.iterations[0].rationale


def test_fix_already_in_place_is_not_repeated():
    result = iterate(lambda c: _abort(_lower_util(5)), base_config={"FP_CORE_UTIL": 5},
                     budget=5)
    assert [it.decision for it in result.iterations] == ["escalate"]


def test_failed_run_with_clean_metrics_is_not_accepted():
    """LibreLane failed over something its metrics do not show."""
    d = Diagnosis("runs/x", "failed_checks", "violations", "netlist assign statements.")
    result = iterate(
        lambda c: RunResult(success=False, returncode=2, metrics=_clean(), diagnosis=d),
        base_config={}, budget=3)
    assert result.converged is False
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert "assign statements" in result.iterations[-1].rationale


def test_loop_escalates_on_judgment():
    def run_fn(config):
        m = _clean()
        m.timing.wns_ns = -3.0  # large setup gap -> non-auto recipe only
        m.timing.clock_period_ns = 10.0
        return _ok(m)

    result = iterate(run_fn, base_config={}, budget=3)
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert result.iterations[-1].decision == "escalate"
    assert "relax_clock" in result.iterations[-1].rationale


def test_loop_moves_to_the_next_fix_then_escalates():
    # The antenna violation survives everything: each fix is tried once, then stop.
    def run_fn(config):
        m = _antenna()
        m.provenance.config_snapshot = dict(config)
        return _ok(m)

    result = iterate(run_fn, base_config={}, budget=5)
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert [it.decision for it in result.iterations] == [
        "antenna_repair_effort", "antenna_heuristic_diodes", "escalate"]


def test_judgment_layer_closes_large_setup_gap():
    # Large setup gap -> no auto recipe -> the judge relaxes the clock -> clean.
    def run_fn(config):
        period = float(config.get("CLOCK_PERIOD", 10.0))
        m = _clean()
        if period < 12.0:  # clock still too tight
            m.timing.wns_ns = -2.0
            m.timing.clock_period_ns = period
            m.provenance.config_snapshot = {"CLOCK_PERIOD": period}
        return _ok(m)

    result = iterate(
        run_fn, base_config={"CLOCK_PERIOD": 10.0}, budget=5, judge=heuristic_judge
    )

    assert result.converged is True
    assert result.iterations[0].decision == "judgment"
    assert result.iterations[0].config_changes == {"CLOCK_PERIOD": 12.6}
    assert result.iterations[-1].decision == "accepted"


def test_no_judge_still_escalates():
    def run_fn(config):
        m = _clean()
        m.timing.wns_ns = -2.0
        m.timing.clock_period_ns = 10.0
        return _ok(m)

    result = iterate(run_fn, base_config={"CLOCK_PERIOD": 10.0}, budget=3)  # no judge
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert result.iterations[-1].decision == "escalate"


def test_judgment_declines_then_escalates():
    # near-zero cells: the judge has nothing actionable to propose -> escalate.
    result = iterate(
        lambda c: _ok(RunMetrics(area=Area(instance_count=1))),
        base_config={}, budget=3, judge=heuristic_judge,
    )
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert result.iterations[-1].decision == "escalate"


def _fail_tb() -> Results:
    return Results(total=2, failures=1, cases=[
        Case(name="test_a", status="passed"),
        Case(name="test_b", status="failed", message="assert duty"),
    ])


def _pass_tb() -> Results:
    return Results(total=1, cases=[Case(name="test_a", status="passed")])


def test_verify_gate_blocks_harden_on_failure():
    # A failing testbench is caught before any hardening (P3b).
    hardened = []

    def run_fn(config):
        hardened.append(config)
        return _ok(_clean())

    result = iterate(run_fn, base_config={}, budget=3, verify_fn=_fail_tb)

    assert result.converged is False
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert result.iterations[0].decision == "verify_failed"
    assert "test_b" in result.iterations[0].rationale
    assert hardened == []  # never hardened broken RTL


def test_verify_gate_passes_then_hardens():
    result = iterate(lambda c: _ok(_clean()), base_config={}, budget=3, verify_fn=_pass_tb)
    assert result.converged is True
    assert result.iterations[-1].decision == "accepted"


def test_second_pdk_converges_through_same_loop():
    # P4b acceptance: a non-sky130 design closes through the *same* loop (the
    # FP_CORE_UTIL congestion recipe is flow-level, so it applies on gf180mcu too).
    # The trajectory records the unvalidated-PDK caveat without blocking the fix.
    def run_fn(config):
        util = int(config.get("FP_CORE_UTIL", 70))
        m = _congested(util_pct=88.0, drc=12, fp_core_util=util)
        m.provenance.pdk = "gf180mcuD"
        if util < 65:  # router now has room -> clean
            m = _clean()
            m.provenance.pdk = "gf180mcuD"
            m.provenance.config_snapshot = {"FP_CORE_UTIL": util}
        return _ok(m)

    result = iterate(
        run_fn,
        base_config={"DESIGN_NAME": "gf180_demo", "FP_CORE_UTIL": 70, "PDK": "gf180mcuD"},
        budget=5,
    )

    assert result.converged is True
    assert result.final_outcome is OutcomeClass.CLEAN
    assert result.iterations[0].decision == "lower_core_util"
    # the unvalidated-PDK caveat is surfaced in the recipe's rationale
    assert "gf180mcu" in result.iterations[0].rationale
    assert "measured on sky130" in result.iterations[0].rationale
    assert result.iterations[-1].decision == "accepted"


def test_clean_first_run_accepts_immediately():
    result = iterate(lambda c: _ok(_clean()), base_config={}, budget=3)
    assert result.converged is True
    assert len(result.iterations) == 1
    assert result.iterations[0].decision == "accepted"


# --- O-7: optional, off-by-default LEC (equivalence) gate. -------------------
from mandalathread.lec import LecResult  # noqa: E402


def test_lec_gate_off_by_default_does_not_run():
    # No lec_fn passed -> the equivalence gate never runs (opt-in only).
    called = []

    def lec_fn():
        called.append(True)
        return LecResult(equivalent=True)

    result = iterate(lambda c: _ok(_clean()), base_config={}, budget=2)
    assert result.converged is True
    assert called == []  # gate stayed off


def test_lec_gate_blocks_harden_on_divergence():
    # A netlist that isn't equivalent to the RTL escalates before any harden,
    # surfacing the distinguishing counterexample.
    hardened = []

    def run_fn(config):
        hardened.append(config)
        return _ok(_clean())

    def lec_fn():
        return LecResult(
            equivalent=False, counterexample={"in_a": 0, "in_b": 1, "in_c": 0},
            top="aoi",
        )

    result = iterate(run_fn, base_config={}, budget=3, lec_fn=lec_fn)

    assert result.converged is False
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert result.iterations[0].decision == "lec_failed"
    assert "in_b=1" in result.iterations[0].rationale
    assert hardened == []  # never hardened a divergent netlist


def test_lec_gate_inconclusive_also_escalates():
    def lec_fn():
        return LecResult(equivalent=None, error="yosys exited 1")

    result = iterate(lambda c: _ok(_clean()), base_config={}, budget=2, lec_fn=lec_fn)
    assert result.converged is False
    assert result.iterations[0].decision == "lec_failed"
    assert "inconclusive" in result.iterations[0].rationale


def test_lec_gate_equivalent_then_hardens():
    result = iterate(
        lambda c: _ok(_clean()), base_config={}, budget=3,
        lec_fn=lambda: LecResult(equivalent=True),
    )
    assert result.converged is True
    assert result.iterations[-1].decision == "accepted"


def test_iteration_captures_run_dir_and_report_path(tmp_path):
    rd = tmp_path / "runs" / "RUN_x"
    rp = rd / "report.md"

    def run_fn(config):
        return RunResult(
            success=True, returncode=0, metrics=_clean(), run_dir=rd, report_path=rp
        )

    it = iterate(run_fn, base_config={}, budget=1).iterations[0]
    assert it.run_dir == str(rd)
    assert it.report_path == str(rp)
