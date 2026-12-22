"""Hardening as background jobs.

A harden takes minutes to hours, longer than an MCP call may block. ``start`` returns
at once; the work runs in a detached worker process that outlives the server, and
everything about it is in files:

    <cache>/mandalathread/jobs/<job id>/
        job.json       what was asked for
        process.json   the worker's PID and start time
        runs.json      the run directories, one per LibreLane start
        cancel         exists once somebody asked to cancel
        result.json    written last; without it the job is running or was lost
        worker.log     the worker's own output

A PID alone does not identify a process, since the system hands it out again. Nothing
here signals a process whose start time does not match the recorded one.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Iterator, Optional

from . import runstate as rs

HARDEN, ITERATE = "harden", "iterate"

RUNNING = "running"
FINISHED = "finished"  # LibreLane ran; `passed` and `diagnosis` say how it went
CANCELLED = "cancelled"
ERROR = "error"  # the job itself broke; LibreLane may not have started
LOST = "lost"  # the worker is gone and left no result (killed, or a reboot)

#: flow.py gives LibreLane 10 s to stop, then kills it; allow for that and a margin
CANCEL_WAIT_S = 25.0

#: set in the environment of the worker, and so of all it starts
JOB_VARIABLE = "MANDALATHREAD_JOB"

#: what the worker process runs. The package path comes as an argument and not in
#: PYTHONPATH: LibreLane would inherit that, and for an installed package it is a
#: site-packages directory whose modules belong to another Python.
_WORKER = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
           "from mandalathread.jobs import _worker; sys.exit(_worker(Path(sys.argv[2])))")

_JOB_ID = re.compile(r"^(harden|iterate)-\d{8}-\d{6}-[0-9a-f]{4}$")


class JobError(ValueError):
    """A request that cannot be done, with a message for the person who made it."""


def _cache_path(name: str) -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or "~/.cache"
    return Path(base).expanduser().absolute() / "mandalathread" / name


def cache_dir(name: str) -> Path:
    """A private directory below the user's cache directory, created on demand."""
    path = _cache_path(name)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


# ------------------------------------------------------------------ processes

def _processes() -> dict[int, tuple[int, str]]:
    """Every live process: PID -> (parent PID, start time). Zombies are not alive."""
    procs: dict[int, tuple[int, str]] = {}
    if Path("/proc/self/stat").exists():
        try:
            boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            boot = ""
        for p in Path("/proc").iterdir():
            if not p.name.isdigit():
                continue
            try:
                stat = (p / "stat").read_text(errors="replace")
            except OSError:
                continue  # it ended while we looked
            # The name in parentheses may itself hold spaces and parentheses.
            fields = stat.rpartition(")")[2].split()
            if fields[0] not in ("Z", "X"):
                procs[int(p.name)] = (int(fields[1]), f"{boot}:{fields[19]}")
        return procs
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,stat=,lstart="], text=True,
                         capture_output=True, check=False).stdout
    for line in out.splitlines():
        pid, ppid, stat, start = line.split(None, 3)
        if not stat.startswith("Z"):
            procs[int(pid)] = (int(ppid), start.strip())
    return procs


def _tree(pid: int, procs: dict[int, tuple[int, str]]) -> dict[int, str]:
    """``pid`` and its descendants, each with its start time."""
    found, queue = {}, [pid]
    while queue:
        p = queue.pop()
        if p in procs and p not in found:
            found[p] = procs[p][1]
            queue += [c for c, (parent, _) in procs.items() if parent == p]
    return found


def _alive(tree: dict[int, str]) -> list[int]:
    procs = _processes()
    return [p for p, start in tree.items() if p in procs and procs[p][1] == start]


def _marked(job_id: str) -> list[int]:
    """Processes that carry the job's id in their environment, which every child
    inherits. Finds one that was started too late to be in a ``_tree``. Linux only."""
    mark = f"{JOB_VARIABLE}={job_id}".encode()
    found = []
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if mark in (p / "environ").read_bytes().split(b"\0"):
                found.append(int(p.name))
        except OSError:
            continue  # ended, or somebody else's
    return found


# ---------------------------------------------------------------------- files

def _write(path: Path, data: Any) -> None:
    """Replace ``path`` in one step, so a reader never sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _job_dir(job_id: str) -> Path:
    path = _cache_path("jobs") / job_id
    if not _JOB_ID.match(job_id or "") or not (path / "job.json").is_file():
        raise JobError(f"There is no job {job_id!r}. job_status without an id lists the "
                       "jobs there are.")
    return path


def spec(job_id: str) -> dict[str, Any]:
    """What the job was asked to do."""
    return rs.load_json(_job_dir(job_id) / "job.json")


def job_ids() -> list[str]:
    """All known jobs, newest first."""
    found = [p.name for p in _cache_path("jobs").glob("*-*")
             if _JOB_ID.match(p.name) and (p / "process.json").is_file()]
    return sorted(found, key=lambda j: j.split("-", 1)[1], reverse=True)


def _running(job: Path) -> bool:
    p = rs.load_json(job / "process.json")
    return bool(p) and bool(_alive({p["pid"]: p["start"]}))


def running_in(run: Path) -> Optional[str]:
    """The job that is working on this run directory right now, if any."""
    for job_id in job_ids():
        job = _job_dir(job_id)
        if (job / "result.json").exists():
            continue
        runs = rs.load_json(job / "runs.json").get("runs") or []
        if any(Path(r).resolve() == run for r in runs[-1:]) and _running(job):
            return job_id
    return None


# --------------------------------------------------------------------- start

def find_librelane(librelane_repo: Optional[str]) -> Optional[str]:
    """The checkout to run in through nix-shell, or None to use ``librelane`` on PATH."""
    if not librelane_repo and shutil.which("librelane"):
        return None
    repo = librelane_repo or os.environ.get("LIBRELANE_REPO")
    if not repo:
        raise JobError("LibreLane was not found. Set LIBRELANE_REPO to a LibreLane checkout "
                       "in this server's environment, or start the server where "
                       "`librelane` is on PATH.")
    path = Path(repo).expanduser().absolute()
    if not (path / "shell.nix").is_file():
        raise JobError(f"{path} is not a LibreLane checkout: it has no shell.nix.")
    if not shutil.which("nix-shell"):
        raise JobError("nix-shell is not on PATH, and it is needed to run LibreLane from "
                       "a checkout.")
    return str(path)


@contextlib.contextmanager
def _start_lock() -> Iterator[None]:
    """Held while a job starts. Without it, calls made in parallel would all find the
    design free, and share one run directory."""
    import fcntl  # not on Windows, where the rest of the package can still be imported

    with (cache_dir("jobs") / "lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def start(kind: str, config: str | Path, *, librelane_repo: Optional[str] = None,
          pdk_root: Optional[str] = None, overrides: Optional[dict[str, Any]] = None,
          budget: int = 5, timeout_s: Optional[float] = None) -> str:
    """Start a job and return its id. ``budget`` is for ``iterate`` only."""
    from .config import load_config

    config = Path(config).expanduser().resolve()
    if not config.is_file():
        raise JobError(f"There is no config file {config}.")
    try:
        if not isinstance(load_config(config), dict):
            raise ValueError("it is not a set of settings")
    except Exception as e:  # noqa: BLE001 - YAML, JSON and suffix errors alike
        raise JobError(f"{config} cannot be read as a LibreLane config: {e}") from None
    repo = find_librelane(librelane_repo)
    with _start_lock():
        return _start({
            "kind": kind, "config": str(config), "librelane_repo": repo,
            "pdk_root": pdk_root, "overrides": overrides or {}, "budget": budget,
            "timeout_s": timeout_s, "started_at": time.time()})


def _start(request: dict[str, Any]) -> str:
    folder = Path(request["config"]).parent
    for other in job_ids():
        d = _job_dir(other)
        if not (d / "result.json").exists() and _running(d) \
                and Path(spec(other)["config"]).parent == folder:
            raise JobError(f"Job {other} is already running in {folder}. Wait for it or "
                           "cancel it first.")

    now = datetime.datetime.now()
    job_id = f"{request['kind']}-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    job = cache_dir("jobs") / job_id
    job.mkdir(mode=0o700)
    _write(job / "job.json", request)
    # The worker must load this very package, and nothing from the design directory:
    # hence its working directory is the job's own.
    package = str(Path(__file__).resolve().parents[1])
    with (job / "worker.log").open("wb") as log:
        proc = subprocess.Popen(
            [sys.executable, "-c", _WORKER, package, str(job)], cwd=job,
            env={**os.environ, JOB_VARIABLE: job_id}, stdin=subprocess.DEVNULL, stdout=log,
            stderr=log, start_new_session=True)
    # A worker that is already gone has written its result, or never will.
    start_time = _processes().get(proc.pid, (0, "gone"))[1]
    _write(job / "process.json", {"pid": proc.pid, "start": start_time})
    return job_id


# -------------------------------------------------------------------- status

def _step(run: Path) -> dict[str, Any]:
    """The step LibreLane is in, looking inside composite steps too."""
    steps = [s for s in rs.step_dirs(run) if s.started]
    if not steps:
        return {}
    last = steps[-1]
    name = last.name
    inner = [s for s in rs.step_dirs(last.path) if s.started]
    if inner and not last.finished:
        name += "/" + inner[-1].name
    return {"step": name, "step_id": last.step_id,
            "steps_finished": sum(s.finished for s in steps)}


def _diagnosis(run: Path) -> dict[str, Any]:
    from .diagnose import diagnose

    d = diagnose(run)
    return {"headline": d.headline, "status": d.status, "verdict": d.verdict,
            "fixes": [{"title": f.title, "why": f.why, "changes": f.changes}
                      for f in d.fixes[:3]]}


def status(job_id: str) -> dict[str, Any]:
    """Where a job is. Works for jobs that an earlier server started."""
    job = _job_dir(job_id)
    s = spec(job_id)
    # Look at the process first: a result that appears in between is then not missed.
    running = _running(job)
    result = rs.load_json(job / "result.json")
    state = (result.get("state") if result
             else RUNNING if running
             else CANCELLED if (job / "cancel").exists() else LOST)
    runs = rs.load_json(job / "runs.json").get("runs") or []
    began = s.get("started_at") or 0
    ended = result.get("finished_at") or (time.time() if state == RUNNING else None)
    out: dict[str, Any] = {
        "job_id": job_id, "kind": s.get("kind"), "config": s.get("config"), "state": state,
        "elapsed_s": round(ended - began) if ended else None,
        "run_dir": runs[-1] if runs else None}
    if s.get("kind") == ITERATE:
        out["runs_started"] = len(runs)
    run = Path(runs[-1]) if runs else None
    has_run = run is not None and rs.looks_like_run(run)
    if state == RUNNING:
        if (job / "cancel").exists():
            out["note"] = "Cancelling."
        elif has_run:
            out |= _step(run)
        else:
            out["note"] = "LibreLane has not started its first step yet."
    elif state == FINISHED:
        out["passed"] = False
        if has_run:
            out["diagnosis"] = _diagnosis(run)
            out["passed"] = bool(result.get("exit_ok")) \
                and out["diagnosis"]["status"] == rs.PASSED \
                and out["diagnosis"]["verdict"] == "clean"
        else:
            out["note"] = "LibreLane ended without starting a run. Its output:"
        if result.get("timed_out"):
            out["note"] = (f"The time limit of {s['timeout_s'] / 60:g} minutes stopped "
                           "LibreLane.")
        elif has_run and not result.get("exit_ok") \
                and out["diagnosis"]["status"] == rs.PASSED:
            out["note"] = ("The run directory shows no failure, but LibreLane reported one "
                           f"(exit status {result.get('returncode')}). Its output:")
        if "note" in out:
            out["log_tail"] = str(result.get("log_tail") or "")[-3000:]
    elif state == ERROR:
        out["note"] = str(result.get("error") or "The job failed.")
        out["log_tail"] = str(result.get("log_tail") or "")[-3000:]
    elif state == LOST:
        out["note"] = ("The job ended without a result. Most likely it was killed or the "
                       "machine restarted. If there is a run_dir, diagnose_run shows how "
                       "far it got. cancel_job stops what may be left of it.")
        with contextlib.suppress(OSError):
            text = (job / "worker.log").read_text(encoding="utf-8", errors="replace")
            out["log_tail"] = text[-3000:] or None
    if result.get("iterate"):
        out["iterate"] = result["iterate"]
    return {k: v for k, v in out.items() if v is not None}


# -------------------------------------------------------------------- cancel

def cancel(job_id: str, wait_s: float = CANCEL_WAIT_S) -> dict[str, Any]:
    """Stop a job and every process it started, and nothing else.

    LibreLane runs in a process group of its own. The worker stops that group when it
    gets SIGTERM (see ``flow._run_captured``). What the job left behind after that, in
    any group, is killed.
    """
    job = _job_dir(job_id)
    if (job / "result.json").exists() or not (_running(job) or _marked(job_id)):
        return status(job_id)
    (job / "cancel").touch()
    p = rs.load_json(job / "process.json")
    tree: dict[int, str] = {}
    if _running(job):  # checked again, right before the signal
        tree = _tree(p["pid"], _processes())
        try:
            os.kill(p["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + wait_s
    while _running(job) and time.monotonic() < deadline:
        tree |= _tree(p["pid"], _processes())  # it may have started more meanwhile
        time.sleep(0.1)
    for _ in range(50):
        rest = {*_alive(tree), *_marked(job_id)}
        if not rest:
            break
        for pid in rest:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.05)
    return status(job_id)


# -------------------------------------------------------------------- worker

class _Cancelled(BaseException):
    """Raised by SIGTERM. Not an Exception, so that no handler on the way swallows it."""


def _on_sigterm(signum: int, frame: Any) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # once is enough; now clean up
    raise _Cancelled


def _run_job(job: Path) -> dict[str, Any]:
    from . import history, report
    from .config import load_config, mutate_config
    from .flow import LibreLaneRunner, RunResult
    from .iterate import iterate

    # Not before the imports: Python can swallow what a handler raises during one.
    # Until here SIGTERM simply ends the process, and there is nothing to clean up.
    signal.signal(signal.SIGTERM, _on_sigterm)
    s = rs.load_json(job / "job.json")
    runner = LibreLaneRunner(
        base_config_path=Path(s["config"]), librelane_repo=s["librelane_repo"],
        pdk_root=s["pdk_root"], use_nix=s["librelane_repo"] is not None,
        timeout_s=s["timeout_s"])
    runs: list[str] = []
    end: dict[str, Any] = {}  # how the latest run ended

    def run(config: dict[str, Any]) -> RunResult:
        tag = runner.new_run_tag()
        runs.append(str(runner.design_dir / "runs" / tag))
        _write(job / "runs.json", {"runs": runs})
        began = time.monotonic()
        r = runner.run(config, run_tag=tag)
        end.update(exit_ok=r.success, returncode=r.returncode, log_tail=r.log_tail[-3000:],
                   timed_out=not r.success and s["timeout_s"] is not None
                   and time.monotonic() - began >= s["timeout_s"])
        return r

    config = mutate_config(load_config(runner.base_config_path), s["overrides"])
    if s["kind"] == HARDEN:
        run(config)
        return end

    result = iterate(run, config, budget=s["budget"])
    history.append_decisions(runner.design_dir, result,
                             run_id=Path(runs[-1]).name if runs else None)
    report.write_trajectory(result, runner.design_dir / "trajectory.md",
                            title=runner.design_dir.name)
    return {**end, "iterate": {
        "converged": result.converged,
        "steps": [{"decision": it.decision, "changes": it.config_changes,
                   "why": it.rationale[:600],
                   "run": Path(it.run_dir).name if it.run_dir else None}
                  for it in result.iterations]}}


def _worker(job: Path) -> int:
    result: dict[str, Any]
    try:
        result = {"state": FINISHED, **_run_job(job)}
    except _Cancelled:
        result = {"state": CANCELLED}
    except Exception as e:  # noqa: BLE001 - the reader of result.json needs to know
        traceback.print_exc()
        result = {"state": ERROR, "error": f"{type(e).__name__}: {e}"}
    result["finished_at"] = time.time()
    _write(job / "result.json", result)
    return 0
