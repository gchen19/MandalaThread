import shutil
import types
from pathlib import Path

import pytest

from tapewright import flow
from tapewright.flow import LibreLaneRunner, RunResult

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
