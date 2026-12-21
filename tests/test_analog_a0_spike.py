"""Arc 4 / A0 spike — lock in the ngspice -> typed-result ingest (CI-safe, no ngspice).

The A0 spike (`spikes/analog-a0/`) proves MandalaThread's structured-data discipline carries
to the analog SPICE flow. CI has no ngspice, so this test feeds *captured* ngspice `meas`
output to the spike's parser and asserts it yields a typed `AnalogResult` — the same
"raw tool text -> typed model" contract `mandalathread.ingest` enforces for LibreLane.

When D-011 is ratified, the A1 build promotes this parser into `src/mandalathread/analog/`
with the real typed models; this test moves with it.
"""

import importlib.util
import sys
from pathlib import Path

_PARSER = Path(__file__).parent.parent / "spikes" / "analog-a0" / "parse_measure.py"


def _load_parser():
    spec = importlib.util.spec_from_file_location("a0_parse_measure", _PARSER)
    mod = importlib.util.module_from_spec(spec)
    # Register before exec so dataclass type-hint introspection can resolve the module.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# A representative slice of real ngspice -b output for the RC low-pass deck.
NGSPICE_OUTPUT = """\
Note: No compatibility mode selected!

Circuit: * arc 4 / a0 spike

gain_dc_db          =  -4.342946e-06
f_3db               =  9.976272e+02
gain_at_fc          =  -3.010302e+00
gain_dc_db = -4.34295e-06
f_3db = 9.976272e+02
gain_at_fc = -3.01030e+00
"""


def test_parser_extracts_typed_measurements():
    p = _load_parser()
    meas = p.parse(NGSPICE_OUTPUT)
    assert set(meas) == {"gain_dc_db", "f_3db", "gain_at_fc"}
    assert meas["f_3db"].value == 9.976272e02
    assert meas["f_3db"].unit == "Hz"
    assert meas["gain_at_fc"].unit == "dB"


def test_result_is_clean_within_tolerance():
    p = _load_parser()
    meas = p.parse(NGSPICE_OUTPUT)
    result = p.AnalogResult(
        analysis="ac",
        measurements=meas,
        expected={"f_3db": 1000.0, "gain_dc_db": 0.0, "gain_at_fc": -3.0},
        checks={"f_3db": True, "gain_dc_db": True, "gain_at_fc": True},
    )
    assert result.clean is True
    # f_3db ~ 997.6 Hz is within 5% of the 1 kHz target.
    assert abs(meas["f_3db"].value - 1000.0) <= 1000.0 * 0.05


def test_clean_is_none_without_checks():
    p = _load_parser()
    result = p.AnalogResult(analysis="ac", measurements={})
    assert result.clean is None  # no expectations declared -> can't judge
