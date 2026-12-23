"""Where the routing congestion and the DRC violations of a run are.

:func:`parse_congestion_report` ranks the layers of OpenROAD's final congestion report.
That report has one row per layer and no positions, so the layer is all it can tell.
:func:`drc_violations_from_run` reads the boxes of Magic's DRC report, and
:func:`cluster_violations` groups them by rule and place.

These functions locate problems and give no verdict. An empty list can also mean that
the check did not run; whether DRC passed is decided from the metrics of the run.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

from .models import CongestionHotspot, DrcCluster, Violation
from .runstate import step_dirs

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

# Violations are grouped in a grid of this many cells per axis over their own extent.
_DRC_GRID = 3

# "(12.5, 30.0)" or "12.5 30.0", and nothing else: a net name can hold numbers too.
_NUM = r"[-+]?\d+(?:\.\d+)?"
_XY = re.compile(rf"\(?\s*({_NUM})\s*[,\s]\s*({_NUM})\s*\)?")


def parse_congestion_report(
    text_or_path: str | Path, *, min_overflow: int = 1
) -> list[CongestionHotspot]:
    """Parse a GRT-0096 congestion report into ranked congestion hotspots.

    Accepts the report text directly or a path to it. Returns the layers whose
    total overflow is ``>= min_overflow``, ranked by overflow descending (ties
    broken by usage%). The ``Total`` summary row is never returned as a hotspot
    (it is an aggregate, not a layer).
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


def _read(text_or_path: str | Path) -> str:
    if isinstance(text_or_path, Path):
        return text_or_path.read_text(encoding="utf-8", errors="replace")
    s = str(text_or_path)
    # A single line that names an existing file is a path.
    if "\n" not in s and os.path.isfile(s):
        return Path(s).read_text(encoding="utf-8", errors="replace")
    return s


# A magic DRC report coordinate line, e.g. " 12.500um 30.000um 12.690um 30.200um".
_MAGIC_COORD = re.compile(
    r"^\s*(-?\d+(?:\.\d*)?)um\s+(-?\d+(?:\.\d*)?)um\s+(-?\d+(?:\.\d*)?)um\s+(-?\d+(?:\.\d*)?)um\s*$"
)
_MAGIC_RULE = re.compile(r"^-{5,}\s*$")  # the dashed separator framing each rule


def parse_magic_drc_report(text_or_path: str | Path) -> list[Violation]:
    """One :class:`Violation` for each box in a ``drc.magic.rpt``, with its centre in um.

    LibreLane's ``scripts/magic/drc.tcl`` writes::

        <design>
        ----------------------------------------
        <rule>
        ----------------------------------------
         <llx>um <lly>um <urx>um <ury>um      (one line per box)
        ----------------------------------------
        [INFO] COUNT: <number of boxes>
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


def drc_violations_from_run(run_dir: str | Path) -> list[Violation]:
    """The boxes in the DRC report of the run's last Magic DRC step.

    An empty list is not a pass: the step may not have run. The boxes are the same
    violations that ``magic__drc_error__count`` counts, so do not add the two.
    """
    for step in reversed(step_dirs(Path(run_dir))):
        report = step.path / "reports" / "drc.magic.rpt"
        if report.is_file():
            return parse_magic_drc_report(report)
    return []


def _xy(location: Optional[str]) -> Optional[tuple[float, float]]:
    m = _XY.fullmatch((location or "").strip())
    return (float(m.group(1)), float(m.group(2))) if m else None


def _span(name: str, values: tuple[float, ...]) -> str:
    lo, hi = min(values), max(values)
    return f"{name} {lo:g}" if lo == hi else f"{name} {lo:g} to {hi:g}"


def _cells(points: set[tuple[float, float]], grid: int
           ) -> dict[tuple[float, float], tuple[int, int]]:
    """The grid cell of each point, in a grid over the extent of all points."""
    if not points:
        return {}
    xs, ys = zip(*points)

    def cell(value: float, values: tuple[float, ...]) -> int:
        size = (max(values) - min(values)) or 1.0
        return min(grid - 1, int((value - min(values)) / size * grid))

    return {(x, y): (cell(x, xs), cell(y, ys)) for x, y in points}


def cluster_violations(
    violations: list[Violation],
    *,
    kind: str = "drc",
    grid: int = _DRC_GRID,
) -> list[DrcCluster]:
    """Group the violations of one ``kind`` by rule and place, largest group first.

    Violations with coordinates are grouped in a ``grid`` x ``grid`` raster over their
    own extent, and ``region`` gives the range of coordinates in the group. Others are
    grouped by their location text. The ``count`` of each record is summed.
    """
    selected = [v for v in violations if v.kind == kind]
    cells = _cells({xy for v in selected if (xy := _xy(v.location))}, grid)
    groups: dict[tuple, list[Violation]] = {}
    for v in selected:
        xy = _xy(v.location)
        place = cells[xy] if xy else (v.location or "").strip() or "—"
        groups.setdefault((v.rule or "—", place), []).append(v)

    clusters = []
    for (rule, place), members in groups.items():
        if isinstance(place, tuple):
            xs, ys = zip(*(_xy(v.location) for v in members))
            place = f"{_span('x', xs)}, {_span('y', ys)} um"
        sources = {v.source for v in members}
        clusters.append(DrcCluster(
            rule=rule, region=place, kind=kind,
            count=sum(max(1, v.count) for v in members),
            source=sources.pop() if len(sources) == 1 else None))
    return sorted(clusters, key=lambda c: (-c.count, c.rule, c.region))
