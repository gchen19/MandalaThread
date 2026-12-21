import pytest
from mandalathread.tiles import TT_TILE_1x1_UM2, fits_tt_tile, tile_utilisation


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
from mandalathread.tiles import tile_report, tiles_needed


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


# --- SoC Arc S-5: TT CPU-subsystem tile-fit oracle (qspi_boot) ----------------
# The silicon-bound subsystem (PicoRV32 core + 2 QSPI controllers + boot ROM +
# UART/GPIO) hardened clean at DIE 800x500 um = 400000 um2 (docs/work/13). The
# whole point of S-5's tile budget is that fits_tt_tile must catch an
# under-declared tile count *loudly and deterministically* (Mutant A) — long
# before a late placement abort — using only tiles.py (pure Python, no harden).
QSPI_BOOT_DIE_UM2 = 800.0 * 500.0   # MEASURED hardened die area (5x5 = 25 1x1 tiles)
QSPI_BOOT_TILES = 25


def test_qspi_boot_fits_its_declared_tiles():
    """Clean half: the subsystem fits at its measured/declared 25-tile (5x5) budget."""
    assert tiles_needed(QSPI_BOOT_DIE_UM2) == QSPI_BOOT_TILES
    assert fits_tt_tile(QSPI_BOOT_DIE_UM2, QSPI_BOOT_TILES) is True


def test_qspi_boot_tile_overflow_mutant_fails_loudly():
    """Mutant A (tile overflow): declaring TOO FEW tiles must fail fits_tt_tile.

    This is the deterministic, pre-harden catch the roadmap demands — an
    under-declared TT config is rejected here (a hard False), not discovered as a
    late placement/legalization abort. A 1x1 (or any count < 25) declaration for
    this 400000 um2 subsystem must be False; an always-True checker fails this test.
    """
    # under-declare: 1x1, and the largest still-too-small count (24 of 25)
    assert fits_tt_tile(QSPI_BOOT_DIE_UM2, 1) is False
    assert fits_tt_tile(QSPI_BOOT_DIE_UM2, QSPI_BOOT_TILES - 1) is False
    # over-budget util is reported >1.0 so the overflow is quantified, not silent
    assert tile_utilisation(QSPI_BOOT_DIE_UM2, 1) > 1.0
    # the honest minimum is exactly the measured count
    assert tiles_needed(QSPI_BOOT_DIE_UM2) == QSPI_BOOT_TILES
