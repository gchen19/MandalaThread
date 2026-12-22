"""Does a die area fit a Tiny Tapeout tile?

The sizes come from :mod:`mandalathread.targets`; they differ per PDK, and only the
listed combinations exist (sky130 has 1x2 but no 2x1). Only areas are compared here, so
"does not fit" is certain, and "fits" means that the area is small enough. A design in
the Tiny Tapeout flow gets the die of its tile from the template, and
:func:`mandalathread.targets.suggest_tiles` picks a size from the cell area.
"""

from __future__ import annotations

from typing import Any, Optional

from .targets import TILE_SIZES_UM, tile_family

#: area of one sky130 tile (161.00 x 111.52 um)
TT_TILE_1x1_UM2 = 161.00 * 111.52


def _sizes(pdk: Optional[str]) -> list[tuple[int, float]]:
    """(number of tiles, area in um2) of every size the PDK has, smallest first."""
    out = []
    for name, (w, h) in TILE_SIZES_UM.get(tile_family(pdk) or "", {}).items():
        cols, rows = name.split("x")
        out.append((int(cols) * int(rows), w * h))
    return sorted(out)


def tiles_needed(die_area_um2: Optional[float], pdk: str = "sky130A") -> Optional[int]:
    """Tiles in the smallest size whose area holds the die. None if the area or the PDK
    is unknown, or if no size is big enough."""
    if not die_area_um2 or die_area_um2 < 0:
        return None
    return next((n for n, area in _sizes(pdk) if area >= die_area_um2), None)


def tile_utilisation(die_area_um2: Optional[float], n_tiles: int = 1,
                     pdk: str = "sky130A") -> Optional[float]:
    """Die area over the largest size of at most ``n_tiles`` tiles; above 1 it does not
    fit. None if the area or the PDK is unknown."""
    budget = max((area for n, area in _sizes(pdk) if n <= n_tiles), default=None)
    if not die_area_um2 or die_area_um2 < 0 or budget is None:
        return None
    return die_area_um2 / budget


def fits_tt_tile(die_area_um2: Optional[float], n_tiles: int = 1,
                 pdk: str = "sky130A") -> Optional[bool]:
    """Whether the area is within a size of at most ``n_tiles`` tiles; None if unknown."""
    used = tile_utilisation(die_area_um2, n_tiles, pdk)
    return None if used is None else used <= 1


def tile_report(die_area_um2: Optional[float], n_tiles: int = 1,
                pdk: str = "sky130A") -> dict[str, Any]:
    return {
        "die_area_um2": die_area_um2,
        "fits_n_tiles": fits_tt_tile(die_area_um2, n_tiles, pdk),
        "tile_utilisation": tile_utilisation(die_area_um2, n_tiles, pdk),
        "tiles_needed": tiles_needed(die_area_um2, pdk),
    }
