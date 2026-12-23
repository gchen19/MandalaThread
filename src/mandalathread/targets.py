"""Where is this design going, and what may its author change there?

The same failure needs a different fix on a Tiny Tapeout tile, a wafer.space slot
and a free-standing LibreLane design. On the shuttles the die is fixed, so
``FP_CORE_UTIL`` does nothing (LibreLane reads it only when ``FP_SIZING`` is
``relative``) and ``DIE_AREA`` is not the author's to change.

Tile sizes are copied from tt-support-tools ``tech/<pdk>/tile_sizes.yaml``
(a329b99, 2026-12-10). When a run sits in a checkout that has ``tt/``, that
checkout's own table is read instead.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

GENERIC = "generic"
TINYTAPEOUT = "tinytapeout"
WAFER_SPACE = "wafer-space"
TARGETS = (GENERIC, TINYTAPEOUT, WAFER_SPACE)

#: utilization a suggested tile should land at or below. Our own fixed-die runs
#: passed at 62 % and 84 % and failed at 94 %; public Tiny Tapeout runs have
#: failed detailed placement from 63 % up. So this is "likely", never "will fit".
COMFORTABLE_UTIL_PCT = 70.0

_IHP = {
    "1x1": (202.08, 154.98), "1x2": (202.08, 313.74), "2x1": (419.52, 154.98),
    "2x2": (419.52, 313.74), "3x1": (636.96, 154.98), "3x2": (636.96, 313.74),
    "3x4": (636.96, 710.64), "4x1": (854.40, 154.98), "4x2": (854.40, 313.74),
    "4x4": (854.40, 710.64), "5x4": (1071.84, 710.64), "6x1": (1289.28, 154.98),
    "6x2": (1289.28, 313.74), "6x4": (1289.28, 710.64), "8x1": (1724.16, 154.98),
    "8x2": (1724.16, 313.74), "8x4": (1724.16, 710.64),
}
#: in tile_sizes.yaml, without a DEF template (tt-support-tools a329b99)
_IHP_NO_TEMPLATE = frozenset({"2x1", "3x1", "4x1", "6x1", "8x1"})
TILE_SIZES_UM: dict[str, dict[str, tuple[float, float]]] = {
    "sky130": {
        "1x1": (161.00, 111.52), "1x2": (161.00, 225.76), "2x2": (334.88, 225.76),
        "3x2": (508.76, 225.76), "3x4": (508.76, 511.36), "4x2": (682.64, 225.76),
        "4x4": (682.64, 511.36), "5x4": (856.52, 511.36), "6x2": (1030.40, 225.76),
        "6x4": (1030.40, 511.36), "8x2": (1378.16, 225.76), "8x4": (1378.16, 511.36),
    },
    "gf180mcu": {
        "1x1": (346.64, 160.72), "2x1": (711.20, 160.72), "3x1": (1075.76, 160.72),
        "4x1": (1440.32, 160.72), "1x2": (346.64, 325.36), "2x2": (711.20, 325.36),
        "3x2": (1075.76, 325.36), "3x4": (1075.76, 736.96), "4x2": (1440.32, 325.36),
        "4x4": (1440.32, 736.96), "4x6": (1440.32, 1148.56), "4x8": (1440.32, 1560.16),
    },
    "ihp-sg13g2": _IHP,
    "ihp-sg13cmos5l": _IHP,
}


def tile_family(pdk: Optional[str]) -> Optional[str]:
    p = pdk.lower() if isinstance(pdk, str) else ""
    for fam in ("ihp-sg13cmos5l", "ihp-sg13g2", "gf180mcu", "sky130"):
        if p.startswith(fam):
            return fam
    return None


@dataclass
class Target:
    key: str
    repo_root: Optional[Path] = None
    #: FP_SIZING is absolute: utilization settings do not move the die edge
    fixed_die: bool = False
    #: someone else fixes the die size (a shuttle), so DIE_AREA is off limits
    die_locked: bool = False
    tiles: Optional[str] = None  # Tiny Tapeout: the current tile size
    tile_table: Optional[dict[str, tuple[float, float]]] = None  # sizes one can harden

    @property
    def title(self) -> str:
        return {TINYTAPEOUT: "Tiny Tapeout", WAFER_SPACE: "wafer.space"}.get(
            self.key, "LibreLane")

    @property
    def config_file(self) -> str:
        """The file the author edits, relative to the repository."""
        if self.key == TINYTAPEOUT:
            return "src/config.json"
        if self.key == WAFER_SPACE:
            return "librelane/config.yaml"
        if self.repo_root:
            for name in ("config.yaml", "config.json", "config.yml"):
                if (self.repo_root / name).exists():
                    return name
        return "your LibreLane config"

    def config_path(self) -> Optional[Path]:
        p = self.repo_root / self.config_file if self.repo_root else None
        return p if p is not None and p.is_file() else None


def _root_of(run_dir: Path) -> Optional[Path]:
    """The project a run belongs to: the parent of ``runs/`` (or of
    ``librelane/runs/``)."""
    if run_dir.parent.name != "runs":
        return None
    root = run_dir.parent.parent
    return root.parent if root.name == "librelane" else root


def _tile_from(resolved: dict[str, Any], table: dict[str, tuple[float, float]]
               ) -> Optional[str]:
    m = re.search(r"tt_block_(\d+x\d+)", str(resolved.get("FP_DEF_TEMPLATE") or ""))
    if m:
        return m.group(1)
    die = resolved.get("DIE_AREA")
    if isinstance(die, (list, tuple)) and len(die) == 4:
        try:
            w, h = float(die[2]) - float(die[0]), float(die[3]) - float(die[1])
        except (TypeError, ValueError):
            return None
        for name, (tw, th) in table.items():
            if abs(tw - w) < 0.02 and abs(th - h) < 0.02:
                return name
    return None


def read_tile_table(repo_root: Optional[Path], pdk: Optional[str]
                    ) -> dict[str, tuple[float, float]]:
    """The checkout's own ``tile_sizes.yaml`` if present, else the built-in copy."""
    if repo_root is not None and isinstance(pdk, str) and re.fullmatch(r"[\w.-]+", pdk):
        path = repo_root / "tt" / "tech" / pdk / "tile_sizes.yaml"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        out = {}
        for m in re.finditer(
                r'^"?(\d+x\d+)"?:\s*"?([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)"?', text, re.M):
            try:
                x0, y0, x1, y1 = (float(v) for v in m.groups()[1:])
            except ValueError:
                continue
            out[m.group(1)] = (x1 - x0, y1 - y0)
        if out:
            return out
    return TILE_SIZES_UM.get(tile_family(pdk) or "", {})


def has_template(tiles: str, repo_root: Optional[Path], pdk: Optional[str]) -> bool:
    """Whether Tiny Tapeout's tools ship the DEF template of a size. tile_sizes.yaml
    lists a few that they do not, and LibreLane cannot start without it."""
    if repo_root is not None and isinstance(pdk, str) and re.fullmatch(r"[\w.-]+", pdk):
        defs = repo_root / "tt" / "tech" / pdk / "def"
        if defs.is_dir():
            return any(defs.glob(f"tt_block_{tiles}_*.def"))
    return not ((tile_family(pdk) or "").startswith("ihp-") and tiles in _IHP_NO_TEMPLATE)


def detect(run_dir: Optional[Path], resolved: dict[str, Any],
           key: str = "auto", repo_root: Optional[Path] = None) -> Target:
    """Work out the target from the resolved config and the repository layout."""
    if repo_root is None and run_dir is not None:
        repo_root = _root_of(Path(run_dir).resolve())
    if key in ("", "auto", None):
        key = GENERIC
        design = str(resolved.get("DESIGN_NAME") or "")
        defines = str(resolved.get("VERILOG_DEFINES") or "")
        if "tt_block_" in str(resolved.get("FP_DEF_TEMPLATE") or "") \
                or (design.startswith("tt_um_") and Path(run_dir or ".").name == "wokwi"):
            key = TINYTAPEOUT
        elif re.search(r"\bSLOT_\w+", defines):
            key = WAFER_SPACE
        elif repo_root is not None:
            if (repo_root / "info.yaml").exists() and (repo_root / "src").is_dir():
                key = TINYTAPEOUT if Path(run_dir or ".").name == "wokwi" else GENERIC
            elif (repo_root / "librelane" / "slots").is_dir():
                key = WAFER_SPACE
    if key not in TARGETS:
        raise ValueError(f"unknown target {key!r}; use one of auto, {', '.join(TARGETS)}")
    shuttle = key in (TINYTAPEOUT, WAFER_SPACE)
    fixed = str(resolved.get("FP_SIZING") or "").lower() == "absolute" or shuttle
    t = Target(key, repo_root, fixed_die=fixed, die_locked=shuttle)
    if key == TINYTAPEOUT:
        table = read_tile_table(repo_root, resolved.get("PDK"))
        t.tiles = _tile_from(resolved, table)
        t.tile_table = {k: v for k, v in table.items()
                        if has_template(k, repo_root, resolved.get("PDK"))}
    return t


def core_margins(metrics: dict[str, Any]) -> tuple[float, float]:
    """(horizontal, vertical) space between die and core edge, both sides summed."""
    try:
        d = [float(x) for x in str(metrics["design__die__bbox"]).split()]
        c = [float(x) for x in str(metrics["design__core__bbox"]).split()]
        return (d[2] - d[0]) - (c[2] - c[0]), (d[3] - d[1]) - (c[3] - c[1])
    except (KeyError, ValueError, IndexError):
        return 5.52, 5.44  # sky130 tile: 6 sites and 1 row on each side


@dataclass
class TileAdvice:
    tiles: Optional[str]  # None: nothing in the table is big enough
    projected_util_pct: Optional[float]
    largest: str
    largest_util_pct: float


def suggest_tiles(cell_area_um2: float, table: dict[str, tuple[float, float]],
                  margins: tuple[float, float], current: Optional[str] = None,
                  max_util_pct: float = COMFORTABLE_UTIL_PCT,
                  fixed_um2: float = 0.0) -> Optional[TileAdvice]:
    """The smallest tile that brings ``cell_area_um2`` to a comfortable utilization.

    Utilization is what the placer means by it: the area of the cells it can move over
    the core area that fixed ones (``fixed_um2``, mostly macros) leave free. Sizes smaller than the current tile in either direction are skipped, so a
    macro or a pin arrangement that fits today still fits.
    """
    if not table or cell_area_um2 <= 0:
        return None
    cw, ch = table.get(current or "", (0.0, 0.0))
    sized = []
    for name, (w, h) in table.items():
        core = (w - margins[0]) * (h - margins[1]) - fixed_um2
        if core > 0:
            sized.append((w * h, name, 100.0 * cell_area_um2 / core, w, h))
    if not sized:
        return None
    sized.sort()
    _, largest, largest_util, _, _ = sized[-1]
    for _, name, util, w, h in sized:
        if name != current and w >= cw - 0.01 and h >= ch - 0.01 and util <= max_util_pct:
            return TileAdvice(name, util, largest, largest_util)
    return TileAdvice(None, None, largest, largest_util)
