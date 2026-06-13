from pathlib import Path

import pytest

from tapewright.flow import LibreLaneRunner, RunResult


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
