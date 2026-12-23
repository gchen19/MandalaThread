"""Flow wrapper (spec §3): run a LibreLane flow headlessly, return a structured
handle (run dir + ingested metrics), never a string.

Execution model. LibreLane's engines run in the LibreLane Nix environment
(Python 3.13). MandalaThread itself may run in a different interpreter, so by default
we invoke ``librelane`` as a subprocess wrapped in ``nix-shell`` from the pinned
LibreLane checkout. When MandalaThread runs *inside* that env, set ``use_nix=False``
and ``librelane`` is taken from ``PATH`` directly. (An in-process path using
``librelane.flows.Flow`` — confirmed importable in 3.0.4 — is a future option,
needed for custom Steps; see ``docs/librelane-api-notes.md``.)

Config-as-data (spec §3.3): the iterate loop never hand-edits a file. It passes an
``overrides`` dict; we merge it onto the base config and write a complete resolved
config (``config.<tag>.json``) *into the design directory* so LibreLane's
``dir::``-relative source paths still resolve.
"""

from __future__ import annotations

import datetime
import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import ingest
from .config import load_config, mutate_config, write_config
from .diagnose import Diagnosis, diagnose
from .models import RunMetrics
from .patterns import signoff_verdict

#: how much captured output a RunResult keeps, per stream
LOG_TAIL_CHARS = 4000
#: how long the tools may outlive LibreLane itself before they are killed
REST_OF_GROUP_S = 3.0


@dataclass
class RunResult:
    """Structured handle for one flow invocation."""

    success: bool
    returncode: int
    run_dir: Optional[Path] = None
    metrics: Optional[RunMetrics] = None
    config_path: Optional[Path] = None
    log_tail: str = ""
    report_path: Optional[Path] = None
    #: what went wrong; set whenever the flow reported a failure and left a run
    diagnosis: Optional[Diagnosis] = None

    def summary(self) -> dict[str, Any]:
        m = self.metrics
        return {
            "success": self.success,
            "returncode": self.returncode,
            "run_dir": str(self.run_dir) if self.run_dir else None,
            "report_path": str(self.report_path) if self.report_path else None,
            "failure": self.failure,
            "fixes": [f.to_dict() for f in self.diagnosis.fixes] if self.diagnosis else [],
            "wns_ns": m.timing.wns_ns if m else None,
            "drc": m.signoff.drc_violation_count if m else None,
            "lvs_pass": m.signoff.lvs_pass if m else None,
            "antenna": m.routing.antenna_violations if m else None,
            "instances": m.area.instance_count if m else None,
            "utilization_pct": m.area.utilization_pct if m else None,
            "signoff": signoff_verdict(m) if m else None,
        }

    @property
    def failure(self) -> Optional[str]:
        """One line on why the run failed, or None if it did not."""
        if self.success:
            return None
        if self.diagnosis is not None:
            return self.diagnosis.headline
        return "LibreLane did not start a run; see the captured output."


def finish_run(
    design_dir: Path, run_dir: Optional[Path], config: dict[str, Any], *,
    success: bool, returncode: int, log_tail: str, config_path: Path,
    librelane_version: Optional[str] = None,
    auto_report: bool = True, auto_history: bool = True,
) -> RunResult:
    """Turn a run directory into a :class:`RunResult`.

    Shared by the subprocess and the in-process runner. Metrics are read whenever
    the flow got to the end, also when a deferred check then failed it: those are
    the runs whose numbers matter most.
    """
    metrics: Optional[RunMetrics] = None
    if run_dir is not None and (run_dir / "final" / "metrics.json").exists():
        try:
            metrics = ingest.ingest_run(run_dir, librelane_version)
        except (OSError, ValueError):
            pass
    result = RunResult(
        success=success, returncode=returncode, run_dir=run_dir, metrics=metrics,
        config_path=config_path, log_tail=log_tail,
        diagnosis=diagnose(run_dir) if not success and run_dir is not None else None,
    )
    # The report card and the history are extras: they must never fail a run.
    if auto_report and metrics is not None:
        try:
            from . import report

            result.report_path = report.write_report(
                run_dir, librelane_version=librelane_version, metrics=metrics)
        except Exception:  # noqa: BLE001
            pass
    if auto_history:
        try:
            from . import history

            history.append_run(
                design_dir, run_dir=run_dir, config=config, metrics=metrics,
                success=success, flow_error=result.failure,
                report_path=result.report_path)
        except Exception:  # noqa: BLE001
            pass
    return result


@dataclass
class LibreLaneRunner:
    """Runs the LibreLane Classic flow on one design, returning a RunResult."""

    base_config_path: Path
    librelane_repo: Optional[Path] = None  # checkout root (for nix-shell)
    pdk_root: Optional[Path] = None
    use_nix: bool = True
    librelane_version: Optional[str] = None
    extra_args: list[str] = field(default_factory=list)
    auto_report: bool = True  # emit a Markdown report card per run
    auto_history: bool = True  # append a record to the design's run history (P1c)
    timeout_s: Optional[float] = None  # stop the flow (and its tools) after this long

    def __post_init__(self) -> None:
        # Resolve to absolute paths: the flow subprocess runs with cwd set to the
        # LibreLane checkout, so a relative config path would resolve there, not
        # in the design dir where we write it.
        self.base_config_path = Path(self.base_config_path).expanduser().resolve()
        if self.librelane_repo:
            self.librelane_repo = Path(self.librelane_repo).expanduser().resolve()
        if self.pdk_root:
            self.pdk_root = Path(self.pdk_root).expanduser().resolve()

    @property
    def design_dir(self) -> Path:
        return self.base_config_path.parent

    def _command(self, cfg_path: Path, pdk: Optional[str] = None,
                 run_tag: Optional[str] = None) -> list[str]:
        inner = ["librelane", str(cfg_path), *self.extra_args]
        if run_tag:
            inner += ["--run-tag", run_tag]
        if self.pdk_root:
            inner += ["--pdk-root", str(self.pdk_root)]
        # In ciel mode (LibreLane's default) the PDK *family* is resolved from the
        # `--pdk` flag, not the config's `PDK` key: ciel uses it to pick which
        # versioned PDK dir becomes PDK_ROOT, then the config's `PDK` is looked up
        # *under* that dir. They must agree, or the lookup lands in the wrong
        # family's tree ("The PDK <x> was not found"). LibreLane's `--pdk` default
        # is `sky130A`, so non-sky130 configs MUST pass `--pdk` explicitly.
        if pdk:
            inner += ["--pdk", pdk]
        if self.use_nix:
            if not self.librelane_repo:
                raise ValueError("use_nix=True requires librelane_repo")
            joined = " ".join(shlex.quote(a) for a in inner)
            return ["nix-shell", "--run", joined]
        return inner

    def new_run_tag(self) -> str:
        """A tag no earlier run has, in LibreLane's own naming style."""
        base = "RUN_" + datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        tag, n = base, 1
        while (self.design_dir / "runs" / tag).exists():
            n += 1
            tag = f"{base}_{n}"
        return tag

    def run(self, config: dict[str, Any], tag: str = "tw",
            run_tag: Optional[str] = None) -> RunResult:
        """Write a complete config and run the flow.

        The run directory is named up front, so a flow that dies before creating it
        is reported as such instead of an older run being read in its place.
        """
        cfg_path = self.design_dir / f"config.mandalathread.{tag}.json"
        write_config(config, cfg_path)
        cwd = self.librelane_repo if self.use_nix else self.design_dir
        run_tag = run_tag or self.new_run_tag()
        returncode, output = _run_captured(
            self._command(cfg_path, pdk=config.get("PDK"), run_tag=run_tag),
            cwd=str(cwd) if cwd else None, timeout_s=self.timeout_s)
        run_dir = self.design_dir / "runs" / run_tag
        return finish_run(
            self.design_dir, run_dir if run_dir.is_dir() else None, config,
            success=returncode == 0, returncode=returncode, log_tail=output,
            config_path=cfg_path, librelane_version=self.librelane_version,
            auto_report=self.auto_report, auto_history=self.auto_history)

    def harden(
        self, overrides: Optional[dict[str, Any]] = None, tag: str = "tw"
    ) -> RunResult:
        """Run the full flow with ``overrides`` merged onto the base config."""
        merged = mutate_config(load_config(self.base_config_path), overrides or {})
        return self.run(merged, tag=tag)


def _run_captured(cmd: list[str], *, cwd: Optional[str],
                  timeout_s: Optional[float]) -> tuple[int, str]:
    """Run ``cmd`` in its own process group; return (exit code, output tail).

    LibreLane starts OpenROAD, Magic and others as children, so a timeout has to stop
    the whole group, not just the parent.
    """
    proc = subprocess.Popen(
        cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", start_new_session=True)
    note = ""
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _stop_group(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired as e:  # a stray child still holds the pipes
            out, err = (x.decode(errors="replace") if isinstance(x, bytes) else x
                        for x in (e.stdout, e.stderr))
        note = f"\nStopped after the {timeout_s:g} s time limit."
    except BaseException:  # Ctrl-C: do not leave OpenROAD running
        _stop_group(proc)
        raise
    tail = (out or "")[-LOG_TAIL_CHARS:] + (err or "")[-LOG_TAIL_CHARS:] + note
    code = proc.returncode
    return (code if code != 0 or not note else 124), tail


def _stop_group(proc: subprocess.Popen) -> None:
    """Stop ``proc`` and all of its process group. Returns when none is left, or when
    even SIGKILL did not help in time."""
    for sig, wait_s in ((signal.SIGTERM, 10), (signal.SIGKILL, 10)):
        try:
            os.killpg(proc.pid, sig)
            try:
                proc.wait(timeout=wait_s)
            except subprocess.TimeoutExpired:
                continue
            # The parent is gone. What it started may need a moment more, or ignore SIGTERM.
            deadline = time.monotonic() + REST_OF_GROUP_S
            while time.monotonic() < deadline:
                os.killpg(proc.pid, 0)
                time.sleep(0.02)
        except (ProcessLookupError, PermissionError):
            return
