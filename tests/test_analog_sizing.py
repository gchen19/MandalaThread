from tapewright.analog import sizing
from tapewright.analog.models import (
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


def test_gain_recipe_matches_only_when_gain_misses():
    assert sizing.match_recipes(_result(30.0)) == [sizing.GAIN_BOOST]  # below 40 dB
    assert sizing.match_recipes(_result(45.0)) == []  # meets spec


def test_proposal_scales_input_width():
    proposal = sizing.GAIN_BOOST.propose(_result(30.0, w_input=2.0))
    assert proposal["w_input_scale"] == 1.5
    assert proposal["w_input"] == 3.0  # 2.0 * 1.5
    # netlist-agnostic when no current width is known
    assert sizing.GAIN_BOOST.propose(_result(30.0))["w_input"] is None


def test_caveat_always_fires_until_validated():
    # Nothing is analog-validated yet -> every matching recipe carries a caveat.
    caveats = sizing.sizing_caveats(_result(30.0, pdk="ihp-sg13g2"))
    assert caveats and "boost_input_pair_gain" in caveats[0]
    assert "ihp-sg13g2" in caveats[0]
    # clean result -> no matching recipe -> no caveat
    assert sizing.sizing_caveats(_result(45.0, pdk="ihp-sg13g2")) == []


def test_caveat_silenced_once_pdk_is_validated():
    # Simulate a future live close validating the tuning on a process.
    proven = sizing.SizingRecipe(
        name="boost_input_pair_gain",
        description="x",
        detects=sizing._gain_below_spec,
        propose=sizing._boost_input_pair,
        rationale="x",
        validated_pdks=("ihp-sg13g2",),
    )
    assert sizing.recipe_caveat(proven, "ihp-sg13g2") is None
    assert sizing.recipe_caveat(proven, "sky130A") is not None  # still unproven there


def test_analog_recipes_default_to_non_auto():
    # Analog proposals are advisory by default (a human/judge decides) — D-003 posture.
    assert all(r.auto is False for r in sizing.SIZING_RECIPES)
