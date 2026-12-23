import sys
from pathlib import Path

import pytest

from captured_runs import unpack

from mandalathread.flow import LibreLaneRunner, RunResult

FIXTURES = Path(__file__).parent / "fixtures" / "report"


def _runner(tmp_path, monkeypatch, body: str, **kw) -> LibreLaneRunner:
    """A runner whose ``librelane`` is a small script. The script gets the run
    directory it should create as ``run``, like the real tool."""
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    script = tmp_path / "fake_librelane.py"
    script.write_text(
        "import sys, shutil, time, pathlib\n"
        "tag = sys.argv[sys.argv.index('--run-tag') + 1]\n"
        f"run = pathlib.Path({str(tmp_path)!r}) / 'runs' / tag\n" + body)
    r = LibreLaneRunner(base_config_path=tmp_path / "config.yaml", use_nix=False, **kw)
    real = r._command
    monkeypatch.setattr(r, "_command", lambda *a, **k: [
        sys.executable, str(script), *real(*a, **k)[1:]])
    return r


CLEAN = f"shutil.copytree({str(FIXTURES / 'clean_run')!r}, run)\n"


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
    result = _runner(tmp_path, monkeypatch, CLEAN).run({"DESIGN_NAME": "x"})
    assert result.success
    assert result.report_path == result.run_dir / "report.md"
    assert "CLEAN SIGNOFF" in result.report_path.read_text()
    assert result.summary()["report_path"] == str(result.report_path)


def test_auto_report_can_be_disabled(tmp_path, monkeypatch):
    result = _runner(tmp_path, monkeypatch, CLEAN, auto_report=False).run({})
    assert result.report_path is None and not (result.run_dir / "report.md").exists()


def test_deferred_failure_still_has_metrics_and_a_diagnosis(tmp_path, monkeypatch):
    src = unpack("setup_deferred", tmp_path / "captured")
    result = _runner(tmp_path, monkeypatch,
                     f"shutil.copytree({str(src)!r}, run)\nsys.exit(2)\n").run({})
    assert not result.success and result.returncode == 2
    assert result.metrics.timing.setup_violations > 0
    assert "setup violations" in result.failure
    assert [f["name"] for f in result.summary()["fixes"]] == ["relax_clock"]


def test_abort_is_diagnosed(tmp_path, monkeypatch):
    src = unpack("placement_abort", tmp_path / "captured")
    result = _runner(tmp_path, monkeypatch,
                     f"shutil.copytree({str(src)!r}, run)\nsys.exit(2)\n").run({})
    assert result.metrics is None and result.report_path is None
    assert "GPL-0301" in result.failure


def test_an_older_run_is_never_mistaken_for_this_one(tmp_path, monkeypatch):
    unpack("clean", tmp_path / "runs" / "RUN_2099-01-01_00-00-00")
    result = _runner(tmp_path, monkeypatch, "print('no nix'); sys.exit(1)\n").run({})
    assert result.run_dir is None and result.metrics is None and result.diagnosis is None
    assert "did not start" in result.failure and "no nix" in result.log_tail


def test_run_tags_do_not_collide(tmp_path):
    (tmp_path / "config.yaml").write_text("{}")
    r = LibreLaneRunner(base_config_path=tmp_path / "config.yaml", use_nix=False)
    first = r.new_run_tag()
    (tmp_path / "runs" / first).mkdir(parents=True)
    assert r.new_run_tag() != first


@pytest.mark.parametrize("child", [
    "import time; time.sleep(60)",
    # a tool that ignores the polite request, after its parent has already ended
    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); "
    "time.sleep(60)",
], ids=["polite", "stubborn"])
def test_timeout_stops_the_child_processes_too(child, tmp_path, monkeypatch):
    body = ("import subprocess\n"
            f"p = subprocess.Popen([sys.executable, '-c', {child!r}],\n"
            "                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)\n"
            f"pathlib.Path({str(tmp_path / 'pid')!r}).write_text(str(p.pid))\n"
            "time.sleep(60)\n")
    result = _runner(tmp_path, monkeypatch, body, timeout_s=2).run({})
    assert not result.success and "time limit" in result.log_tail
    pid = int((tmp_path / "pid").read_text())
    stat = Path(f"/proc/{pid}/stat")
    assert not stat.exists() or stat.read_text().split(")")[1].split()[0] == "Z"


def test_run_appends_history(tmp_path, monkeypatch):
    from mandalathread import history

    _runner(tmp_path, monkeypatch, CLEAN).run({"DESIGN_NAME": "x"})
    (rec,) = history.load_history(tmp_path)
    assert rec["success"] is True and rec["metrics"]["signoff_clean"] is True
    assert rec["config_hash"] is not None
