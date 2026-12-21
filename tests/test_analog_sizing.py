from mandalathread.analog import sizing
from mandalathread.analog.models import (
    AnalogMeasurement,
    AnalogProvenance,
    AnalogResult,
    AnalogSpec,
    Direction,
    MetricSpec,
)

SPEC = AnalogSpec(
    name="ota",
    metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB")},
)


def _result(gain_db: float, w_input=None, pdk=None) -> AnalogResult:
    snap = {"w_input": w_input} if w_input is not None else {}
    return AnalogResult(
        measurements={"gain_db": AnalogMeasurement("gain_db", gain_db, "dB")},
        spec=SPEC,
        provenance=AnalogProvenance(pdk=pdk, config_snapshot=snap),
    )


def test_gain_recipe_matches_only_when_gain_misses_and_knob_present():
    # gain miss + a w_input knob -> the input-pair recipe (only); no nx -> no device recipe
    assert sizing.match_recipes(_result(30.0, w_input=2.0)) == [sizing.GAIN_BOOST]
    assert sizing.match_recipes(_result(45.0, w_input=2.0)) == []  # meets spec
    # a gain miss with no recognised knob matches nothing
    assert sizing.match_recipes(_result(30.0)) == []


def test_device_size_recipe_matches_on_nx_knob():
    r = _result(20.0)
    r.provenance.config_snapshot["nx"] = 1.0
    assert sizing.match_recipes(r) == [sizing.DEVICE_SIZE_BOOST]
    assert sizing.DEVICE_SIZE_BOOST.propose(r) == {"nx": 1.5}


def test_length_recipe_matches_on_l_dev_knob():
    r = _result(20.0)
    r.provenance.config_snapshot["l_dev"] = 0.5
    assert sizing.match_recipes(r) == [sizing.GAIN_LENGTH_BOOST]
    assert sizing.GAIN_LENGTH_BOOST.propose(r) == {"l_dev": 0.75}


def test_phase_margin_recipe_matches_on_cc_knob():
    # A phase-margin miss (not a gain miss) with a Cc knob -> the compensation recipe only.
    spec = AnalogSpec(
        name="ota",
        metrics={
            "phase_margin": MetricSpec("phase_margin", Direction.MIN, 60.0, unit="deg")
        },
    )
    r = AnalogResult(
        measurements={"phase_margin": AnalogMeasurement("phase_margin", 30.0, "deg")},
        spec=spec,
        provenance=AnalogProvenance(pdk="ihp-sg13g2", config_snapshot={"c_c": 1.0}),
    )
    assert sizing.match_recipes(r) == [sizing.PHASE_MARGIN_COMP]
    assert sizing.PHASE_MARGIN_COMP.propose(r) == {"c_c": 1.5}


def test_proposal_scales_input_width():
    proposal = sizing.GAIN_BOOST.propose(_result(30.0, w_input=2.0))
    assert proposal == {"w_input": 3.0}  # 2.0 * 1.5, clean delta only
    # netlist-agnostic: no proposal when the knob isn't present
    assert sizing.GAIN_BOOST.propose(_result(30.0)) == {}


def test_caveat_always_fires_until_validated():
    # Nothing is analog-validated yet -> every matching recipe carries a caveat.
    caveats = sizing.sizing_caveats(_result(30.0, w_input=2.0, pdk="ihp-sg13g2"))
    assert caveats and "boost_input_pair_gain" in caveats[0]
    assert "ihp-sg13g2" in caveats[0]
    # clean result -> no matching recipe -> no caveat
    assert sizing.sizing_caveats(_result(45.0, w_input=2.0, pdk="ihp-sg13g2")) == []


def test_caveat_silenced_once_pdk_is_validated():
    # Simulate a future live close validating the tuning on a process.
    proven = sizing.SizingRecipe(
        name=sizing.GAIN_BOOST.name,
        description="x",
        detects=sizing.GAIN_BOOST.detects,
        propose=sizing.GAIN_BOOST.propose,
        rationale="x",
        validated_pdks=("ihp-sg13g2",),
    )
    assert sizing.recipe_caveat(proven, "ihp-sg13g2") is None
    assert sizing.recipe_caveat(proven, "sky130A") is not None  # still unproven there


def test_analog_recipes_default_to_non_auto():
    # Analog proposals are advisory by default (a human/judge decides) — D-003 posture.
    assert all(r.auto is False for r in sizing.SIZING_RECIPES)
