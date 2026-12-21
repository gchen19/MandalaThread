"""Spatial congestion + DRC localization (observability arc O-5).

Two structured surfaces, two pure functions:

* :func:`parse_congestion_report` reads the OpenROAD ``GRT-0096`` "Final
  congestion report" (the layer-summary table LibreLane captures to
  ``<run>/.../congestion.rpt`` and that Arc O-0 committed under
  ``tests/fixtures/signoff/*/congestion.rpt``) into ranked
  :class:`~mandalathread.models.CongestionHotspot` records. The report is a
  per-*layer* table — there is no (x,y) tile grid in this surface — so the
  honest "region" is the routing layer; on a dense block the local metal layers
  (met1/met2) saturate first, which *is* the spatial signature of a packed
  region (the dense MAC array in ``congestion_demo``).

* :func:`cluster_violations` aggregates a ``list[Violation]`` by
  ``(rule, region)`` so a flat DRC count becomes "N of M are the same rule in
  region R". ``region`` is a coarse grid bucket derived from each violation's
  ``location`` when it carries ``(x, y)`` coordinates, else the raw location
  token.

Both are deliberately log-light: the congestion parser reads exactly the
committed structured report (no re-run, no scraping of arbitrary step logs), and
the clusterer reads only the already-typed ``Violation`` list — same "structured
surfaces over log-scraping" discipline as the rest of the model. Neither invokes
any EDA tool, so the gate runs under plain ``pytest`` over committed fixtures.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Optional

from .models import CongestionHotspot, DrcCluster, Violation

# A layer row in the GRT-0096 table, e.g.
#   met2             33369         14639           43.87%             0 /  0 /  0
# Columns: <layer> <resource> <demand> <usage%> <maxH> / <maxV> / <totalOverflow>
_LAYER_ROW = re.compile(
    r"^\s*(?P<layer>[A-Za-z]\w*)\s+"
    r"(?P<resource>\d+)\s+"
    r"(?P<demand>\d+)\s+"
    r"(?P<usage>[\d.]+)%\s+"
    r"(?P<maxh>\d+)\s*/\s*(?P<maxv>\d+)\s*/\s*(?P<overflow>\d+)\s*$"
)

# Default coordinate-grid resolution for DRC clustering (cells per axis). A
# violation at (x, y) is bucketed into one of GRID x GRID coarse regions named
# by compass position, so nearby violations cluster even with jittered coords.
_DRC_GRID = 3

# Extract a leading (x, y) pair from a violation location string. Tolerant of
# "(12.5, 30.0)", "12.5 30.0", "12.5,30.0", trailing units/text.
_XY = re.compile(r"[-+]?\d+(?:\.\d+)?")


def parse_congestion_report(
    text_or_path: str | Path, *, min_overflow: int = 1
) -> list[CongestionHotspot]:
    """Parse a GRT-0096 congestion report into ranked congestion hotspots.

    Accepts the report text directly or a path to it. Returns the layers whose
    total overflow is ``>= min_overflow``, ranked by overflow descending (ties
    broken by usage%). The ``Total`` summary row is never returned as a hotspot
    (it is an aggregate, not a layer). A clean report (zero overflow everywhere)
    yields an empty list — the clean half of the (clean, mutant) oracle.
    """
    text = _read(text_or_path)
    hotspots: list[CongestionHotspot] = []
    for line in text.splitlines():
        m = _LAYER_ROW.match(line)
        if not m:
            continue
        layer = m.group("layer")
        if layer.lower() == "total":
            continue  # the aggregate footer row, not a layer
        overflow = int(m.group("overflow"))
        if overflow < min_overflow:
            continue
        hotspots.append(
            CongestionHotspot(
                region=layer,
                overflow=overflow,
                max_h=int(m.group("maxh")),
                max_v=int(m.group("maxv")),
                usage_pct=float(m.group("usage")),
                demand=int(m.group("demand")),
                resource=int(m.group("resource")),
            )
        )
    hotspots.sort(key=lambda h: (h.overflow, h.usage_pct or 0.0), reverse=True)
    return hotspots


def congestion_total_overflow(text_or_path: str | Path) -> Optional[int]:
    """Total GRT overflow from the report's ``Total`` footer row (None if absent)."""
    text = _read(text_or_path)
    for line in text.splitlines():
        m = _LAYER_ROW.match(line)
        if m and m.group("layer").lower() == "total":
            return int(m.group("overflow"))
    return None


def _read(text_or_path: str | Path) -> str:
    if isinstance(text_or_path, Path):
        return text_or_path.read_text()
    s = str(text_or_path)
    # Treat a short single-line string that points at an existing file as a path.
    if "\n" not in s and len(s) < 4096:
        p = Path(s)
        if p.exists():
            return p.read_text()
    return s


# A magic DRC report coordinate line, e.g. " 12.500um 30.000um 12.690um 30.200um".
_MAGIC_COORD = re.compile(
    r"^\s*(-?\d+\.?\d*)um\s+(-?\d+\.?\d*)um\s+(-?\d+\.?\d*)um\s+(-?\d+\.?\d*)um\s*$"
)
_MAGIC_RULE = re.compile(r"^-{5,}\s*$")  # the dashed separator framing each rule


def parse_magic_drc_report(text_or_path: str | Path) -> list[Violation]:
    """Parse a magic ``drc.magic.rpt`` into per-violation :class:`Violation` records.

    The magic report (``librelane/scripts/magic/drc.tcl``) is:

        <design>
        ----------------------------------------
        <rule description>
        ----------------------------------------
         <llx>um <lly>um <urx>um <ury>um      (one line per violating box)
        ----------------------------------------
        [INFO] COUNT: N

    Each coordinate line becomes one ``Violation`` (``kind="drc"``,
    ``source="magic"``, ``rule`` = the framing rule description, ``location`` =
    the box centre as ``"(x, y)"``). A clean report (``COUNT: 0``, no coordinate
    lines) yields an empty list — the clean half of the (clean, mutant) oracle.
    """
    text = _read(text_or_path)
    lines = text.splitlines()
    violations: list[Violation] = []
    current_rule: Optional[str] = None
    prev_was_sep = False
    for raw in lines:
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("[INFO]"):
            continue
        coord = _MAGIC_COORD.match(line)
        if coord:
            llx, lly, urx, ury = (float(g) for g in coord.groups())
            cx = round((llx + urx) / 2, 3)
            cy = round((lly + ury) / 2, 3)
            violations.append(
                Violation(
                    kind="drc",
                    rule=current_rule or "—",
                    count=1,
                    location=f"({cx}, {cy})",
                    source="magic",
                )
            )
            prev_was_sep = False
            continue
        if _MAGIC_RULE.match(line):
            prev_was_sep = True
            continue
        # A non-separator, non-coordinate line. The first such line (the design
        # name) precedes the first separator; subsequent ones that sit *between*
        # separators are rule descriptions. Treat any line right after a
        # separator that isn't itself a separator as the active rule.
        if prev_was_sep:
            current_rule = line.strip()
        prev_was_sep = False
    return violations


def _xy(location: Optional[str]) -> Optional[tuple[float, float]]:
    if not location:
        return None
    nums = _XY.findall(location)
    if len(nums) >= 2:
        try:
            return float(nums[0]), float(nums[1])
        except ValueError:
            return None
    return None


def _region_for(
    location: Optional[str],
    bounds: Optional[tuple[float, float, float, float]],
    grid: int,
) -> str:
    """Coarse spatial bucket for a violation location.

    With (x, y) coordinates and a die bounding box, bucket into a ``grid x grid``
    coarse grid named by compass cell (e.g. ``NW``, ``C``, ``SE`` for 3x3); fall
    back to a numeric ``(col, row)`` cell name for non-3 grids. Without coords,
    use the raw location token (or ``"—"`` when absent) so non-spatial violations
    still cluster by their reported site.
    """
    xy = _xy(location)
    if xy is None or bounds is None:
        return location.strip() if location else "—"
    x, y = xy
    minx, miny, maxx, maxy = bounds
    w = (maxx - minx) or 1.0
    h = (maxy - miny) or 1.0
    col = min(grid - 1, max(0, int((x - minx) / w * grid)))
    row = min(grid - 1, max(0, int((y - miny) / h * grid)))
    return _compass(col, row, grid)


# Compass names for a 3x3 grid (row 0 == bottom/South, row 2 == top/North).
_NS = {0: "S", 1: "", 2: "N"}
_EW = {0: "W", 1: "", 2: "E"}


def _compass(col: int, row: int, grid: int) -> str:
    if grid == 3:
        name = _NS[row] + _EW[col]
        return name or "C"
    return f"({col},{row})"


def _bounds(
    violations: Iterable[Violation],
) -> Optional[tuple[float, float, float, float]]:
    xs: list[float] = []
    ys: list[float] = []
    for v in violations:
        xy = _xy(v.location)
        if xy is not None:
            xs.append(xy[0])
            ys.append(xy[1])
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def cluster_violations(
    violations: list[Violation],
    *,
    kind: str = "drc",
    grid: int = _DRC_GRID,
) -> list[DrcCluster]:
    """Cluster signoff violations by ``(rule, region)`` → count.

    Only violations of ``kind`` (default ``"drc"``) are clustered. ``region`` is
    a coarse spatial bucket of each violation's ``location`` (a ``grid x grid``
    grid over the violations' bounding box when coordinates are present, else the
    raw location). Each :class:`Violation`'s own ``count`` is summed into its
    cluster, so a single record standing for many same-rule hits aggregates
    correctly. Returns clusters ranked by ``count`` descending (ties broken by
    rule then region for stable, snapshot-safe output). A clean violation list
    yields an empty list.
    """
    selected = [v for v in violations if v.kind == kind]
    bounds = _bounds(selected)
    acc: dict[tuple[str, str], DrcCluster] = {}
    for v in selected:
        rule = v.rule or "—"
        region = _region_for(v.location, bounds, grid)
        key = (rule, region)
        cl = acc.get(key)
        if cl is None:
            cl = DrcCluster(
                rule=rule, region=region, count=0, kind=v.kind, source=v.source
            )
            acc[key] = cl
        cl.count += max(1, v.count)
        if cl.source != v.source:
            cl.source = None  # mixed sources within a cluster → don't claim one
    clusters = list(acc.values())
    clusters.sort(key=lambda c: (-c.count, c.rule, c.region))
    return clusters
