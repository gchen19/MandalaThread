"""Tests for the analog Pareto optimizer (A-track A1) — deterministic, no ngspice."""

from mandalathread.analog.models import (
    AnalogMeasurement,
    AnalogProvenance,
    AnalogResult,
    AnalogSpec,
    Direction,
    MetricSpec,
)
from mandalathread.analog.optimize import (
    AnalogPoint,
    dominates,
    optimize_analog,
    pareto_front,
    sweep_params,
)

OBJ = [("ugbw", "max"), ("phase_margin", "max")]


def test_sweep_params_one_knob_at_a_time_dedup_base_first():
    cfgs = sweep_params({"c_c": 1.0}, {"c_c": [1.0, 2.0, 4.0]})
    assert cfgs[0] == {"c_c": 1.0}  # base first
    assert {"c_c": 2.0} in cfgs and {"c_c": 4.0} in cfgs
    # base (1.0) appears once despite being in the sweep list too
    assert sum(c == {"c_c": 1.0} for c in cfgs) == 1


def _pt(ugbw, pm, clean=True):
    return AnalogPoint(params={}, metrics={"ugbw": ugbw, "phase_margin": pm}, clean=clean)


def test_dominates_and_frontier_capture_the_tradeoff():
    a = _pt(40e6, 30.0)  # fast, low PM
    b = _pt(10e6, 70.0)  # slow, high PM
    c = _pt(20e6, 50.0)  # middle
    dom = _pt(15e6, 45.0)  # dominated by c (worse on both)
    assert not dominates(a, b, OBJ) and not dominates(b, a, OBJ)  # mutually non-dominated
    assert dominates(c, dom, OBJ)
    front = pareto_front([a, b, c, dom], OBJ)
    assert set(id(p) for p in front) == {id(a), id(b), id(c)}  # the trade-off curve
    assert dom not in front


def test_unclean_points_excluded_from_frontier():
    good = _pt(20e6, 60.0, clean=True)
    bad = _pt(50e6, 80.0, clean=False)  # better on both but spec-failing
    assert pareto_front([good, bad], OBJ) == [good]


def test_optimize_sweeps_cc_and_reports_frontier_and_best():
    # Toy Miller model: UGBW ∝ 1/Cc, phase margin ↑ with Cc; gain fixed (clean if ≥40).
    spec = AnalogSpec(
        name="ota",
        metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, 40.0, unit="dB")},
    )

    def run_fn(params):
        cc = params["c_c"]
        return AnalogResult(
            measurements={
                "gain_db": AnalogMeasurement("gain_db", 48.0, "dB"),
                "ugbw": AnalogMeasurement("ugbw", 40e6 / cc, "Hz"),
                "phase_margin": AnalogMeasurement("phase_margin", 20.0 + 10.0 * cc, "deg"),
            },
            spec=spec,
            provenance=AnalogProvenance(pdk="ihp-sg13g2", config_snapshot=dict(params)),
        )

    res = optimize_analog(run_fn, {"c_c": 1.0}, {"c_c": [1.0, 2.0, 4.0]}, objectives=OBJ)
    # all clean (gain 48 ≥ 40) and each a distinct UGBW/PM trade -> all on the frontier
    assert len(res.points) == 3
    assert len(res.frontier) == 3
    # best UGBW is the smallest Cc; best phase margin is the largest Cc
    assert res.best["ugbw"].params["c_c"] == 1.0
    assert res.best["phase_margin"].params["c_c"] == 4.0
