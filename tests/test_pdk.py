from mandalathread import pdk
from mandalathread.models import Provenance, Routing, RunMetrics, Signoff, Timing
from mandalathread.patterns import (
    match_recipes,
    pdk_recipe_warnings,
    recipe_pdk_warning,
)
from mandalathread.targets import TILE_SIZES_UM, tile_family


def test_resolve_family_accepts_pdk_names_and_families():
    assert pdk.resolve_family("sky130A") == "sky130"
    assert pdk.resolve_family("sky130B") == "sky130"
    assert pdk.resolve_family("gf180mcuD") == "gf180mcu"
    assert pdk.resolve_family("GF180MCUD") == "gf180mcu"  # case-insensitive
    assert pdk.resolve_family("gf180mcu") == "gf180mcu"   # family key itself
    assert pdk.resolve_family("ihp-sg13g2") == "ihp-sg13g2"
    assert pdk.resolve_family("sg13g2") == "ihp-sg13g2"   # alias
    assert pdk.resolve_family("ihp-sg13cmos5l") == "ihp-sg13cmos5l"
    assert pdk.resolve_family("not-a-pdk") is None
    assert pdk.resolve_family(None) is None
    assert pdk.resolve_family("") is None


def test_validated_pdks():
    # A clean harden of ours exists for these three (tests/test_pdk_validation.py).
    assert pdk.is_validated("sky130A") is True
    assert pdk.is_validated("gf180mcuD") is True
    assert pdk.is_validated("ihp-sg13g2") is True
    assert pdk.is_validated("ihp-sg13cmos5l") is False
    assert pdk.is_validated("unknown") is False


def test_profiles_are_consistent():
    for family, profile in pdk.KNOWN_PDKS.items():
        assert profile.family == family
        assert profile.default_pdk in profile.pdk_names
        assert tile_family(profile.default_pdk) == family
        assert family in TILE_SIZES_UM


def _congested_run(pdk_name) -> RunMetrics:
    return RunMetrics(
        timing=Timing(wns_ns=0.0, hold_violations=0),
        routing=Routing(drc_violations=5),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        provenance=Provenance(pdk=pdk_name, config_snapshot={"FP_CORE_UTIL": 45}),
    )


def test_util_fix_was_measured_on_sky130():
    for r in match_recipes(_congested_run("sky130A")):
        assert r.validated_pdks == ("sky130",)


def test_no_warning_on_validated_pdk():
    assert pdk_recipe_warnings(_congested_run("sky130A")) == []
    # Missing PDK -> we can't tell, so we don't warn.
    assert pdk_recipe_warnings(_congested_run(None)) == []


def test_warning_on_recipe_unvalidated_pdk():
    # A recipe's *tuning* is sky130-proven only, independent of whether the PDK
    # itself hardens clean. gf180mcu is a validated PDK (live close captured), yet
    # its recovery recipes were never exercised there (the demo closed first-pass),
    # so a per-recipe re-tune caveat still fires — keeping recipe_pdk_warning honest.
    for unproven in ("gf180mcuD", "ihp-sg13g2"):
        warns = pdk_recipe_warnings(_congested_run(unproven))
        family = pdk.resolve_family(unproven)
        assert warns and any(family in w and "lower_core_util" in w for w in warns)


def test_warning_on_unknown_pdk():
    recipe = match_recipes(_congested_run("mystery"))[0]
    warn = recipe_pdk_warning(recipe, "mystery")
    assert warn and "not on mystery" in warn
