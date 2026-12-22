"""Stubbed unit tests for the in-process LibreLane Step path (backlog Arc 3).

These run *without* ``librelane`` installed: we inject a minimal fake ``librelane``
package into ``sys.modules`` so the lazy ``from librelane… import`` lines in the
Step factories and the flow builder resolve to stubs. This mirrors the lazy-import
discipline in ``steps/annotate.py`` — the live half (a real Classic run inside the
Nix env) is exercised separately.
"""

from __future__ import annotations

import importlib
import shutil
import sys
import types
from pathlib import Path

import pytest

from mandalathread import inprocess
from mandalathread.inprocess import InProcessRunner, build_mandalathread_classic_flow
from mandalathread.steps.annotate import ANNOTATION_METRIC, make_metric_annotation_step
from mandalathread.steps.tilegate import (
    DIE_AREA_METRIC,
    TILE_FITS_METRIC,
    TILE_UTIL_METRIC,
    TILES_NEEDED_METRIC,
    make_tile_fit_gate_step,
)

FIXTURES = Path(__file__).parent / "fixtures" / "report"


class _StubStepError(RuntimeError):
    """Stand-in for ``librelane.steps.StepError``."""


class _StubStepFactory:
    def register(self):
        def _decorator(cls):
            return cls

        return _decorator


class _StubStep:
    """Minimal base mirroring ``librelane.steps.Step`` construction surface."""

    factory = _StubStepFactory()

    @classmethod
    def assert_concrete(cls, action: str = "initialized") -> None:  # pragma: no cover
        return None


class _StubState:
    def __init__(self, metrics):
        self.metrics = dict(metrics)


@pytest.fixture
def stub_librelane(monkeypatch):
    """Install a fake ``librelane`` (steps + flows) for the duration of a test."""
    librelane = types.ModuleType("librelane")
    steps_mod = types.ModuleType("librelane.steps")
    steps_mod.Step = _StubStep
    steps_mod.StepError = _StubStepError
    flows_mod = types.ModuleType("librelane.flows")

    # A fake Classic flow whose Steps list we can inspect after wiring.
    class _StubClassic:
        Steps = [types.SimpleNamespace(id="Yosys.Synthesis")]

        def __init__(self, config, **kwargs):
            self.config = config
            self.kwargs = kwargs

    class _StubFlowFactory:
        def get(self, name):
            assert name == "Classic"
            return _StubClassic

    flow_cls = types.SimpleNamespace(factory=_StubFlowFactory())
    flows_mod.Flow = flow_cls

    monkeypatch.setitem(sys.modules, "librelane", librelane)
    monkeypatch.setitem(sys.modules, "librelane.steps", steps_mod)
    monkeypatch.setitem(sys.modules, "librelane.flows", flows_mod)
    return types.SimpleNamespace(StubClassic=_StubClassic, StepError=_StubStepError)


# --- Step-logic tests (the output that must reach the typed metrics) ----------


def test_annotation_step_emits_metric(stub_librelane):
    step_cls = make_metric_annotation_step(register=False)
    step = step_cls.__new__(step_cls)  # skip Step.__init__ (needs a real config)
    views, metrics = step.run(_StubState({"design__instance__count": 10}))
    assert views == {}
    assert metrics[ANNOTATION_METRIC] == 1
    assert metrics["mandalathread__prior_metric_count"] == 1


def test_tile_gate_annotates_fit(stub_librelane):
    step_cls = make_tile_fit_gate_step(n_tiles=1, enforce=False, register=False)
    step = step_cls.__new__(step_cls)
    # 16000 µm² == exactly one 1x1 tile -> fits, util 1.0, 1 tile needed.
    _, metrics = step.run(_StubState({DIE_AREA_METRIC: 16000.0}))
    assert metrics[TILE_FITS_METRIC] == 1
    assert metrics[TILE_UTIL_METRIC] == pytest.approx(1.0)
    assert metrics[TILES_NEEDED_METRIC] == 1


def test_tile_gate_unknown_die_area_leaves_flag_unset(stub_librelane):
    step_cls = make_tile_fit_gate_step(register=False)
    step = step_cls.__new__(step_cls)
    _, metrics = step.run(_StubState({}))  # no die-area metric
    assert metrics[TILE_FITS_METRIC] is None
    assert metrics[TILES_NEEDED_METRIC] is None


def test_tile_gate_enforce_raises_on_overrun(stub_librelane):
    step_cls = make_tile_fit_gate_step(n_tiles=1, enforce=True, register=False)
    step = step_cls.__new__(step_cls)
    with pytest.raises(stub_librelane.StepError):
        step.run(_StubState({DIE_AREA_METRIC: 50000.0}))  # > 16000 budget


def test_tile_gate_enforce_passes_when_fits(stub_librelane):
    step_cls = make_tile_fit_gate_step(n_tiles=1, enforce=True, register=False)
    step = step_cls.__new__(step_cls)
    _, metrics = step.run(_StubState({DIE_AREA_METRIC: 8000.0}))  # under budget
    assert metrics[TILE_FITS_METRIC] == 1


# --- Flow-builder wiring (MandalaThread Steps appended to the Classic pipeline) ---


def test_builder_appends_mandalathread_steps(stub_librelane):
    flow = build_mandalathread_classic_flow(
        {"PDK": "sky130A"}, Path("/tmp/design"), pdk_root=Path("/tmp/pdk")
    )
    step_ids = [getattr(s, "id", None) for s in flow.Steps]
    # Stock step preserved, both MandalaThread steps appended after it.
    assert step_ids[0] == "Yosys.Synthesis"
    assert "MandalaThread.MetricAnnotation" in step_ids
    assert "MandalaThread.TileFitGate" in step_ids
    assert step_ids[-2:] == ["MandalaThread.MetricAnnotation", "MandalaThread.TileFitGate"]
    # PDK + roots threaded into the flow constructor.
    assert flow.kwargs["pdk"] == "sky130A"
    assert flow.kwargs["design_dir"] == "/tmp/design"
    assert flow.kwargs["pdk_root"] == "/tmp/pdk"


# --- Runner plumbing (the Step output ends up in the typed RunResult.metrics) --


def _seed_run_dir(design_dir: Path, extra_metrics: dict) -> Path:
    """Copy the clean-run fixture under the design and inject extra metrics."""
    import json

    run_dir = design_dir / "runs" / "RUN_2026-01-01_00-00-00"
    shutil.copytree(FIXTURES / "clean_run", run_dir)
    mpath = run_dir / "final" / "metrics.json"
    data = json.loads(mpath.read_text())
    data.update(extra_metrics)
    mpath.write_text(json.dumps(data))
    return run_dir


def test_runner_ingests_step_output_into_typed_metrics(tmp_path):
    design_dir = tmp_path / "design"
    design_dir.mkdir()
    (design_dir / "config.yaml").write_text("DESIGN_NAME: stub\n")

    # Stub flow: start() simulates a completed run whose final metrics carry the
    # MandalaThread Step annotations (what the real Steps would have written).
    annotation = {ANNOTATION_METRIC: 1, TILE_FITS_METRIC: 1, TILES_NEEDED_METRIC: 1}

    def fake_builder(config, design_dir_arg, **opts):
        run_dir = _seed_run_dir(Path(design_dir_arg), annotation)

        class _Flow:
            def __init__(self):
                self.run_dir = str(run_dir)

            def start(self, tag=None):
                return None

        return _Flow()

    runner = InProcessRunner(
        base_config_path=design_dir / "config.yaml",
        flow_builder=fake_builder,
        auto_report=False,
        auto_history=False,
    )
    result = runner.run({"PDK": "sky130A"})
    assert result.success is True
    assert result.metrics is not None
    # The Step's output is visible in the typed metrics (kept verbatim in .raw).
    assert result.metrics.raw[ANNOTATION_METRIC] == 1
    assert result.metrics.raw[TILE_FITS_METRIC] == 1


def test_runner_reports_failure_when_flow_raises(tmp_path):
    design_dir = tmp_path / "design"
    design_dir.mkdir()
    (design_dir / "config.yaml").write_text("DESIGN_NAME: stub\n")

    def fake_builder(config, design_dir_arg, **opts):
        class _Flow:
            run_dir = None

            def start(self, tag=None):
                raise RuntimeError("Tile-fit gate: die area exceeds budget")

        return _Flow()

    runner = InProcessRunner(
        base_config_path=design_dir / "config.yaml",
        flow_builder=fake_builder,
        auto_report=False,
        auto_history=False,
    )
    result = runner.run({})
    assert result.success is False
    assert result.returncode == 1
    assert "Tile-fit gate" in result.log_tail
    assert result.diagnosis is None and "did not start" in result.failure


def test_inprocess_imports_without_librelane(monkeypatch):
    # The module imports cleanly outside the Nix env: the librelane import is
    # deferred into the builder, so it only fails when the builder is *called*.
    monkeypatch.delitem(sys.modules, "librelane", raising=False)
    monkeypatch.delitem(sys.modules, "librelane.flows", raising=False)
    importlib.reload(inprocess)
    assert hasattr(inprocess, "InProcessRunner")
    with pytest.raises(ModuleNotFoundError):
        inprocess.build_mandalathread_classic_flow({}, Path("/tmp/d"))
