"""SVG pictures: block diagram, connection matrix, timing path strip and die map.

Every picture stands alone (its style is inside, colours follow the reader's light or
dark setting) and has a title and a text description. Text is monospaced because names
from the design are code, and because its width is then known without font files.
"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Callable, Iterable, Optional

from .render_layout import Box, Line, layout
from .views_diagram import Diagram, Shape, shorten

FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono',monospace"
BIG, SMALL = 13.0, 11.0  # font sizes
CHAR = 0.605  # advance of a monospaced glyph, in em
PILL_H = 16.0

_LIGHT = {
    "bg": "#ffffff", "text": "#1a2230", "dim": "#4d596b", "line": "#66738a",
    "box": "#eef3fb", "box-l": "#52688f", "port": "#e8f5ec", "port-l": "#3d7a53",
    "mem": "#fdf3df", "mem-l": "#94681a", "logic": "#f6f6f7", "logic-l": "#71777f",
    "clk": "#d9e8fa", "clk-t": "#17477c", "rst": "#fae0d3", "rst-t": "#83300d",
    "bad": "#b3261e", "bar": "#4f78c4", "wire": "#b9770f",
}
_DARK = {
    "bg": "#14181f", "text": "#e8ecf3", "dim": "#aab4c3", "line": "#8d9ab0",
    "box": "#1f2a3c", "box-l": "#7f9acb", "port": "#1b3024", "port-l": "#6fb48a",
    "mem": "#35290f", "mem-l": "#d1a04a", "logic": "#22252b", "logic-l": "#8d949e",
    "clk": "#173a5e", "clk-t": "#b5d6f8", "rst": "#54240f", "rst-t": "#ffc9b0",
    "bad": "#ff8a80", "bar": "#5f8ae0", "wire": "#c08a2c",
}


def _rules(c: dict[str, str]) -> str:
    return (
        f".mt-bg{{fill:{c['bg']}}}.mt-t{{fill:{c['text']}}}.mt-d{{fill:{c['dim']}}}"
        f".mt-instance,.mt-register,.mt-macro{{fill:{c['box']};stroke:{c['box-l']}}}"
        f".mt-port{{fill:{c['port']};stroke:{c['port-l']}}}"
        f".mt-memory{{fill:{c['mem']};stroke:{c['mem-l']}}}"
        f".mt-logic,.mt-outside{{fill:{c['logic']};stroke:{c['logic-l']}}}"
        f".mt-band{{fill:{c['logic']}}}"
        f".mt-w{{stroke:{c['line']}}}.mt-a{{fill:{c['line']}}}"
        f".mt-wc{{stroke:{c['clk-t']}}}.mt-ac{{fill:{c['clk-t']}}}"
        f".mt-clk{{fill:{c['clk']}}}.mt-clkt{{fill:{c['clk-t']}}}"
        f".mt-rst{{fill:{c['rst']}}}.mt-rstt{{fill:{c['rst-t']}}}"
        f".mt-on .mt-shape{{stroke:{c['bad']}}}"
        f".mt-bad{{fill:{c['bad']}}}.mt-badl{{stroke:{c['bad']}}}"
        f".mt-bar{{fill:{c['bar']}}}.mt-wire{{fill:{c['wire']}}}"
        f".mt-halo{{paint-order:stroke;stroke:{c['logic']};stroke-width:4px}}"
        f".mt-cell{{fill:{c['bar']}}}.mt-grid{{stroke:{c['logic-l']}}}")


STYLE = (
    f".mt text{{font-family:{FONT};font-size:{SMALL:g}px}}.mt .mt-big{{font-size:{BIG:g}px;"
    "font-weight:600}.mt-w,.mt-wc,.mt-badl{fill:none}.mt-logic,.mt-outside{stroke-dasharray:"
    "5 3}.mt-wc{stroke-dasharray:4 3}.mt-macro{stroke-width:2.5}.mt a{cursor:pointer}"
    ".mt .mt-on .mt-shape{stroke-width:3}.mt a:focus-visible .mt-shape,.mt a:hover .mt-shape{stroke-width:3}"
    + _rules(_LIGHT)
    + "@media (prefers-color-scheme:dark){" + _rules(_DARK) + "}")


_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff\ufffe\uffff]")


def printable(name: str) -> str:
    """Without characters that XML forbids, that drive a terminal or that reorder text."""
    return _CONTROL.sub("?", name)


def escape(name: str, quote: bool = True) -> str:
    """For the text or an attribute of SVG and HTML."""
    return html.escape(printable(name), quote)


def text_width(text: str, size: float = SMALL) -> float:
    wide = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    return wide * size * CHAR


def _n(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def text(x: float, y: float, s: str, cls: str = "mt-t", anchor: str = "start") -> str:
    a = "" if anchor == "start" else f' text-anchor="{anchor}"'
    return f'<text x="{_n(x)}" y="{_n(y)}" class="{cls}"{a}>{escape(s)}</text>'


def document(width: float, height: float, body: Iterable[str], title: str, desc: str,
             ident: str = "mt", links: bool = False, style: bool = True) -> str:
    """Wrap a picture. ``style=False`` is for a page that carries ``STYLE`` itself."""
    # With links inside, role=img would hide them from screen readers.
    role = "group" if links else "img"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="mt" width="{_n(width)}" '
        f'height="{_n(height)}" viewBox="0 0 {_n(width)} {_n(height)}" role="{role}" '
        f'aria-labelledby="{ident}-t {ident}-d"><title id="{ident}-t">{escape(title)}</title>'
        f'<desc id="{ident}-d">{escape(desc)}</desc>'
        + (f"<style>{STYLE}</style>" if style else "")
        + f'<rect class="mt-bg" width="{_n(width)}" height="{_n(height)}"/>'
        + "\n".join(body) + "</svg>")


# --- block diagram ----------------------------------------------------------------------


def _pills(s: Shape) -> list[tuple[str, str]]:
    out = [("clk", c) for c in s.clocks] + [("rst", r) for r in s.resets]
    if len(out) > 3:
        out = out[:2] + [("", f"+{len(out) - 2}")]
    return [(k, shorten(v, 18)) for k, v in out]


def _pill_width(label: str) -> float:
    return text_width(label) + 20


def _measure(s: Shape) -> tuple[float, float]:
    pills = _pills(s)
    w = max([text_width(s.title, BIG)] + [text_width(x) for x in s.lines]
            + [sum(_pill_width(v) + 4 for _, v in pills)]) + 20
    h = 12 + BIG + 14 * len(s.lines) + (PILL_H + 6 if pills else 0)
    return max(w, 56.0), h + (12 if s.kind == "memory" else 0)


def _outline(s: Shape, b: Box) -> str:
    x, y, w, h = b.x, b.y, b.w, b.h
    cls = f'class="mt-shape mt-{s.kind}"'
    if s.kind == "port":
        tip = 9.0
        if s.side == "":
            pts = [(x, y + h / 2), (x + tip, y), (x + w - tip, y), (x + w, y + h / 2),
                   (x + w - tip, y + h), (x + tip, y + h)]
        else:
            pts = [(x, y), (x + w - tip, y), (x + w, y + h / 2), (x + w - tip, y + h), (x, y + h)]
        return f'<polygon {cls} points="' + " ".join(f"{_n(a)},{_n(c)}" for a, c in pts) + '"/>'
    if s.kind == "memory":
        r = 5.0
        return (f'<path {cls} d="M{_n(x)} {_n(y + r)}a{_n(w / 2)} {r} 0 0 1 {_n(w)} 0v'
                f'{_n(h - 2 * r)}a{_n(w / 2)} {r} 0 0 1 {_n(-w)} 0z"/>'
                f'<path class="mt-memory" fill-opacity="0" d="M{_n(x)} {_n(y + r)}a{_n(w / 2)} '
                f'{r} 0 0 0 {_n(w)} 0"/>')
    radius = 0 if s.kind == "macro" else 6
    return (f'<rect {cls} x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" '
            f'rx="{radius}"/>')


def _draw_box(s: Shape, b: Box, href: Optional[str], ident: str, marked: bool) -> str:
    pills = _pills(s)
    content = 12 + BIG + 14 * len(s.lines) + (PILL_H + 6 if pills else 0)
    y = b.y + (b.h - content) / 2 + 4 + BIG
    cx = b.x + b.w / 2
    if s.kind == "memory":
        y += 5  # below the lid
    out = [f"<title>{escape(s.tip or s.title)}</title>", _outline(s, b),
           text(cx, y - 1, s.title, "mt-t mt-big", "middle")]
    for ln in s.lines:
        y += 14
        out.append(text(cx, y, ln, "mt-d", "middle"))
    if pills:
        x = cx - (sum(_pill_width(v) + 4 for _, v in pills) - 4) / 2
        y += 6
        for kind, label in pills:
            w = _pill_width(label)
            cls = kind or "clk"
            out.append(f'<rect class="mt-{cls}" x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" '
                       f'height="{_n(PILL_H)}" rx="8"/>')
            # A triangle is the usual sign of a clock pin, a circle of a reset.
            if kind == "clk":
                out.append(f'<path class="mt-clkt" d="M{_n(x + 6)} {_n(y + 4.5)}l6 3.5l-6 3.5z"/>')
            elif kind == "rst":
                out.append(f'<circle class="mt-rstt" cx="{_n(x + 9)}" cy="{_n(y + 8)}" r="3"/>')
            out.append(text(x + (15 if kind else 8), y + 11.8, label, f"mt-{cls}t"))
            x += w + 4
    inner = "".join(out)
    if href:
        inner = f'<a href="{escape(href, quote=True)}">{inner}</a>'
    on = " mt-on" if marked else ""
    return f'<g class="mt-node{on}" data-n="{ident}">{inner}</g>'


def _arrow(x: float, y: float, right: bool, cls: str, size: float) -> str:
    d = -size if right else size
    return (f'<path class="{cls}" d="M{_n(x)} {_n(y)}l{_n(d)} {_n(-size * .55)}v'
            f'{_n(size * 1.1)}z"/>')


def _stroke(wires: int) -> float:
    for limit, width in ((1, 1.2), (8, 1.9), (32, 2.8)):
        if wires <= limit:
            return width
    return 3.8


def block_svg(d: Diagram, ident: str = "mt", href: Optional[Callable[[str], Optional[str]]] = None,
              style: bool = True) -> str:
    """The block diagram. ``href(module key)`` makes a box a link."""
    boxes, by_id = [], {}
    for s in d.shapes:
        w, h = _measure(s)
        by_id[s.id] = Box(s.id, w, h, s.side)
        boxes.append(by_id[s.id])
    lines = []
    for e in d.edges:
        soft = 0.05 if e.control else 1.0
        up = [t for t in (e.ab_text, e.ba_text) if t]
        lines.append(Line(e.a, e.b, soft * e.ab_bits, soft * e.ba_bits,
                          max((text_width(t) + 16 for t in up), default=0.0),
                          trunk=d.registers and not e.ba))
    for e, ln in zip(d.edges, lines):
        # Which text goes above depends on the drawing direction, so reserve for both.
        ln.above = 14.0 if e.ab_text or e.ba_text else 0.0
        ln.below = 14.0 if e.ab_text and e.ba_text else 0.0
    width, height = layout(boxes, lines)
    num = {s.id: f"n{i}" for i, s in enumerate(d.shapes)}
    body = []
    for e, ln in zip(d.edges, lines):
        p = ln.points
        path = f"M{_n(p[0][0])} {_n(p[0][1])}"
        size = 7.0 + _stroke(e.ab_bits + e.ba_bits)
        to_right = bool(e.ba if ln.flipped else e.ab)
        to_left = bool(e.ab if ln.flipped else e.ba)
        ends = list(p)
        if to_left:
            ends[0] = (p[0][0] + size - 1, p[0][1])
            path = f"M{_n(ends[0][0])} {_n(ends[0][1])}"
        if to_right:
            ends[-1] = (p[-1][0] - size + 1, p[-1][1])
        for i in range(0, len(ends) - 1, 2):
            (x0, y0), (x1, y1) = ends[i], ends[i + 1]
            m = (x1 - x0) / 2
            path += (f"C{_n(x0 + m)} {_n(y0)} {_n(x1 - m)} {_n(y1)} {_n(x1)} {_n(y1)}")
            if i + 2 < len(ends):
                path += f"H{_n(ends[i + 2][0])}"
        wire, head = ("mt-wc", "mt-ac") if e.control else ("mt-w", "mt-a")
        wires = 1 if d.registers else e.ab_bits + e.ba_bits
        parts = [f'<path class="{wire}" stroke-width="{_stroke(wires)}" d="{path}"/>']
        if to_right:
            parts.append(_arrow(p[-1][0], p[-1][1], True, head, size))
        if to_left:
            parts.append(_arrow(p[0][0], p[0][1], False, head, size))
        right, left = (e.ba_text, e.ab_text) if ln.flipped else (e.ab_text, e.ba_text)
        if right and left:
            parts.append(text(ln.label_x, ln.label_y - 5, f"{right} →", "mt-t", "middle"))
            parts.append(text(ln.label_x, ln.label_y + 12, f"← {left}", "mt-t", "middle"))
        elif right or left:
            parts.append(text(ln.label_x, ln.label_y - 5, right or left, "mt-t", "middle"))
        tip = _edge_tip(d, e)
        body.append(f'<g class="mt-edge" data-a="{num[e.a]}" data-b="{num[e.b]}">'
                    f"<title>{escape(tip)}</title>{''.join(parts)}</g>")
    linked = False
    for s in d.shapes:
        link = href(s.module) if href and s.module else None
        linked |= bool(link)
        body.append(_draw_box(s, by_id[s.id], link, num[s.id], s.id in d.marked))
    return document(width, height, body, f"Block diagram of {d.title}", d.describe(), ident,
                    linked, style)


def _edge_tip(d: Diagram, e: Any) -> str:
    a, b = d.shape(e.a).title, d.shape(e.b).title
    out = []
    for x, y, nets in ((a, b, e.ab), (b, a, e.ba)):
        if nets:
            names = [f"{k} [{v}]" if v > 1 else k for k, v in nets.items() if k]
            more = f" +{len(names) - 12} more" if len(names) > 12 else ""
            out.append(f"{x} → {y}" + (": " + ", ".join(names[:12]) + more if names else ""))
    return "; ".join(out)


# --- connection matrix --------------------------------------------------------------------

MAX_MATRIX = 60


def matrix_axes(d: Diagram) -> tuple[list[Shape], list[Shape], int]:
    """Who drives something, who is driven, and how many connections did not fit. A box
    that only drives needs no column, which keeps the matrix small."""
    pairs = [(n, a, b) for e in d.edges
             for a, b, n in ((e.a, e.b, e.ab_bits), (e.b, e.a, e.ba_bits)) if n]
    rows: set[str] = set()
    cols: set[str] = set()
    left_out = 0
    for _, a, b in sorted(pairs, key=lambda p: -p[0]):
        if len(rows | {a}) <= MAX_MATRIX and len(cols | {b}) <= MAX_MATRIX:
            rows.add(a)
            cols.add(b)
        else:
            left_out += 1
    kinds = ["port", "instance", "macro", "register", "memory", "logic", "outside"]
    order = sorted(d.shapes, key=lambda s: kinds.index(s.kind) if s.side != "sink" else 9)
    return [s for s in order if s.id in rows], [s for s in order if s.id in cols], left_out


def matrix_note(d: Diagram) -> str:
    left_out = matrix_axes(d)[2]
    text = (f"Drawn as a matrix: {len(d.shapes)} boxes and {len(d.edges)} connections are too "
            "many for a readable block diagram.")
    return text + (f" {left_out} of the narrower connections did not fit and are left out."
                   if left_out else "")


def matrix_svg(d: Diagram, ident: str = "mt", style: bool = True) -> str:
    """Who drives whom: rows drive columns, and the number is how many wires."""
    rows, cols, _ = matrix_axes(d)
    names, heads = ([shorten(s.title, 28) for s in x] for x in (rows, cols))
    side = max([text_width(n) for n in names], default=0) + 24
    slant = max([text_width(n) for n in heads], default=0) * 0.72  # leaning column names
    cell = 26.0
    top = slant + 34
    right, bottom = side + len(cols) * cell, top + len(rows) * cell
    body = []
    for i in range(len(rows) + 1):
        body.append(f'<path class="mt-grid" stroke-opacity=".28" d="M{_n(side)} '
                    f'{_n(top + i * cell)}H{_n(right)}"/>')
    for i in range(len(cols) + 1):
        body.append(f'<path class="mt-grid" stroke-opacity=".28" d="M{_n(side + i * cell)} '
                    f'{_n(top)}V{_n(bottom)}"/>')
    for i, name in enumerate(names):
        body.append(text(side - 8, top + i * cell + cell / 2 + 4, name, "mt-t", "end"))
    for i, name in enumerate(heads):
        cx, cy = side + i * cell + cell / 2 + 3, top - 8
        body.append(f'<text x="{_n(cx)}" y="{_n(cy)}" class="mt-t" '
                    f'transform="rotate(-46 {_n(cx)} {_n(cy)})">{escape(name)}</text>')
    body.append(text(side - 8, top - 10, "drives →", "mt-d", "end"))
    row_at = {s.id: i for i, s in enumerate(rows)}
    col_at = {s.id: i for i, s in enumerate(cols)}
    for e in d.edges:
        for src, dst, k in ((e.a, e.b, e.ab_bits), (e.b, e.a, e.ba_bits)):
            if not k or src not in row_at or dst not in col_at:
                continue
            x, y = side + col_at[dst] * cell, top + row_at[src] * cell
            shade = 0.22 if k == 1 else 0.38 if k <= 8 else 0.52 if k <= 32 else 0.66
            label = "•" if d.registers else (str(k) if k < 1000 else f"{k // 1000}k")
            body.append(
                f'<g><title>{escape(_edge_tip(d, e))}</title><rect class="mt-cell" fill-opacity='
                f'"{shade}" x="{_n(x + 1)}" y="{_n(y + 1)}" width="{cell - 2}" height="{cell - 2}"'
                f'/>{text(x + cell / 2, y + cell / 2 + 4, label, "mt-t", "middle")}</g>')
    desc = f"{d.describe()} {matrix_note(d)} The box in a row drives the box in a column."
    return document(max(right + slant, side + 60) + 10, bottom + 14, body,
                    f"Connection matrix of {d.title}", desc, ident, False, style)


def picture(d: Diagram, ident: str = "mt", href: Any = None, style: bool = True) -> str:
    """The diagram, or the matrix when there is too much to draw."""
    return matrix_svg(d, ident, style) if d.too_big else block_svg(d, ident, href, style)
