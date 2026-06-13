"""Tiny Tapeout tile-fit checks (spec §6 definition-of-done #5).

A TapeWright run targeting a TT tile must *fit* the tile footprint. The exact tile
geometry varies by shuttle/PDK, so we keep a conservative 1x1 budget and a helper
that compares a run's die area against an N-tile budget. (The faithful check is a
green ``tt-gds-action`` run — D-004; this is the cheap local gate.)
"""

from __future__ import annotations

from typing import Optional

# A TT 1x1-class tile footprint in µm². Real shuttles vary (e.g. ~160x100 to
# ~161x111.52); we use the value our example config hardens against and treat it
# as the local budget. Update when targeting a specific shuttle.
TT_TILE_1x1_UM2 = 160.0 * 100.0


def fits_tt_tile(die_area_um2: Optional[float], n_tiles: int = 1) -> Optional[bool]:
    """True if ``die_area_um2`` fits within ``n_tiles`` TT 1x1 tiles.

    Returns ``None`` when the die area is unknown.
    """
    if die_area_um2 is None:
        return None
    return die_area_um2 <= n_tiles * TT_TILE_1x1_UM2


def tile_utilisation(die_area_um2: Optional[float], n_tiles: int = 1) -> Optional[float]:
    """Fraction (0-1+) of the N-tile budget the die consumes."""
    if die_area_um2 is None:
        return None
    return die_area_um2 / (n_tiles * TT_TILE_1x1_UM2)
