"""In-process LibreLane flow runner (backlog Arc 3 / spec §3.2).

The default execution path (:class:`mandalathread.flow.LibreLaneRunner`) shells out
to ``librelane`` as a subprocess (optionally wrapped in ``nix-shell``). That keeps
MandalaThread interpreter-agnostic but means MandalaThread's own Steps can only run in
isolation — they never join the real pipeline.

:class:`InProcessRunner` is the **opt-in** alternative: it drives the LibreLane
Classic flow *in-process* via ``librelane.flows.Flow``, with MandalaThread Steps
appended to the pipeline so their output lands in the run's typed metrics
(``RunMetrics.raw[...]``). It must run **inside the LibreLane Nix env** (the
``librelane`` package lives in that interpreter); the wiring is import-isolated so
this module imports cleanly anywhere, and the stubbed unit tests exercise it
without ``librelane`` installed.

API confirmed live against LibreLane 3.0.4 (see ``docs/librelane-api-notes.md``):

    Classic = Flow.factory.get("Classic")           # 80-step Classic pipeline
    flow = Classic(config, pdk=?, pdk_root=?, design_dir=?)
    state = flow.start(tag=?)                        # runs in-process; raises on failure
    run_dir = flow.run_dir                           # the RUN_* directory

Steps are injected by subclassing Classic with an extended ``Steps`` list (the
base ``Flow.__init__`` copies ``Steps`` per-instance, so this is safe).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from . import ingest
from .config import load_config, mutate_config
from .flow import RunResult, classify_flow_error
from .models import RunMetrics


def build_mandalathread_classic_flow(
    config: dict[str, Any],
    design_dir: Path,
    *,
    pdk_root: Optional[Path] = None,
    n_tiles: int = 1,
    enforce_tile_gate: bool = False,
    register: bool = True,
) -> Any:
    """Construct a Classic flow with MandalaThread Steps appended (the live builder).

    Imports ``librelane`` lazily — only callable inside the LibreLane Nix env.
    Returns an initialised flow object whose ``.start()`` runs the pipeline.
    """
    from librelane.flows import Flow  # noqa: PLC0415 - intentional lazy import

    from .steps import make_metric_annotation_step, make_tile_fit_gate_step

    annotation_step = make_metric_annotation_step(register=register)
    tile_gate_step = make_tile_fit_gate_step(
        n_tiles=n_tiles, enforce=enforce_tile_gate, register=register
    )

    Classic = Flow.factory.get("Classic")

    class MandalaThreadClassic(Classic):
        # Append after the stock pipeline so the Steps see final metrics (die
        # area, timing, …) in their incoming State. ``Flow.__init__`` copies
        # ``Steps`` per-instance, so mutating the class attr here is safe.
        Steps = [*Classic.Steps, annotation_step, tile_gate_step]

    kwargs: dict[str, Any] = {"design_dir": str(design_dir)}
    if pdk_root is not None:
        kwargs["pdk_root"] = str(pdk_root)
    # In ciel mode the PDK family is resolved from the `pdk` kwarg (default
    # sky130A), mirroring the subprocess path's `--pdk` handling (see flow.py).
    if config.get("PDK"):
        kwargs["pdk"] = config["PDK"]
    return MandalaThreadClassic(config, **kwargs)


# A flow builder takes (config, design_dir, **opts) and returns an object with
# ``.start(tag=...)`` and a ``.run_dir`` attribute. Injectable so the stubbed
# tests can run the runner without ``librelane``.
FlowBuilder = Callable[..., Any]


@dataclass
class InProcessRunner:
    """Runs the LibreLane Classic flow in-process with MandalaThread Steps wired in.

    Returns the same structured :class:`~mandalathread.flow.RunResult` the subprocess
    runner does, so callers (report, history, iterate) are agnostic to the path.
    """

    base_config_path: Path
    pdk_root: Optional[Path] = None
    librelane_version: Optional[str] = None
    n_tiles: int = 1
    enforce_tile_gate: bool = False
    register_steps: bool = True
    auto_report: bool = True
    auto_history: bool = True
    # Injectable for tests; defaults to the live librelane builder.
    flow_builder: Optional[FlowBuilder] = None
    extra_args: list[str] = field(default_factory=list)  # parity with LibreLaneRunner

    def __post_init__(self) -> None:
        self.base_config_path = Path(self.base_config_path).expanduser().resolve()
        if self.pdk_root:
            self.pdk_root = Path(self.pdk_root).expanduser().resolve()

    @property
    def design_dir(self) -> Path:
        return self.base_config_path.parent

    def _build_flow(self, config: dict[str, Any]) -> Any:
        builder = self.flow_builder or build_mandalathread_classic_flow
        return builder(
            config,
            self.design_dir,
            pdk_root=self.pdk_root,
            n_tiles=self.n_tiles,
            enforce_tile_gate=self.enforce_tile_gate,
            register=self.register_steps,
        )

    def run(self, config: dict[str, Any], tag: str = "tw") -> RunResult:
        """Build the flow and run it in-process, returning a RunResult."""
        flow = self._build_flow(config)
        ok = True
        log_tail = ""
        try:
            flow.start(tag=tag)
        except Exception as exc:  # noqa: BLE001 - any step/flow error aborts the run
            ok = False
            log_tail = f"{type(exc).__name__}: {exc}"

        run_dir: Optional[Path] = None
        metrics: Optional[RunMetrics] = None
        # Prefer the flow's own run_dir; fall back to scanning the design dir.
        rd = getattr(flow, "run_dir", None)
        if rd:
            run_dir = Path(rd)
        if run_dir is None or not run_dir.exists():
            try:
                run_dir = ingest.find_latest_run(self.design_dir)
            except FileNotFoundError:
                run_dir = None
        if ok and run_dir is not None:
            try:
                metrics = ingest.ingest_run(run_dir, self.librelane_version)
            except FileNotFoundError:
                pass

        report_path = self._emit_report(run_dir, metrics)
        flow_error = None if ok else classify_flow_error(run_dir, log_tail)
        self._record_history(run_dir, config, metrics, ok, flow_error, report_path)
        return RunResult(
            success=ok,
            returncode=0 if ok else 1,
            run_dir=run_dir,
            metrics=metrics,
            config_path=self.base_config_path,
            log_tail=log_tail,
            report_path=report_path,
            flow_error=flow_error,
        )

    def harden(
        self, overrides: Optional[dict[str, Any]] = None, tag: str = "tw"
    ) -> RunResult:
        """Run the full flow with ``overrides`` merged onto the base config."""
        merged = mutate_config(load_config(self.base_config_path), overrides or {})
        return self.run(merged, tag=tag)

    # The report/history helpers mirror LibreLaneRunner so both paths emit the
    # same per-run artifacts. Both are best-effort and never fail a run.
    def _emit_report(
        self, run_dir: Optional[Path], metrics: Optional[RunMetrics]
    ) -> Optional[Path]:
        if not (self.auto_report and run_dir is not None and metrics is not None):
            return None
        try:
            from . import report

            return report.write_report(
                run_dir, librelane_version=self.librelane_version, metrics=metrics
            )
        except Exception:  # noqa: BLE001 - a report is a nicety
            return None

    def _record_history(
        self, run_dir, config, metrics, success, flow_error, report_path
    ) -> None:
        if not self.auto_history:
            return
        try:
            from . import history

            history.append_run(
                self.design_dir, run_dir=run_dir, config=config, metrics=metrics,
                success=success,
                flow_error=flow_error.kind.value if flow_error else None,
                report_path=report_path,
            )
        except Exception:  # noqa: BLE001 - history is a nicety
            pass
