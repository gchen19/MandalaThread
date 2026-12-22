"""Pictures: nothing overlaps, nothing is dropped silently, nothing from a design is code."""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

import netlists as n
import pytest

from mandalathread import render
from mandalathread.netlist import load_design
from mandalathread.render_layout import Box, Line, layout
from mandalathread.render_svg import matrix_axes, picture
from mandalathread.views import _diagram_of, block_diagram
from mandalathread.views_diagram import Diagram, Edge, Shape, net_text, shorten

SVG = "{http://www.w3.org/2000/svg}"
EVIL = '"]); click n0 "javascript:alert(1)" </script><img src=x onerror=alert(2)>&#x22;\\'


def _diagram(tmp_path, data, module=None):
    d = load_design(n.write(tmp_path / "d.json", data))
    return _diagram_of(d, d.find_module(module) if module else d.main)


def _mesh(boxes: int, step: int) -> tuple[list[Box], list[Line]]:
    b = [Box(str(i), 60 + 13 * (i % 5), 30 + 11 * (i % 4)) for i in range(boxes)]
    pairs = {tuple(sorted((i, (i * step + 1) % boxes))) for i in range(boxes)}
    pairs |= {(i, i + 1) for i in range(boxes - 1)}
    return b, [Line(str(x), str(y), 1.0, 0.0, 70.0, above=14.0) for x, y in sorted(pairs)
               if x != y]


@pytest.mark.parametrize("boxes,step", [(2, 1), (7, 3), (18, 5), (30, 7)])
def test_boxes_stay_apart_and_lines_go_around(boxes, step):
    bs, ls = _mesh(boxes, step)
    width, height = layout(bs, ls)
    for i, a in enumerate(bs):
        assert 0 <= a.x and a.x + a.w <= width and 0 <= a.y and a.y + a.h <= height
        for b in bs[i + 1:]:
            assert (a.x + a.w <= b.x or b.x + b.w <= a.x
                    or a.y + a.h <= b.y or b.y + b.h <= a.y), (a.id, b.id)
    for ln in ls:
        # Horizontal runs are the long pieces; the bends are in the gaps between columns.
        for (x0, y0), (x1, y1) in zip(ln.points[1::2], ln.points[2::2]):
            for b in bs:
                if b.id not in (ln.a, ln.b):
                    crosses = min(x0, x1) < b.x + b.w and max(x0, x1) > b.x
                    assert not (crosses and b.y < y0 < b.y + b.h), (ln.a, ln.b, b.id)


def test_svg_stands_alone_and_describes_itself(tmp_path):
    svg = picture(_diagram(tmp_path, n.SOC))
    root = ET.fromstring(svg)
    assert root.find(f"{SVG}title").text == "Block diagram of soc"
    assert "2 blocks" in root.find(f"{SVG}desc").text
    assert "prefers-color-scheme:dark" in svg
    assert "http" not in svg.replace("http://www.w3.org/2000/svg", "")
    assert len(re.findall('class="mt-edge"', svg)) == 3


def test_too_many_boxes_become_a_matrix_that_says_so(tmp_path):
    d = _diagram(tmp_path, n.star(50))
    assert d.too_big
    rows, cols, left_out = matrix_axes(d)
    assert (len(rows), len(cols), left_out) == (1, 50, 0)
    assert "matrix" in picture(d)
    text, notes = render.mermaid(d)
    assert "Only the 39 widest of 50 connections" in notes[0]
    assert text.count("-->") == 39


def test_a_matrix_that_is_still_too_big_counts_what_it_drops(tmp_path):
    got = block_diagram(n.write(tmp_path / "s.json", n.star(75)), format="svg")
    assert "15 of the narrower connections did not fit" in got["notes"][0]


def _evil() -> Diagram:
    return Diagram(EVIL, "m", [Shape("a", "instance", EVIL, [EVIL], [EVIL], [EVIL], tip=EVIL),
                               Shape("b", "logic", "end")],
                   [Edge("a", "b", {EVIL: 2}, {}, EVIL)], [EVIL])


def test_names_from_a_design_cannot_leave_their_place():
    d = _evil()
    root = ET.fromstring(picture(d))
    assert {e.tag.replace(SVG, "") for e in root.iter()} <= {
        "svg", "title", "desc", "style", "rect", "g", "path", "text", "circle", "polygon"}

    text, _ = render.mermaid(d)
    body = [ln for ln in text.splitlines() if not ln.startswith("  acc")]
    assert not any(c in "".join(body[1:]).replace("<br/>", "").replace("-->", "")
                   for c in "<>\\")
    assert text.count("\n") == len(body) + 2
    for ln in body[1:]:
        assert ln.count('"') in (0, 2)

    dot, _ = render.dot(d)
    unescaped = re.sub(r"\\.", "", dot)
    assert unescaped.count('"') % 2 == 0
    assert "javascript" not in re.sub(r'"[^"]*"', "", unescaped)


@pytest.mark.parametrize("fmt", ["svg", "html", "mermaid", "dot"])
def test_characters_that_xml_and_utf8_forbid(tmp_path, fmt):
    data = {"modules": {"a\x00\x1b\ud800\u202eb\n": n.SOC["modules"]["soc"], "stage": n.STAGE}}
    out = tmp_path / "out"
    block_diagram(n.write(tmp_path / "e.json", data), format=fmt, out=out)
    text = out.read_text(encoding="utf-8")
    assert not re.search("[\x00\x1b\u202e]", text)
    if fmt == "svg":
        ET.fromstring(text)


def test_page_escapes_and_needs_nothing_from_outside(tmp_path):
    data = {"modules": dict(n.SOC["modules"])}
    data["modules"][EVIL] = data["modules"].pop("soc")
    page = block_diagram(n.write(tmp_path / "e.json", data), format="html")["content"]
    assert page.count("<script>") == 1 and "<img" not in page
    assert "default-src 'none'" in page
    assert not re.search(r'(src|href)="(?!#)', page)
    # Readable without the script: the tables are plain HTML.
    static = re.sub(r"<script>.*?</script>", "", page, flags=re.S)
    assert "<td>u_a</td><td>u_b</td>" in static
    ids = re.findall(r'\bid="([^"]+)"', page)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'href="#([^"]+)"', page)) <= set(ids)


def test_labels():
    assert shorten("a" * 50, 10) == "aaaaa…aaaa"
    assert net_text({"bus_adr": 32, "bus_dat": 32, "bus_we": 1}) == "bus_* [65]"
    assert net_text({"ack": 1}) == "ack"
    assert net_text({"unnamed": 32}) == "[32]"
