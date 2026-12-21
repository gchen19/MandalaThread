"""Tiny Tapeout tile-fit checks (spec §6 definition-of-done #5).

A MandalaThread run targeting a TT tile must *fit* the tile footprint. The exact tile
geometry varies by shuttle/PDK, so we keep a conservative 1x1 budget and a helper
that compares a run's die area against an N-tile budget. (The faithful check is a
green ``tt-gds-action`` run — D-004; this is the cheap local gate.)
"""

from __future__ import annotations

import math
from typing import Any, Optional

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


def tiles_needed(die_area_um2: Optional[float]) -> Optional[int]:
    """Minimum whole TT 1x1 tiles whose combined area covers ``die_area_um2``."""
    if die_area_um2 is None:
        return None
    return max(1, math.ceil(die_area_um2 / TT_TILE_1x1_UM2))


def tile_report(
    die_area_um2: Optional[float],
    n_tiles: int = 1,
    macro_area_um2: Optional[float] = None,
) -> dict[str, Any]:
    """Honest tile-fit report that accounts for hard-macro area (order 09).

    A single SRAM macro can dwarf a 1x1 tile, so a macro-bearing die must be
    reported as the (large) area it is, with the macro's share called out, rather
    than silently failing a 1x1 check. ``macro_fraction`` is the macro's share of
    the die area (0-1), or None when either area is unknown.
    """
    macro_fraction: Optional[float] = None
    if (
        die_area_um2 is not None
        and macro_area_um2 is not None
        and die_area_um2 > 0
    ):
        macro_fraction = macro_area_um2 / die_area_um2
    return {
        "die_area_um2": die_area_um2,
        "macro_area_um2": macro_area_um2,
        "macro_fraction": macro_fraction,
        "fits_n_tiles": fits_tt_tile(die_area_um2, n_tiles),
        "tile_utilisation": tile_utilisation(die_area_um2, n_tiles),
        "tiles_needed": tiles_needed(die_area_um2),
    }
