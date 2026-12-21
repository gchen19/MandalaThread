from mandalathread.analog.models import (
    AnalogMeasurement,
    AnalogResult,
    AnalogSpec,
    Direction,
    MetricSpec,
    worst_case,
)


def test_metric_spec_directions():
    gain = MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB")
    assert gain.satisfied_by(45.0) is True
    assert gain.satisfied_by(39.9) is False

    power = MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W")
    assert power.satisfied_by(5e-4) is True
    assert power.satisfied_by(2e-3) is False

    pm = MetricSpec("pm_deg", Direction.RANGE, lo=45.0, hi=90.0, unit="deg")
    assert pm.satisfied_by(60.0) is True
    assert pm.satisfied_by(30.0) is False
    assert pm.satisfied_by(95.0) is False


def _spec() -> AnalogSpec:
    return AnalogSpec(
        name="miller_ota",
        metrics={
            "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
            "power_w": MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W"),
        },
    )


def test_result_clean_and_failures():
    spec = _spec()
    ok = AnalogResult(
        measurements={
            "gain_db": AnalogMeasurement("gain_db", 45.0, "dB"),
            "power_w": AnalogMeasurement("power_w", 5e-4, "W"),
        },
        spec=spec,
    )
    assert ok.clean is True
    assert ok.failures == []

    bad = AnalogResult(
        measurements={"gain_db": AnalogMeasurement("gain_db", 30.0, "dB")},
        spec=spec,
    )
    assert bad.clean is False
    # gain misses and power has no measurement -> both fail
    assert set(bad.failures) == {"gain_db", "power_w"}


def test_clean_is_none_without_spec():
    r = AnalogResult(measurements={"gain_db": AnalogMeasurement("gain_db", 45.0)})
    assert r.clean is None
    assert r.checks == {}


def test_to_dict_is_json_safe():
    spec = _spec()
    r = AnalogResult(
        measurements={"gain_db": AnalogMeasurement("gain_db", 45.0, "dB")}, spec=spec
    )
    d = r.to_dict()
    assert d["spec"] == "miller_ota"
    assert d["measurements"]["gain_db"]["value"] == 45.0
    assert d["clean"] is False  # power_w missing


def test_worst_case_is_and_across_corners():
    spec = _spec()
    tt = AnalogResult(
        measurements={
            "gain_db": AnalogMeasurement("gain_db", 45.0),
            "power_w": AnalogMeasurement("power_w", 5e-4),
        },
        spec=spec,
    )
    ss = AnalogResult(
        measurements={
            "gain_db": AnalogMeasurement("gain_db", 38.0),  # fails in the slow corner
            "power_w": AnalogMeasurement("power_w", 5e-4),
        },
        spec=spec,
    )
    agg = worst_case([tt, ss])
    assert agg == {"gain_db": False, "power_w": True}
