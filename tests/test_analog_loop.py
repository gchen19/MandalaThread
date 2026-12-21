"""Tests for the analog sizing loop (A-track A1) — deterministic, no ngspice.

Mirrors how `test_iterate` drives the digital loop with a stub `run_fn`: here the stub
models a toy OTA whose DC gain and power rise with the input-pair width `w_input`, so the
`boost_input_pair_gain` recipe (×1.5 on `w_input`) actually moves the design toward spec.
"""

from mandalathread.analog.loop import size_analog, spec_regressions
from mandalathread.analog.models import (
    AnalogMeasurement,
    AnalogProvenance,
    AnalogResult,
    AnalogSpec,
    Direction,
    MetricSpec,
)


def make_run_fn(spec, *, gain_at_unit=30.0, gain_per_w=10.0, power_per_w=1e-4):
    """A toy device model: gain_db and power_w increase with w_input."""

    def run_fn(params):
        w = params.get("w_input", 1.0)
        gain = gain_at_unit + gain_per_w * (w - 1.0)
        power = power_per_w * w
        return AnalogResult(
            measurements={
                "gain_db": AnalogMeasurement("gain_db", gain, "dB"),
                "power_w": AnalogMeasurement("power_w", power, "W"),
            },
            spec=spec,
            provenance=AnalogProvenance(pdk="ihp-sg13g2", config_snapshot=dict(params)),
        )

    return run_fn


def _gain_spec(limit=40.0):
    return AnalogSpec(
        name="ota", metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, limit, unit="dB")}
    )


def test_loop_converges_by_widening_input_pair():
    spec = _gain_spec(40.0)
    run = size_analog(make_run_fn(spec), {"w_input": 1.0}, budget=6)
    assert run.converged is True
    assert run.steps[-1].decision == "accepted"
    assert run.final_result.clean is True
    # it actually moved the knob upward via the recipe
    assert run.final_result.provenance.config_snapshot["w_input"] > 1.0
    # the applied (non-auto) move is flagged advisory and carries the unproven-tuning caveat
    move = run.steps[0]
    assert "advisory" in move.decision
    assert move.caveats and "ihp-sg13g2" in move.caveats[0]


def test_loop_accepts_immediately_when_already_clean():
    spec = _gain_spec(40.0)
    run = size_analog(make_run_fn(spec, gain_at_unit=50.0), {"w_input": 1.0}, budget=4)
    assert run.converged is True
    assert len(run.steps) == 1 and run.steps[0].decision == "accepted"


def test_loop_reverts_on_regression():
    # gain target needs a wider pair, but a tight power ceiling is tripped by the first move.
    spec = AnalogSpec(
        name="ota",
        metrics={
            "gain_db": MetricSpec("gain_db", Direction.MIN, 40.0, unit="dB"),
            "power_w": MetricSpec("power_w", Direction.MAX, 1.2e-4, unit="W"),
        },
    )
    run = size_analog(make_run_fn(spec), {"w_input": 1.0}, budget=6)
    assert run.converged is False
    assert run.steps[-1].decision == "revert"
    assert "power_w" in run.steps[-1].rationale


def test_loop_escalates_when_no_recipe_matches():
    # Only a power target (no recipe addresses power) -> nothing to apply -> escalate.
    spec = AnalogSpec(
        name="ota", metrics={"power_w": MetricSpec("power_w", Direction.MAX, 1e-9, unit="W")}
    )
    run = size_analog(make_run_fn(spec), {"w_input": 1.0}, budget=4)
    assert run.converged is False
    assert run.steps[-1].decision == "escalate"


def test_loop_exhausts_budget_when_moves_too_small():
    spec = _gain_spec(40.0)
    run = size_analog(
        make_run_fn(spec, gain_per_w=1.0), {"w_input": 1.0}, budget=3
    )
    assert run.converged is False
    assert run.steps[-1].decision == "budget_exhausted"
    assert len(run.steps) == 3


def test_loop_uses_judge_when_present():
    spec = _gain_spec(40.0)

    def judge(ctx):
        # A judge that jumps straight to a wide-enough pair.
        return {"w_input": 2.5} if "gain_db" in ctx["failures"] else None

    run = size_analog(make_run_fn(spec), {"w_input": 1.0}, budget=4, judge=judge)
    assert run.converged is True
    assert run.steps[0].decision == "judgment"
    assert run.steps[-1].decision == "accepted"


def test_spec_regressions_detects_pass_to_fail():
    spec = AnalogSpec(
        name="ota", metrics={"power_w": MetricSpec("power_w", Direction.MAX, 1e-4, unit="W")}
    )
    prev = AnalogResult(
        measurements={"power_w": AnalogMeasurement("power_w", 5e-5)}, spec=spec
    )
    curr = AnalogResult(
        measurements={"power_w": AnalogMeasurement("power_w", 2e-4)}, spec=spec
    )
    assert spec_regressions(prev, curr) == ["power_w"]
    assert spec_regressions(prev, prev) == []
