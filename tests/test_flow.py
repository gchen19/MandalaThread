import shutil
import types
from pathlib import Path

import pytest

from mandalathread import flow
from mandalathread.flow import LibreLaneRunner, RunResult, classify_flow_error
from mandalathread.models import FlowErrorKind

FIXTURES = Path(__file__).parent / "fixtures" / "report"


def _make_run_dir(design_dir: Path) -> Path:
    """A real RUN_* dir under the design, built from the clean report fixture."""
    run_dir = design_dir / "runs" / "RUN_2026-01-01_00-00-00"
    shutil.copytree(FIXTURES / "clean_run", run_dir)
    return run_dir


def _fake_proc(returncode: int = 0):
    return types.SimpleNamespace(returncode=returncode, stdout="ok", stderr="")


def test_nix_command_wraps_librelane():
    r = LibreLaneRunner(
        base_config_path="/d/config.yaml",
        librelane_repo="/repo",
        pdk_root="/pdk",
        use_nix=True,
    )
    cmd = r._command(Path("/d/config.tw.json"))
    assert cmd[0] == "nix-shell"
    assert "--run" in cmd
    inner = cmd[-1]
    assert "librelane" in inner
    assert "config.tw.json" in inner
    assert "--pdk-root" in inner


def test_direct_command_without_nix():
    r = LibreLaneRunner(base_config_path="/d/config.yaml", use_nix=False)
    cmd = r._command(Path("/d/c.json"))
    assert cmd[0] == "librelane"
    assert "/d/c.json" in cmd


def test_command_passes_pdk_for_ciel_family_resolution():
    # In ciel mode LibreLane resolves the PDK *family* from --pdk (default sky130A),
    # so a non-sky130 config must pass --pdk or the lookup lands in the wrong tree.
    r = LibreLaneRunner(base_config_path="/d/config.yaml", use_nix=False)
    cmd = r._command(Path("/d/c.json"), pdk="gf180mcuD")
    assert "--pdk" in cmd and cmd[cmd.index("--pdk") + 1] == "gf180mcuD"
    # No PDK -> no --pdk flag (let LibreLane keep its default).
    assert "--pdk" not in r._command(Path("/d/c.json"))


def test_use_nix_requires_repo():
    r = LibreLaneRunner(base_config_path="/d/config.yaml", use_nix=True)
    with pytest.raises(ValueError):
        r._command(Path("/d/c.json"))


def test_relative_base_config_is_resolved_absolute(tmp_path, monkeypatch):
    # A relative config path must become absolute, or the flow subprocess (run
    # with cwd=librelane_repo) resolves the written config against the wrong dir.
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    monkeypatch.chdir(tmp_path)
    r = LibreLaneRunner(base_config_path="config.yaml", use_nix=False)
    assert r.base_config_path.is_absolute()
    assert r.design_dir.is_absolute()


def test_runresult_summary_handles_missing_metrics():
    rr = RunResult(success=False, returncode=2, metrics=None)
    s = rr.summary()
    assert s["success"] is False
    assert s["wns_ns"] is None
    assert s["report_path"] is None


def test_run_emits_report_card(tmp_path, monkeypatch):
    """A successful run auto-emits a report card into its run dir (harden+iterate)."""
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    run_dir = _make_run_dir(tmp_path)
    monkeypatch.setattr(flow.subprocess, "run", lambda *a, **k: _fake_proc(0))

    result = LibreLaneRunner(
        base_config_path=tmp_path / "config.yaml", use_nix=False
    ).run({"DESIGN_NAME": "x"})

    assert result.success
    assert result.report_path == run_dir / "report.md"
    assert "CLEAN SIGNOFF" in result.report_path.read_text()
    assert result.summary()["report_path"] == str(run_dir / "report.md")


def test_auto_report_can_be_disabled(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    run_dir = _make_run_dir(tmp_path)
    monkeypatch.setattr(flow.subprocess, "run", lambda *a, **k: _fake_proc(0))

    result = LibreLaneRunner(
        base_config_path=tmp_path / "config.yaml", use_nix=False, auto_report=False
    ).run({"DESIGN_NAME": "x"})

    assert result.report_path is None
    assert not (run_dir / "report.md").exists()


def test_failed_run_emits_no_report(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    run_dir = _make_run_dir(tmp_path)
    monkeypatch.setattr(flow.subprocess, "run", lambda *a, **k: _fake_proc(1))

    result = LibreLaneRunner(
        base_config_path=tmp_path / "config.yaml", use_nix=False
    ).run({"DESIGN_NAME": "x"})

    assert not result.success
    assert result.report_path is None  # no metrics ingested on a failed flow


# --- flow-error classification (P1b) ---------------------------------------
def _err_run_dir(tmp_path: Path, text: str, steps=()) -> Path:
    rd = tmp_path / "runs" / "RUN_err"
    rd.mkdir(parents=True)
    (rd / "error.log").write_text(text)
    for d in steps:
        (rd / d).mkdir()
    return rd


def test_classify_flow_error_placement_overflow(tmp_path):
    rd = _err_run_dir(
        tmp_path, "[GPL-0301] Utilization 106.585 % exceeds 100%.\n",
        steps=["12-openroad-floorplan", "13-openroad-globalplacement"],
    )
    fe = classify_flow_error(rd)
    assert fe.kind is FlowErrorKind.PLACEMENT_OVERFLOW
    assert "GPL-0301" in fe.detail
    assert fe.step == "13-openroad-globalplacement"  # newest step dir


def test_classify_flow_error_detailed_placement(tmp_path):
    rd = _err_run_dir(tmp_path, "[DPL-0036] Detailed placement failed.\n")
    assert classify_flow_error(rd).kind is FlowErrorKind.PLACEMENT_OVERFLOW


def test_classify_flow_error_route_congestion(tmp_path):
    rd = _err_run_dir(tmp_path, "[ERROR DRT-0033] Failed to detailed route.\n")
    assert classify_flow_error(rd).kind is FlowErrorKind.ROUTE_CONGESTION


def test_classify_flow_error_unknown(tmp_path):
    rd = _err_run_dir(tmp_path, "an unrecognised failure\n")
    fe = classify_flow_error(rd)
    assert fe.kind is FlowErrorKind.UNKNOWN
    assert fe.detail == "an unrecognised failure"


def test_classify_flow_error_falls_back_to_log_tail(tmp_path):
    rd = tmp_path / "runs" / "RUN_z"
    rd.mkdir(parents=True)  # no error.log
    fe = classify_flow_error(rd, log_tail="terminate called: std::bad_alloc")
    assert fe.kind is FlowErrorKind.OOM


def test_run_appends_history(tmp_path, monkeypatch):
    """A run appends a record to the design's history (P1c)."""
    from mandalathread import history

    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    _make_run_dir(tmp_path)
    monkeypatch.setattr(flow.subprocess, "run", lambda *a, **k: _fake_proc(0))

    LibreLaneRunner(
        base_config_path=tmp_path / "config.yaml", use_nix=False
    ).run({"DESIGN_NAME": "x"})

    recs = history.load_history(tmp_path)
    assert len(recs) == 1
    assert recs[0]["success"] is True
    assert recs[0]["metrics"]["signoff_clean"] is True
    assert recs[0]["config_hash"] is not None
