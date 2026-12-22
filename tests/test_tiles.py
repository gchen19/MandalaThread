"""Tile fit by area, with the real sizes of each PDK."""

import pytest

from mandalathread.targets import TILE_SIZES_UM
from mandalathread.tiles import (
    TT_TILE_1x1_UM2,
    fits_tt_tile,
    tile_report,
    tile_utilisation,
    tiles_needed,
)


@pytest.mark.parametrize("pdk,family", [
    ("sky130A", "sky130"), ("gf180mcuD", "gf180mcu"), ("ihp-sg13g2", "ihp-sg13g2"),
    ("ihp-sg13cmos5l", "ihp-sg13cmos5l")])
def test_the_die_of_a_real_tile_fits_that_tile(pdk, family):
    for name, (w, h) in TILE_SIZES_UM[family].items():
        cols, rows = map(int, name.split("x"))
        assert fits_tt_tile(w * h, cols * rows, pdk) is True, name
    w, h = TILE_SIZES_UM[family]["1x1"]
    assert tiles_needed(w * h, pdk) == 1
    assert fits_tt_tile(w * h + 1, 1, pdk) is False


def test_only_sizes_that_exist_are_counted():
    # sky130 has no 11-tile size: 176000 um2 needs the 12 tiles of 3x4.
    assert tiles_needed(176_000.0) == 12
    assert fits_tt_tile(176_000.0, 11) is False
    assert tiles_needed(400_000.0) == 20
    # 4x4 has more area than 8x2, so the area of 16 tiles is not one number.
    assert fits_tt_tile(682.64 * 511.36, 16) is True


def test_the_pdk_matters():
    assert fits_tt_tile(50_000.0, 1, "gf180mcuD") is True
    assert fits_tt_tile(50_000.0, 1, "sky130A") is False


def test_unknown_is_none():
    assert fits_tt_tile(None) is None
    assert tile_utilisation(None) is None
    assert fits_tt_tile(100.0, 1, "some-other-pdk") is None
    assert tiles_needed(10_000_000.0) is None
    for area in (0, -5.0):  # no design has this area, so it is not a fit
        assert fits_tt_tile(area) is None and tiles_needed(area) is None


def test_report():
    r = tile_report(TT_TILE_1x1_UM2 * 1.5)
    assert r["fits_n_tiles"] is False
    assert r["tile_utilisation"] == pytest.approx(1.5)
    assert r["tiles_needed"] == 2
