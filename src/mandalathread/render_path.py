"""Pictures of one timing path: a time chart along the blocks, and a map of the die.

Both read the result of ``views_path.explain_path``. The chart has one row per cell and a
heading per stretch of the path that stays in one block. Its horizontal axis is the clock
cycle, so a late path visibly runs past the line where the data had to be there.
"""

from __future__ import annotations

from typing import Any, Optional

from .render_svg import _n, document, escape, text, text_width
from .views_diagram import shorten
from .views_path import library_name

MAX_ROWS = 60
ROW, HEAD = 18.0, 24.0
CHART = 460.0


def _ticks(lo: float, hi: float) -> list[float]:
    span = max(hi - lo, 1e-6)
    step = 1e-3
    while span / step > 8:
        step *= 2 if str(f"{step:e}")[0] in "15" else 2.5
    first = int(lo / step)
    return [round(i * step, 6) for i in range(first, int(hi / step) + 2)
            if lo - 1e-9 <= i * step <= hi + 1e-9]


def path_rows(x: dict[str, Any]) -> tuple[list[dict[str, Any]], Optional[str]]:
    """Rows of the chart and a note about what they leave out."""
    rows: list[dict[str, Any]] = []
    i, at = 0, x["launch_ns"] or 0.0
    for leg in x["route"]:
        n = leg["stages"]
        rows.append({"head": leg["block"], "from": at, "to": x["stages"][i + n - 1]["at_ns"],
                     "ns": leg["ns"], "cells": leg["cells"]})
        for s in x["stages"][i:i + n]:
            rows.append({"stage": s, "to": s["at_ns"], "ns": s["delay_ns"] + s["wire_ns"]})
        i, at = i + n, rows[-1]["to"]
    if len(rows) <= MAX_ROWS:
        return rows, None
    heads = [r for r in rows if "head" in r]
    if len(heads) > MAX_ROWS:
        longest = sorted(heads, key=lambda r: -r["ns"])[:MAX_ROWS]
        heads = [r for r in heads if any(r is k for k in longest)]
        return heads, (f"The chart shows the {MAX_ROWS} longest of {len(x['route'])} stretches. "
                       "The JSON output lists every cell.")
    return heads, (f"The chart shows the {len(heads)} stretches of the path, not its "
                   f"{sum(1 for s in x['stages'] if s.get('type'))} cells. The JSON output lists every cell.")


def path_svg(x: dict[str, Any], ident: str = "mt-path", style: bool = True) -> str:
    """Time along the path, cell by cell, against the time the data was required."""
    rows, _ = path_rows(x)
    names, kinds = [], []
    for r in rows:
        if "head" in r:
            names.append(shorten(r["head"], 44))
        else:
            s = r["stage"]
            kind = library_name(s.get("type", "")) or "input"
            names.append(shorten(s["cell"], 24))
            kinds.append(shorten(kind, 20) + (", inserted" if s.get("inserted") else ""))
    cells = [n for n, r in zip(names, rows) if "stage" in r]
    kind_x = 32 + max(map(text_width, cells), default=0)
    left = 34 + max([text_width(n, 13) for n, r in zip(names, rows) if "head" in r]
                    + [kind_x - 22 + text_width(k) for k in kinds])
    lo = min(0.0, x["launch_ns"] or 0.0)
    req, arr = x["required_ns"], x["arrival_ns"]
    hi = max(v for v in (req, arr, rows[-1]["to"]) if v is not None) * 1.02 or 1.0

    def px(t: float) -> float:
        return left + (t - lo) / (hi - lo) * CHART

    top = 62.0
    height = top + sum(HEAD if "head" in r else ROW for r in rows) + 34
    width = left + CHART + 110
    bottom = height - 26
    body = []
    if cells:
        body += ['<rect class="mt-bar" x="12" y="10" width="12" height="10" rx="2"/>',
                 text(30, 19, "in cells"),
                 '<rect class="mt-wire" x="102" y="10" width="12" height="10" rx="2"/>',
                 text(120, 19, "on wires")]
    for t in _ticks(lo, hi):
        body.append(f'<path class="mt-grid" stroke-opacity=".25" d="M{_n(px(t))} {_n(top - 6)}'
                    f'V{_n(bottom)}"/>')
        body.append(text(px(t), bottom + 16, f"{t:g}", "mt-d", "middle"))
    body.append(text(px(hi) + 14, bottom + 16, "ns", "mt-d"))
    y, kind = top, iter(kinds)
    for name, r in zip(names, rows):
        if "head" in r:
            x0, x1 = px(r["from"]), px(r["to"])
            body.append(f"<g><title>{escape(r['head'])}: {r['ns']:g} ns, {r['cells']} cells"
                        f'</title><rect class="mt-band" x="6" y="{_n(y + 2)}" '
                        f'width="{_n(width - 12)}" height="{_n(HEAD - 4)}" rx="4"/>'
                        f'<path class="mt-w" stroke-width="{3 if cells else 9}" d="M{_n(x0)} '
                        f'{_n(y + HEAD / 2)}H{_n(max(x1, x0 + 1))}"/>'
                        + text(12, y + 16.5, name, "mt-t mt-big")
                        + text(width - 14, y + 16, f"{r['ns']:.3f}", "mt-t", "end") + "</g>")
            y += HEAD
            continue
        s = r["stage"]
        x2 = px(s["at_ns"])
        x1 = px(s["at_ns"] - s["delay_ns"])
        x0 = px(s["at_ns"] - s["delay_ns"] - s["wire_ns"])
        tip = (f"{s['cell']} ({s.get('type') or 'input'}), drives {s.get('net', '?')}"
               + (f", fanout {s['fanout']}" if s.get("fanout") else "")
               + f": {s['delay_ns']:g} ns in the cell, {s['wire_ns']:g} ns on the wire before "
               f"it. Block: {where(s)}")
        bars = ""
        if x1 - x0 >= 0.4:
            bars += (f'<rect class="mt-wire" x="{_n(x0)}" y="{_n(y + 4)}" '
                     f'width="{_n(max(x1 - x0 - 1, .8))}" height="10" rx="1"/>')
        if x2 - x1 >= 0.05:
            bars += (f'<rect class="mt-bar" x="{_n(x1)}" y="{_n(y + 4)}" '
                     f'width="{_n(max(x2 - x1, 1))}" height="10" rx="2"/>')
        body.append(f"<g><title>{escape(tip)}</title>"
                    f'<rect class="mt-bg" fill-opacity="0" x="6" y="{_n(y)}" '
                    f'width="{_n(width - 12)}" height="{_n(ROW)}"/>'
                    + text(22, y + 13, name) + text(kind_x, y + 13, next(kind), "mt-d")
                    + bars
                    + text(width - 14, y + 13, f"{r['ns']:.3f}", "mt-d", "end") + "</g>")
        y += ROW
    for value, word, cls in ((req, "required", "mt-badl"), (arr, "arrives", "mt-w")):
        if value is None:
            continue
        cx = px(value)
        dash = "" if word == "required" else ' stroke-dasharray="3 3"'
        body.append(f'<path class="{cls}" stroke-width="1.6"{dash} d="M{_n(cx)} {_n(top - 8)}'
                    f'V{_n(bottom)}"/>')
        # The two labels stand on opposite sides of their lines, so they never collide.
        other = arr if word == "required" else req
        side = other is not None and (value < other or value == other and word == "required")
        body.append(text(cx + (-5 if side else 5), top - 14, f"{word} {value:g}",
                         "mt-t", "end" if side else "start"))
    return document(width, height, body, "Timing path along the blocks", x["summary"], ident,
                    False, style)


def where(s: dict[str, Any]) -> str:
    """The block of a stage and how sure that is."""
    if s["basis"] == "port":
        return "outside the design"
    if s.get("block") is None:
        around = [b or "top module" for b in s.get("between", [])]
        if not around:
            return "unknown"
        return "unknown, one of " + ", ".join(around[:6]) + (
            f" +{len(around) - 6}" if len(around) > 6 else "")
    name = s["block"] or "top module"
    return {"likely": f"likely {name}",
            "buffer": f"{name} (inserted, repeats a signal of it)"}.get(s["basis"], name)


def die_svg(x: dict[str, Any], ident: str = "mt-die", style: bool = True) -> Optional[str]:
    """Where the cells of the path are on the die. None without placement."""
    die = x.get("die_um")
    spots = [(s["x_um"], s["y_um"], s) for s in x["stages"] if "x_um" in s]
    if not die or len(spots) < 2:
        return None
    end = x["end"]
    if "x_um" in end:
        spots.append((end["x_um"], end["y_um"], {"cell": end["cell"], "type": "end"}))
    w, h = die[2] - die[0], die[3] - die[1]
    if w <= 0 or h <= 0:
        return None
    scale = min(420 / w, 420 / h)
    ox, oy = 14.0, 34.0

    def at(a: float, b: float) -> tuple[float, float]:
        return ox + (a - die[0]) * scale, oy + (die[3] - b) * scale

    pts = [(*at(a, b), s) for a, b, s in spots]
    body = [f'<rect class="mt-logic" x="{_n(ox)}" y="{_n(oy)}" width="{_n(w * scale)}" '
            f'height="{_n(h * scale)}"/>',
            text(ox, 20, f"die {w:g} x {h:g} um"),
            '<path class="mt-w" stroke-width="1.6" d="M'
            + "L".join(f"{_n(a)} {_n(b)}" for a, b, _ in pts) + '"/>']
    for a, b, s in pts[1:-1]:
        cls = "mt-wire" if s.get("inserted") else "mt-bar"
        body.append(f'<circle class="{cls}" cx="{_n(a)}" cy="{_n(b)}" r="4"><title>'
                    f'{escape(s["cell"])} {escape(library_name(s.get("type", "")))}'
                    "</title></circle>")
    taken: list[tuple[float, float]] = []
    for (a, b, s), word in ((pts[0], "start"), (pts[-1], "end")):
        body.append(f'<rect class="mt-bad" x="{_n(a - 5)}" y="{_n(b - 5)}" width="10" '
                    f'height="10" rx="2"><title>{word}: {escape(s["cell"])}</title></rect>')
        left = a > ox + w * scale - 60
        ty = b + 4
        if taken and abs(taken[0][1] - ty) < 14 and abs(taken[0][0] - a) < 70:
            ty += 15 if ty >= taken[0][1] else -15
        taken.append((a, ty))
        body.append(text(a + (-10 if left else 10), ty, word, "mt-t mt-big mt-halo",
                         "end" if left else "start"))
    y = oy + h * scale + 18
    body += [f'<circle class="mt-bar" cx="{_n(ox + 5)}" cy="{_n(y - 4)}" r="4"/>',
             text(ox + 14, y, "logic"),
             f'<circle class="mt-wire" cx="{_n(ox + 65)}" cy="{_n(y - 4)}" r="4"/>',
             text(ox + 74, y, "inserted cell")]
    dist = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(spots, spots[1:]))
    desc = (f"Positions of {len(spots)} cells of the path on a die of {w:g} by {h:g} um. "
            f"Hop by hop the path is {dist:.0f} um long.")
    return document(max(w * scale + 28, 220), y + 12, body, "Path on the die", desc, ident,
                    False, style)
