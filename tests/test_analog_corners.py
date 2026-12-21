"""Tests for analog corner / Monte-Carlo fan-out (A-track A1) — deterministic, no ngspice."""

from mandalathread.analog.corners import (
    make_corner_run_fn,
    run_corners,
    worst_case_result,
)
from mandalathread.analog.loop import size_analog
from mandalathread.analog.models import (
    AnalogMeasurement,
    AnalogProvenance,
    AnalogResult,
    AnalogSpec,
    Direction,
    MetricSpec,
)
from mandalathread.analog.models import worst_case as worst_case_checks

SPEC = AnalogSpec(
    name="ota",
    metrics={
        "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
        "power_w": MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W"),
    },
)


def _result(gain, power, corner="tt", params=None):
    return AnalogResult(
        measurements={
            "gain_db": AnalogMeasurement("gain_db", gain, "dB"),
            "power_w": AnalogMeasurement("power_w", power, "W"),
        },
        spec=SPEC,
        provenance=AnalogProvenance(
            pdk="ihp-sg13g2", corner=corner, config_snapshot=dict(params or {})
        ),
    )


def test_worst_case_picks_direction_aware_worst_per_metric():
    results = [
        _result(45.0, 5e-4, "tt"),  # both pass
        _result(41.0, 9e-4, "ff"),  # worst power (highest)
        _result(38.0, 6e-4, "ss"),  # worst gain (lowest)
    ]
    wc = worst_case_result(results)
    # MIN metric -> lowest value kept; MAX metric -> highest value kept
    assert wc.measurements["gain_db"].value == 38.0
    assert wc.measurements["power_w"].value == 9e-4
    assert wc.provenance.corner == "worst-case"
    # gain fails in ss (38 < 40); power passes everywhere (<1e-3)
    assert wc.checks == {"gain_db": False, "power_w": True}
    assert wc.clean is False


def test_worst_case_result_checks_equal_and_of_corner_checks():
    results = [_result(45.0, 5e-4, "tt"), _result(38.0, 6e-4, "ss")]
    assert worst_case_result(results).checks == worst_case_checks(results)


def test_missing_metric_in_a_corner_fails_across_corners():
    full = _result(45.0, 5e-4, "tt")
    partial = AnalogResult(
        measurements={"gain_db": AnalogMeasurement("gain_db", 45.0, "dB")},  # no power
        spec=SPEC,
        provenance=AnalogProvenance(pdk="ihp-sg13g2", corner="ss"),
    )
    wc = worst_case_result([full, partial])
    assert "power_w" not in wc.measurements  # omitted -> evaluated as a fail
    assert wc.checks["power_w"] is False
    assert wc.checks["gain_db"] is True


def test_run_corners_invokes_each_corner():
    seen = []

    def per_corner(params, corner):
        seen.append(corner)
        return _result(45.0, 5e-4, corner, params)

    results = run_corners(per_corner, {"w_input": 1.0}, ["tt", "ss", "ff"])
    assert seen == ["tt", "ss", "ff"]
    assert [r.provenance.corner for r in results] == ["tt", "ss", "ff"]


def test_sizing_loop_drives_worst_corner_to_spec():
    # gain scales with w_input and with a per-corner factor; ss is the slow corner.
    factor = {"tt": 1.0, "ss": 0.7, "ff": 1.4}

    def per_corner(params, corner):
        w = params.get("w_input", 1.0)
        gain = 30.0 + 12.0 * (w - 1.0) * factor[corner]
        return _result(gain, 5e-4, corner, params)

    spec = AnalogSpec(
        name="ota_gain",
        metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, 40.0, unit="dB")},
    )

    # rebind per_corner's result spec to the gain-only spec for a clean convergence check
    def per_corner_gain(params, corner):
        w = params.get("w_input", 1.0)
        gain = 30.0 + 12.0 * (w - 1.0) * factor[corner]
        return AnalogResult(
            measurements={"gain_db": AnalogMeasurement("gain_db", gain, "dB")},
            spec=spec,
            provenance=AnalogProvenance(pdk="ihp-sg13g2", corner=corner, config_snapshot=dict(params)),
        )

    run_fn = make_corner_run_fn(per_corner_gain, ["tt", "ss", "ff"])
    run = size_analog(run_fn, {"w_input": 1.0}, budget=12)
    assert run.converged is True
    # the merged (worst-case) final result is clean -> every corner meets spec
    assert run.final_result.clean is True
    # convergence was gated by the slow (ss) corner, so w had to grow well past the
    # tt-only requirement
    assert run.final_result.provenance.config_snapshot["w_input"] > 2.0
