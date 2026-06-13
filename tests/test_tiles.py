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
