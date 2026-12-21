from mandalathread.analog import ingest
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec

# Real-shape ngspice -b output: meas echoes a value, print echoes it again; a `when`
# target that isn't found prints "= failed".
NGSPICE_OK = """\
Note: No compatibility mode selected!

gain_db             =  4.512000e+01
ugbw                =  failed
power_w             =  5.000000e-04
gain_db = 45.12
power_w = 5.00000e-04
"""


def test_parse_measurements_dedups_and_drops_failed():
    meas = ingest.parse_measurements(NGSPICE_OK)
    assert set(meas) == {"gain_db", "power_w"}  # ugbw "failed" -> dropped
    assert meas["gain_db"].value == 45.12  # later (print) value wins
    assert meas["power_w"].value == 5e-4


def test_parse_ngspice_attaches_spec_and_units():
    spec = AnalogSpec(
        name="ota",
        metrics={
            "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
            "power_w": MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W"),
            "ugbw": MetricSpec("ugbw", Direction.MIN, limit=1e6, unit="Hz"),
        },
    )
    result = ingest.parse_ngspice(NGSPICE_OK, spec=spec)
    # units come from the spec without restating them
    assert result.measurements["gain_db"].unit == "dB"
    assert result.provenance.simulator == "ngspice"
    # gain + power pass; ugbw failed -> missing -> fails its spec
    assert result.checks == {"gain_db": True, "power_w": True, "ugbw": False}
    assert result.clean is False
    assert result.failures == ["ugbw"]
    assert result.raw == NGSPICE_OK


def test_parse_ngspice_no_spec_is_unjudged():
    result = ingest.parse_ngspice(NGSPICE_OK)
    assert result.clean is None
    assert result.measurements["gain_db"].value == 45.12
