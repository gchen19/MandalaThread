from mandalathread import pdk
from mandalathread.models import Area, Provenance, RunMetrics, Signoff, Timing
from mandalathread.patterns import (
    DEFAULT_VALIDATED_PDKS,
    match_recipes,
    pdk_recipe_warnings,
    recipe_pdk_warning,
)


def test_resolve_family_accepts_pdk_names_and_families():
    assert pdk.resolve_family("sky130A") == "sky130"
    assert pdk.resolve_family("sky130B") == "sky130"
    assert pdk.resolve_family("gf180mcuD") == "gf180mcu"
    assert pdk.resolve_family("GF180MCUD") == "gf180mcu"  # case-insensitive
    assert pdk.resolve_family("gf180mcu") == "gf180mcu"   # family key itself
    assert pdk.resolve_family("ihp-sg13g2") == "ihp-sg13g2"
    assert pdk.resolve_family("sg13g2") == "ihp-sg13g2"   # alias
    assert pdk.resolve_family("not-a-pdk") is None
    assert pdk.resolve_family(None) is None
    assert pdk.resolve_family("") is None


def test_validated_pdks():
    # All three families have a captured live close (Arc 2,
    # tests/test_pdk_validation.py): sky130 (the original tt_um_tapewright_pwm
    # tile) plus gf180mcu and ihp-sg13g2 (2026-06-20).
    assert pdk.is_validated("sky130A") is True
    assert pdk.is_validated("gf180mcuD") is True
    assert pdk.is_validated("ihp-sg13g2") is True
    assert pdk.is_validated("unknown") is False
    # every profile is internally consistent
    for family, profile in pdk.KNOWN_PDKS.items():
        assert profile.family == family
        assert profile.default_pdk in profile.pdk_names
        assert profile.gl_verilog_sources  # non-empty cell-model list


def test_gl_makefile_lines_are_pdk_relative():
    sky = pdk.gl_makefile_lines(pdk.profile_for("sky130A"))
    assert "sky130A/libs.ref/sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v" in sky
    assert sky.count("VERILOG_SOURCES += $(PDK_ROOT)/") == 2

    gf = pdk.gl_makefile_lines(pdk.profile_for("gf180mcuD"))
    assert "gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog/" in gf
    assert "sky130" not in gf

    ihp = pdk.gl_makefile_lines(pdk.profile_for("ihp-sg13g2"))
    assert ihp.count("VERILOG_SOURCES += $(PDK_ROOT)/") == 1  # single combined file


def _congested_run(pdk_name) -> RunMetrics:
    return RunMetrics(
        timing=Timing(wns_ns=0.0),
        area=Area(utilization_pct=88.0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        provenance=Provenance(pdk=pdk_name, config_snapshot={"FP_CORE_UTIL": 45}),
    )


def test_recipes_default_to_sky130_validated():
    # The seeded recipes carry the default validated set; tuning is sky130-proven.
    for r in match_recipes(_congested_run("sky130A")):
        assert r.validated_pdks == DEFAULT_VALIDATED_PDKS == ("sky130",)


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
        assert warns and any(family in w and "congestion_lower_util" in w for w in warns)


def test_warning_on_unknown_pdk():
    recipe = match_recipes(_congested_run("mystery"))[0]
    warn = recipe_pdk_warning(recipe, "mystery")
    assert warn and "unrecognised" in warn
