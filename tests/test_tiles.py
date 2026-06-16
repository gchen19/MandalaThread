import pytest
from tapewright.tiles import TT_TILE_1x1_UM2, fits_tt_tile, tile_utilisation


def test_fits_single_tile():
    assert fits_tt_tile(10_000.0) is True
    assert fits_tt_tile(TT_TILE_1x1_UM2) is True
    assert fits_tt_tile(TT_TILE_1x1_UM2 + 1) is False


def test_fits_multi_tile():
    assert fits_tt_tile(20_000.0, n_tiles=1) is False
    assert fits_tt_tile(20_000.0, n_tiles=2) is True


def test_unknown_area_is_none():
    assert fits_tt_tile(None) is None
    assert tile_utilisation(None) is None


def test_tile_utilisation():
    assert tile_utilisation(8_000.0) == 0.5


# --- macro-aware reporting (order 09) --------------------------------------
from tapewright.tiles import tile_report, tiles_needed


def test_tiles_needed():
    assert tiles_needed(TT_TILE_1x1_UM2) == 1
    assert tiles_needed(TT_TILE_1x1_UM2 + 1) == 2
    assert tiles_needed(313_600.0) == 20      # 560x560 over a 160x100 tile
    assert tiles_needed(None) is None


def test_tile_report_accounts_for_macro_area():
    # a 560x560 die dominated by a ~203k um^2 SRAM macro
    rep = tile_report(313_600.0, n_tiles=1, macro_area_um2=203_316.0)
    assert rep["fits_n_tiles"] is False          # a single macro dwarfs a 1x1 tile
    assert rep["tiles_needed"] == 20
    assert rep["macro_fraction"] == pytest.approx(203_316.0 / 313_600.0)
    assert rep["macro_area_um2"] == 203_316.0


def test_tile_report_macro_free():
    rep = tile_report(8_000.0, macro_area_um2=None)
    assert rep["fits_n_tiles"] is True
    assert rep["macro_fraction"] is None
