"""Background jobs, with a fake ``librelane`` on PATH."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fake_librelane
import pytest

from mandalathread import jobs


@pytest.fixture
def design(tmp_path, monkeypatch):
    """A design directory, with the fake librelane first on PATH."""
    fake_librelane.install(tmp_path / "bin")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("FAKE_MODE", "replay:clean")
    monkeypatch.delenv("LIBRELANE_REPO", raising=False)
    d = tmp_path / "design"
    d.mkdir()
    (d / "config.json").write_text(json.dumps({"DESIGN_NAME": "x", "CLOCK_PERIOD": 20}))
    yield d
    for j in jobs.job_ids():
        jobs.cancel(j)


def wait(job_id, until=lambda s: s["state"] != jobs.RUNNING, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        s = jobs.status(job_id)
        if until(s):
            return s
        time.sleep(0.05)
    raise AssertionError(f"timed out in {jobs.status(job_id)}")


def gone(pid: int) -> bool:
    return pid not in jobs._processes()


def test_harden_that_passes(design):
    t0 = time.monotonic()
    j = jobs.start(jobs.HARDEN, design / "config.json", overrides={"CLOCK_PERIOD": 30})
    assert time.monotonic() - t0 < 2
    s = wait(j)
    assert s["state"] == jobs.FINISHED and s["passed"] is True
    assert s["diagnosis"]["status"] == "passed"
    assert Path(s["run_dir"]).parent == design / "runs"
    used = json.loads((design / "config.mandalathread.tw.json").read_text())
    assert used["CLOCK_PERIOD"] == 30
    assert json.loads((design / "config.json").read_text())["CLOCK_PERIOD"] == 20


def test_harden_that_fails_brings_its_diagnosis(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "replay:setup_deferred")
    s = wait(jobs.start(jobs.HARDEN, design / "config.json"))
    assert s["state"] == jobs.FINISHED and s["passed"] is False
    assert "setup" in s["diagnosis"]["headline"] and s["diagnosis"]["fixes"]


def test_librelane_that_never_starts_a_run(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "norun")
    s = wait(jobs.start(jobs.HARDEN, design / "config.json"))
    assert s["passed"] is False and "diagnosis" not in s
    assert "attribute 'librelane' missing" in s["log_tail"]


def test_iterate_reports_its_steps_and_keeps_the_log(design):
    s = wait(jobs.start(jobs.ITERATE, design / "config.json", budget=2))
    assert s["passed"] and s["iterate"]["converged"] and s["runs_started"] == 1
    assert (design / ".mandalathread" / "decisions.jsonl").exists()


def in_second_step(s):
    return s.get("step", "").startswith("02-")


def test_progress_and_cancel_stop_every_process_of_the_job(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "slow")
    bystander = subprocess.Popen(["sleep", "300"])
    try:
        j = jobs.start(jobs.HARDEN, design / "config.json")
        s = wait(j, in_second_step)
        assert s["state"] == jobs.RUNNING and s["steps_finished"] == 1
        run = Path(s["run_dir"])
        wait(j, lambda _: (run / "child.pid").exists()
             and (run / "child.pid").read_text().isdigit())
        child = int((run / "child.pid").read_text())  # in a session of its own
        worker = json.loads((jobs._job_dir(j) / "process.json").read_text())["pid"]
        assert not gone(child)
        s = jobs.cancel(j)
        assert s["state"] == jobs.CANCELLED
        assert gone(child) and gone(worker) and bystander.poll() is None
        assert jobs.cancel(j)["state"] == jobs.CANCELLED  # a second time is harmless
    finally:
        bystander.kill()
        bystander.wait()


def test_one_job_per_design(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "slow")
    j = jobs.start(jobs.HARDEN, design / "config.json")
    with pytest.raises(jobs.JobError, match=f"{j} is already running"):
        jobs.start(jobs.ITERATE, design / "config.json")
    jobs.cancel(j)
    jobs.cancel(jobs.start(jobs.HARDEN, design / "config.json"))


def test_jobs_started_at_the_same_time_do_not_share_a_design(design, monkeypatch):
    """An agent may send several calls at once."""
    monkeypatch.setenv("FAKE_MODE", "slow")

    def go(_):
        try:
            return jobs.start(jobs.HARDEN, design / "config.json")
        except jobs.JobError as e:
            return str(e)

    with ThreadPoolExecutor(6) as pool:
        out = list(pool.map(go, range(6)))
    assert sum("already running" in x for x in out) == 5, out
    assert len(jobs.job_ids()) == 1


def test_librelane_does_not_inherit_our_python_path(design, monkeypatch):
    """For an installed package it would be a site-packages directory of another Python,
    and LibreLane would not start."""
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.setenv("FAKE_MODE", "norun")
    s = wait(jobs.start(jobs.HARDEN, design / "config.json"))
    assert "PYTHONPATH: None" in s["log_tail"]


def test_a_time_limit_is_named_as_the_reason(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    s = wait(jobs.start(jobs.HARDEN, design / "config.json", timeout_s=1.5))
    assert s["passed"] is False and s["diagnosis"]["status"] == "aborted"
    assert s["note"] == "The time limit of 0.025 minutes stopped LibreLane."


def test_a_bad_exit_status_of_a_clean_run_is_explained(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "lies")
    s = wait(jobs.start(jobs.HARDEN, design / "config.json"))
    assert s["passed"] is False and "exit status 3" in s["note"] and s["log_tail"]


def test_a_job_without_a_recorded_process_can_be_cancelled(design):
    """The server died between starting the worker and writing down its PID."""
    j = jobs.start(jobs.HARDEN, design / "config.json")
    wait(j)
    d = jobs._job_dir(j)
    (d / "result.json").unlink()
    (d / "process.json").unlink()
    (d / "worker.log").write_text("Traceback: no module named x")
    left = subprocess.Popen(["sleep", "300"], env={**os.environ, jobs.JOB_VARIABLE: j})
    try:
        assert "no module" in jobs.status(j)["log_tail"]
        if not Path("/proc/self/environ").exists():
            pytest.skip("finding what is left needs /proc")
        assert jobs.cancel(j)["state"] == jobs.CANCELLED
        assert left.wait(5) == -signal.SIGKILL
    finally:
        left.kill()
        left.wait()


def test_a_reused_pid_is_not_ours(design, monkeypatch):
    """The recorded PID now belongs to someone else: do not signal it."""
    j = jobs.start(jobs.HARDEN, design / "config.json")
    wait(j)
    d = jobs._job_dir(j)
    # The worker writes its result just before it exits, and until then it is ours to cancel.
    deadline = time.monotonic() + 10
    while jobs._marked(j) and time.monotonic() < deadline:
        time.sleep(0.02)
    (d / "result.json").unlink()
    other = subprocess.Popen(["sleep", "300"])
    try:
        (d / "process.json").write_text(json.dumps({"pid": other.pid, "start": "boot:1"}))
        assert jobs.status(j)["state"] == jobs.LOST
        assert jobs.cancel(j)["state"] == jobs.LOST
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


def test_a_killed_worker_is_lost_and_not_passed(design, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "slow")
    j = jobs.start(jobs.HARDEN, design / "config.json")
    wait(j, in_second_step)
    pid = json.loads((jobs._job_dir(j) / "process.json").read_text())["pid"]
    os.kill(pid, signal.SIGKILL)
    s = wait(j)
    assert s["state"] == jobs.LOST and "passed" not in s
    if not Path("/proc/self/environ").exists():
        pytest.skip("finding what is left needs /proc")
    assert jobs._marked(j)  # LibreLane is still there
    jobs.cancel(j)
    assert not jobs._marked(j)


def test_another_process_sees_the_job(design):
    """Status is in files, so it survives a restart of the server."""
    j = jobs.start(jobs.HARDEN, design / "config.json")
    code = f"from mandalathread import jobs; print(jobs.status({j!r})['kind'])"
    env = dict(os.environ, PYTHONPATH=str(Path(jobs.__file__).parents[1]))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "harden", out.stderr
    assert j in jobs.job_ids()
    wait(j)


def test_requests_that_cannot_work(design, tmp_path, monkeypatch):
    with pytest.raises(jobs.JobError, match="no config file"):
        jobs.start(jobs.HARDEN, design / "nope.json")
    (design / "bad.json").write_text("{")
    with pytest.raises(jobs.JobError, match="cannot be read"):
        jobs.start(jobs.HARDEN, design / "bad.json")
    for bad in ("../../etc", "", "harden-1"):
        with pytest.raises(jobs.JobError, match="no job"):
            jobs.status(bad)
    with pytest.raises(jobs.JobError, match="no shell.nix"):
        jobs.find_librelane(str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(jobs.JobError, match="LibreLane was not found"):
        jobs.start(jobs.HARDEN, design / "config.json")
    assert jobs.job_ids() == []


def test_ps_fallback_agrees_with_proc(monkeypatch):
    """macOS has no /proc."""
    child = subprocess.Popen(["sleep", "300"])
    real = Path.exists
    try:
        monkeypatch.setattr(Path, "exists",
                            lambda p: False if str(p).startswith("/proc") else real(p))
        try:
            procs = jobs._processes()
        except FileNotFoundError:
            pytest.skip("no ps")
        assert procs[child.pid][0] == os.getpid()
        assert jobs._alive({child.pid: procs[child.pid][1]}) == [child.pid]
        assert jobs._alive({child.pid: "another time"}) == []
    finally:
        child.kill()
        child.wait()
