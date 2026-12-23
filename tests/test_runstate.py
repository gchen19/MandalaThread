"""Run state: passed, failed checks, aborted or never started."""

from __future__ import annotations

import json
import os

import pytest
from captured_runs import unfinish, unpack

from mandalathread import runstate as rs


@pytest.fixture
def run(tmp_path):
    return lambda name: unpack(name, tmp_path / "runs" / name)


def test_real_outcomes(run):
    clean = rs.inspect_run(run("clean"))
    assert (clean.status, clean.aborted_step, clean.deferred_steps) == (rs.PASSED, None, [])
    assert clean.pdk == "sky130A" and clean.librelane_version == "3.0.4"

    abort = rs.inspect_run(run("placement_abort"))
    assert abort.status == rs.ABORTED
    assert abort.aborted_step.name == "24-openroad-globalplacementskipio"
    assert abort.aborted_step.step_id == "OpenROAD.GlobalPlacementSkipIO"

    # A deferred checker never writes state_out.json, but it did not stop the flow.
    late = rs.inspect_run(run("setup_deferred"))
    assert late.status == rs.FAILED_CHECKS and late.aborted_step is None
    assert [s.step_id for s in late.deferred_steps] == ["Checker.SetupViolations"]


def test_abort_is_the_last_unfinished_step(run):
    """An earlier deferred checker must not be blamed for a later abort."""
    r = run("legalization_abort")
    early = unfinish(r, "-checker-powergridviolations")
    st = rs.inspect_run(r)
    assert st.aborted_step.name == "32-openroad-repairdesignpostgpl"
    assert [s.path for s in st.deferred_steps] == [early]


def test_metrics_and_views_of_an_aborted_run(run):
    st = rs.inspect_run(run("legalization_abort"))
    assert st.metrics()["design__core__bbox"]
    assert {"odb", "sdc", "nl"} <= set(st.views())


def test_flow_complete_only_counts_for_the_last_invocation(run):
    r = run("clean")
    log = r / "flow.log"
    log.write_text(log.read_text() + "Running 'Checker.LVS' at …\n")  # resumed, then died
    assert rs.flow_completed(r) is False
    assert rs.inspect_run(r).status == rs.FAILED_CHECKS


def test_missing_flow_log_is_no_evidence(run):
    r = run("clean")
    (r / "flow.log").unlink()
    assert rs.inspect_run(r).status == rs.PASSED


def test_empty_directories(tmp_path):
    wokwi = tmp_path / "runs" / "wokwi"  # what the Tiny Tapeout action makes first
    wokwi.mkdir(parents=True)
    assert rs.inspect_run(wokwi).status == rs.NOT_STARTED
    (tmp_path / "other").mkdir()
    assert rs.inspect_run(tmp_path / "other").status == rs.NOT_A_RUN
    assert rs.inspect_run(tmp_path / "missing").status == rs.NOT_A_RUN


def test_steps_sort_by_number(tmp_path):
    for n in ("100-b", "9-a", "10-a", "notastep"):
        (tmp_path / n).mkdir()
    assert [s.name for s in rs.step_dirs(tmp_path)] == ["9-a", "10-a", "100-b"]


@pytest.mark.parametrize("layout", ["runs/wokwi", "librelane/runs/RUN_1", "runs/any-name"])
def test_find_runs_in_every_known_layout(tmp_path, layout):
    unpack("placement_abort", tmp_path / layout)
    assert rs.find_runs(tmp_path) == [tmp_path / layout]
    assert rs.find_runs(tmp_path / layout) == [tmp_path / layout]


def test_newest_run_is_by_activity_not_by_name(tmp_path):
    old = unpack("clean", tmp_path / "runs" / "zzz")
    new = unpack("clean", tmp_path / "runs" / "aaa")
    os.utime(old / "flow.log", (1000, 1000))
    os.utime(new / "flow.log", (2000, 2000))
    (old / "report.md").write_text("written later")
    assert rs.find_runs(tmp_path)[-1] == new


def test_damaged_files_do_not_raise(run):
    r = run("setup_deferred")
    (r / "resolved.json").write_text("{not json")
    (r / "final" / "metrics.json").write_text("[]")
    st = rs.inspect_run(r)
    assert st.status == rs.FAILED_CHECKS and st.resolved == {}


def test_a_copied_signoff_folder_is_not_a_run(tmp_path):
    (tmp_path / "resolved.json").write_text('{"DESIGN_NAME": "x"}')
    assert rs.inspect_run(tmp_path).status == rs.NOT_STARTED
    (tmp_path / "gds").mkdir()
    assert rs.inspect_run(tmp_path).status == rs.NOT_A_RUN
    (tmp_path / "flow.log").write_text("Starting")
    assert rs.inspect_run(tmp_path).status == rs.NOT_STARTED


@pytest.mark.parametrize("resolved", [
    '{"VERILOG_DEFINES": 5, "SETUP_VIOLATION_CORNERS": 3, "TIMING_VIOLATION_CORNERS": 7}',
    "[" * 200_000,
    '{"PDK": {}, "DIE_AREA": 1, "meta": 4, "FP_CORE_UTIL": []}',
], ids=["wrong types", "too deep", "more wrong types"])
def test_damaged_config_never_raises(resolved, tmp_path):
    from mandalathread.diagnose import diagnose, to_markdown

    run = unpack("setup_deferred", tmp_path)
    (run / "resolved.json").write_text(resolved)
    metrics = json.loads((run / "final" / "metrics.json").read_text())
    metrics["klayout__drc_error__count"] = 10**400
    (run / "final" / "metrics.json").write_text(json.dumps(metrics))
    assert to_markdown(diagnose(run))


def test_a_step_with_only_a_broken_log_link(tmp_path):
    from mandalathread.evidence import step_log

    (tmp_path / "x.log").symlink_to(tmp_path / "gone")
    assert step_log(tmp_path) is None


def test_a_resumed_run_is_judged_by_its_last_attempt(tmp_path):
    run = unpack("clean", tmp_path)
    old = run / "03-checker-holdviolations"  # stopped the first attempt
    old.mkdir()
    (old / "state_in.json").write_text("{}")
    assert rs.inspect_run(run).status == rs.PASSED  # flow.log says so
    (run / "flow.log").unlink()
    later = run / "990-checker-holdviolations"
    later.mkdir()
    assert rs.inspect_run(run).status == rs.PASSED
    later.rmdir()
    for p in run.glob("*-checker-holdviolations"):
        if p != old:
            p.rename(p.with_name(p.name + "-x"))
    assert rs.inspect_run(run).status == rs.FAILED_CHECKS


def test_the_newest_run_may_never_have_started(tmp_path):
    ok = unpack("clean", tmp_path / "runs" / "a")
    os.utime(ok / "flow.log", (1, 1))
    os.utime(ok / "resolved.json", (1, 1))
    died = tmp_path / "runs" / "b"
    died.mkdir()
    (died / "flow.log").write_text("Starting")
    assert rs.find_runs(tmp_path) == [ok, died]


def test_the_last_timing_analysis_counts_by_number_not_by_name(tmp_path):
    from mandalathread import ingest

    for step in ("55-openroad-stapostpnr", "115-openroad-stapostpnr"):
        (tmp_path / step / "nom_tt").mkdir(parents=True)
        (tmp_path / step / "nom_tt" / "checks.rpt").write_text("")
    assert ingest.newest_timing(tmp_path)[0].name == "115-openroad-stapostpnr"
