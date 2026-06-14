"""Flow wrapper (spec §3): run a LibreLane flow headlessly, return a structured
handle (run dir + ingested metrics), never a string.

Execution model. LibreLane's engines run in the LibreLane Nix environment
(Python 3.13). TapeWright itself may run in a different interpreter, so by default
we invoke ``librelane`` as a subprocess wrapped in ``nix-shell`` from the pinned
LibreLane checkout. When TapeWright runs *inside* that env, set ``use_nix=False``
and ``librelane`` is taken from ``PATH`` directly. (An in-process path using
``librelane.flows.Flow`` — confirmed importable in 3.0.4 — is a future option,
needed for custom Steps; see ``docs/librelane-api-notes.md``.)

Config-as-data (spec §3.3): the iterate loop never hand-edits a file. It passes an
``overrides`` dict; we merge it onto the base config and write a complete resolved
config (``config.<tag>.json``) *into the design directory* so LibreLane's
``dir::``-relative source paths still resolve.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import ingest
from .config import load_config, mutate_config, write_config
from .models import RunMetrics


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

    def summary(self) -> dict[str, Any]:
        m = self.metrics
        return {
            "success": self.success,
            "returncode": self.returncode,
            "run_dir": str(self.run_dir) if self.run_dir else None,
            "report_path": str(self.report_path) if self.report_path else None,
            "wns_ns": m.timing.wns_ns if m else None,
            "drc": m.signoff.drc_violation_count if m else None,
            "lvs_pass": m.signoff.lvs_pass if m else None,
            "antenna": m.routing.antenna_violations if m else None,
            "instances": m.area.instance_count if m else None,
            "utilization_pct": m.area.utilization_pct if m else None,
            "signoff_clean": m.signoff.clean if m else None,
        }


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

    def _command(self, cfg_path: Path) -> list[str]:
        inner = ["librelane", str(cfg_path), *self.extra_args]
        if self.pdk_root:
            inner += ["--pdk-root", str(self.pdk_root)]
        if self.use_nix:
            if not self.librelane_repo:
                raise ValueError("use_nix=True requires librelane_repo")
            joined = " ".join(shlex.quote(a) for a in inner)
            return ["nix-shell", "--run", joined]
        return inner

    def run(self, config: dict[str, Any], tag: str = "tw") -> RunResult:
        """Write a complete config and run the flow."""
        cfg_path = self.design_dir / f"config.tapewright.{tag}.json"
        write_config(config, cfg_path)
        cwd = self.librelane_repo if self.use_nix else self.design_dir
        proc = subprocess.run(
            self._command(cfg_path),
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
        )
        ok = proc.returncode == 0
        run_dir: Optional[Path] = None
        metrics: Optional[RunMetrics] = None
        try:
            run_dir = ingest.find_latest_run(self.design_dir)
            if ok:
                metrics = ingest.ingest_run(run_dir, self.librelane_version)
        except FileNotFoundError:
            pass
        report_path = self._emit_report(run_dir, metrics)
        tail = (proc.stdout or "")[-2000:] + (proc.stderr or "")[-2000:]
        return RunResult(
            success=ok,
            returncode=proc.returncode,
            run_dir=run_dir,
            metrics=metrics,
            config_path=cfg_path,
            log_tail=tail,
            report_path=report_path,
        )

    def _emit_report(
        self, run_dir: Optional[Path], metrics: Optional[RunMetrics]
    ) -> Optional[Path]:
        """Best-effort: write a report card into the run dir. Never fails a run."""
        if not (self.auto_report and run_dir is not None and metrics is not None):
            return None
        try:
            from . import report

            return report.write_report(
                run_dir, librelane_version=self.librelane_version, metrics=metrics
            )
        except Exception:  # a report is a nicety; do not let it break the flow
            return None

    def harden(
        self, overrides: Optional[dict[str, Any]] = None, tag: str = "tw"
    ) -> RunResult:
        """Run the full flow with ``overrides`` merged onto the base config."""
        merged = mutate_config(load_config(self.base_config_path), overrides or {})
        return self.run(merged, tag=tag)
