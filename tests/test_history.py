from pathlib import Path

from mandalathread import history
from mandalathread.models import Area, RunMetrics, Signoff, Timing

FIXTURES = Path(__file__).parent / "fixtures" / "report"


def _m(wns=0.0, drc=0, util=50.0):
    return RunMetrics(
        timing=Timing(wns_ns=wns),
        signoff=Signoff(
            drc_pass=(drc == 0), lvs_pass=True, antenna_pass=True, drc_violation_count=drc
        ),
        area=Area(utilization_pct=util, die_area_um2=16000.0),
    )


def test_append_and_load_history(tmp_path):
    history.append_run(tmp_path, run_dir=tmp_path / "runs" / "RUN_a",
                       config={"FP_CORE_UTIL": 70}, metrics=_m(drc=3))
    history.append_run(tmp_path, run_dir=tmp_path / "runs" / "RUN_b",
                       config={"FP_CORE_UTIL": 65}, metrics=_m(drc=0))
    recs = history.load_history(tmp_path)
    assert [r["run_id"] for r in recs] == ["RUN_a", "RUN_b"]
    assert recs[0]["metrics"]["drc"] == 3 and recs[1]["metrics"]["drc"] == 0
    assert recs[0]["config_hash"] != recs[1]["config_hash"]


def test_load_history_missing_is_empty(tmp_path):
    assert history.load_history(tmp_path) == []


def test_config_hash_is_order_independent():
    assert history.config_hash({"A": 1, "B": 2}) == history.config_hash({"B": 2, "A": 1})


def test_append_records_flow_error(tmp_path):
    history.append_run(tmp_path, run_dir=None, config={"x": 1}, metrics=None,
                       success=False, flow_error="placement_overflow")
    rec = history.load_history(tmp_path)[0]
    assert rec["success"] is False
    assert rec["flow_error"] == "placement_overflow"
    assert rec["metrics"] is None


def test_diff_runs_from_fixtures():
    d = history.diff_runs(FIXTURES / "clean_run", FIXTURES / "setup_violation_run")
    assert d["run_a"] == "clean_run" and d["run_b"] == "setup_violation_run"
    wns = next(r for r in d["rows"] if r["metric"] == "WNS (ns)")
    assert wns["before"] is not None and wns["after"] is not None
    assert wns["delta"] is not None  # numeric delta computed
