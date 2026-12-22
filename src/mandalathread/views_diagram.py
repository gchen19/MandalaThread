"""Decide what a block diagram says, before any renderer draws it.

SVG, Mermaid, DOT and the text table all start from one ``Diagram``, so they agree on
grouping, labels and what is left out. Ports that go to the same boxes are drawn as one
box. Above ``MAX_BOXES`` or ``MAX_LINES`` a drawing stops being readable, and the caller
should show the matrix instead.
"""

from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Optional

from .netlist_blocks import Bundle, Module, Node

MAX_BOXES = 40
MAX_LINES = 60
MAX_NAME = 30
MAX_LISTED = 6


def shorten(text: str, limit: int = MAX_NAME) -> str:
    """Cut the middle out of a long name: both ends tell names apart."""
    if len(text) <= limit:
        return text
    keep = limit - 1
    return text[: keep - keep // 2] + "…" + text[len(text) - keep // 2:]


def bits(n: int, what: str = "bit") -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


@dataclass
class Shape:
    id: str
    kind: str  # instance, macro, memory, register, logic, port, outside
    title: str
    lines: list[str] = field(default_factory=list)
    clocks: list[str] = field(default_factory=list)
    resets: list[str] = field(default_factory=list)
    side: str = ""  # source or sink, for ports
    module: str = ""  # the module to open for more, if there is one
    tip: str = ""


@dataclass
class Edge:
    a: str
    b: str
    ab: dict[str, int] = field(default_factory=dict)
    ba: dict[str, int] = field(default_factory=dict)
    ab_text: str = ""
    ba_text: str = ""
    control: bool = False  # only clocks or resets

    @property
    def ab_bits(self) -> int:
        return sum(self.ab.values())

    @property
    def ba_bits(self) -> int:
        return sum(self.ba.values())


@dataclass
class Diagram:
    title: str
    module: str
    shapes: list[Shape]
    edges: list[Edge]
    notes: list[str] = field(default_factory=list)
    registers: bool = False  # the inside of a module without instances
    marked: set[str] = field(default_factory=set)  # shapes to outline

    @property
    def too_big(self) -> bool:
        return len(self.shapes) > MAX_BOXES or len(self.edges) > MAX_LINES

    def shape(self, shape_id: str) -> Shape:
        return next(s for s in self.shapes if s.id == shape_id)

    def describe(self) -> str:
        """A short text alternative."""
        kinds: dict[str, int] = defaultdict(int)
        for s in self.shapes:
            kinds[s.kind] += 1
        words = {"instance": "block", "macro": "macro", "memory": "memory", "register":
                 "register group", "logic": "group of loose logic", "port": "port group",
                 "outside": "box for the rest of the design"}
        parts = []
        for k, w in words.items():
            if kinds[k]:
                plural = w[:-1] + "ies" if w.endswith("y") else (
                    "groups of loose logic" if k == "logic" else w + "s")
                parts.append(f"{kinds[k]} {w if kinds[k] == 1 else plural}")
        wide = sorted((e for e in self.edges if not e.control),
                      key=lambda e: -(e.ab_bits + e.ba_bits))[:3]
        text = f"Block diagram of {self.title}: " + ", ".join(parts) + \
            f", {bits(len(self.edges), 'connection')}."
        if wide and not self.registers:
            names = {s.id: s.title for s in self.shapes}
            text += " Widest: " + "; ".join(
                f"{names[e.a]} to {names[e.b]}, {bits(e.ab_bits + e.ba_bits, 'wire')}"
                for e in wide) + "."
        return text


def net_text(nets: dict[str, int], limit: int = 26) -> str:
    """``mem_* [71]`` for a bundle: a common prefix, or the first names, and the wires."""
    names = [n for n in nets if n and n != "unnamed"]
    total = sum(nets.values())
    if not names:
        return f"[{total}]" if "unnamed" in nets and total > 1 else ""
    if len(names) == 1:
        text = shorten(names[0], limit)
    else:
        prefix = os.path.commonprefix(names)
        cut = max(prefix.rfind("_"), prefix.rfind(".")) + 1
        if cut >= 2:
            text = shorten(prefix[:cut], limit - 1) + "*"
        else:
            first = sorted(names, key=lambda n: -nets[n])
            text = shorten(first[0], limit)
            shown = 1
            if len(text) + len(first[1]) + 2 <= limit:
                text, shown = f"{text}, {first[1]}", 2
            if len(names) > shown:
                text += f" +{len(names) - shown}"
    return text if total == 1 else f"{text} [{total}]"


def _size_lines(n: Node) -> list[str]:
    out = []
    if n.ff_bits:
        out.append(bits(n.ff_bits, "register bit"))
    if n.mem_bits:
        out.append(bits(n.mem_bits, "memory bit"))
    return out


def _shape(n: Node, widths: dict[str, int]) -> Shape:
    s = Shape(n.id, n.kind, shorten(n.label), clocks=n.clocks, resets=n.resets, tip=n.label)
    if n.kind in ("instance", "macro"):
        if n.module_label and n.module_label != n.label:
            s.lines.append(shorten(n.module_label))
        s.lines += ["macro"] if n.kind == "macro" else _size_lines(n)
        s.module = n.module
        s.tip = f"{'.'.join(n.path) or n.label} ({n.module_label or 'block'})"
    elif n.kind == "memory":
        s.lines = [bits(n.mem_bits, "memory bit")]
    elif n.kind == "logic":
        s.lines = [bits(n.cells, "cell")] + _size_lines(n)
        s.tip = "Logic in this module that drives " + ", ".join(n.members or ["?"])
    elif n.kind == "register":
        s.lines = [bits(n.ff_bits)]
        if len(n.members) > 1:
            s.lines += [shorten(m) for m in n.members[:MAX_LISTED]]
            if len(n.members) > MAX_LISTED:
                s.lines.append(f"+{len(n.members) - MAX_LISTED} more")
            s.tip = "Registers: " + ", ".join(n.members)
    elif n.kind == "port":
        s.side = {"input": "source", "output": "sink"}.get(n.direction, "")
        s.lines = [_port_text(m, widths) for m in n.members] if len(n.members) > 1 else []
        if len(n.members) == 1:
            s.title = shorten(_port_text(n.label, widths))
        else:
            what = {"input": "inputs", "output": "outputs"}.get(n.direction, "ports")
            s.title = f"{len(n.members)} {what}"
            s.lines = [shorten(x) for x in s.lines]
            if len(s.lines) > MAX_LISTED:
                s.lines = s.lines[:MAX_LISTED - 1] + [f"+{len(n.members) - MAX_LISTED + 1} more"]
        s.tip = f"{n.direction}: " + ", ".join(n.members)
    return s


def _port_text(name: str, widths: dict[str, int]) -> str:
    w = widths.get(name, 1)
    return name if w == 1 else f"{name} [{w}]"


def _group_ports(nodes: list[Node], bundles: list[Bundle]) -> tuple[list[Node], list[Bundle]]:
    """One box for all ports of one direction that connect to the same boxes."""
    by_id = {n.id: n for n in nodes}
    peers: dict[str, set[str]] = defaultdict(set)
    for b in bundles:
        peers[b.a].add(b.b)
        peers[b.b].add(b.a)
    groups: dict[tuple, list[str]] = defaultdict(list)
    for n in nodes:
        if n.kind == "port" and not any(by_id[p].kind == "port" for p in peers[n.id]):
            groups[(n.direction, tuple(sorted(peers[n.id])))].append(n.id)
    into: dict[str, str] = {}
    extra: dict[str, Node] = {}
    for ids in groups.values():
        if len(ids) < 2:
            continue
        first = by_id[ids[0]]
        node = replace(first, id="ports:" + first.label,
                       members=[by_id[i].label for i in ids])
        extra[ids[0]] = node
        into.update(dict.fromkeys(ids, node.id))
    if not into:
        return nodes, bundles
    out_nodes = [extra.get(n.id, n) for n in nodes if n.id not in into or n.id in extra]
    merged: dict[tuple[str, str], Bundle] = {}
    for b in bundles:
        a, z = into.get(b.a, b.a), into.get(b.b, b.b)
        ab, ba = b.ab, b.ba
        if (z, a) in merged:
            a, z, ab, ba = z, a, ba, ab
        m = merged.setdefault((a, z), Bundle(a, z))
        for mine, theirs in ((m.ab, ab), (m.ba, ba)):
            for k, v in theirs.items():
                mine[k] = mine.get(k, 0) + v
    return out_nodes, list(merged.values())


def make_diagram(mod: Module, notes: Optional[list[str]] = None) -> Diagram:
    """The diagram of one module, with labels, grouped ports and notes."""
    nodes, bundles = _group_ports(mod.nodes, mod.bundles)
    linked = {b.a for b in bundles} | {b.b for b in bundles}
    # A port that only carries a clock or reset is named by the badges.
    nodes = [n for n in nodes if n.kind != "port" or n.id in linked]
    widths = {p.name: p.width for p in mod.ports}
    shapes = [_shape(n, widths) for n in nodes]
    ports = {n.id for n in nodes if n.kind == "port"}
    registers = mod.leaf
    edges = []
    for b in bundles:
        e = Edge(b.a, b.b, dict(b.ab), dict(b.ba))
        nets = {*b.ab, *b.ba}
        e.control = nets <= set(mod.control) and nets != {""}
        if registers:
            pass  # the line means "feeds"; there is no single net to name
        else:
            port = next((n for n in nodes if n.id in (b.a, b.b) and n.id in ports), None)
            for side, nets_ in (("ab_text", b.ab), ("ba_text", b.ba)):
                # The port box already names the net; say how many wires if not all.
                if port and set(nets_) <= set(port.members):
                    n = sum(nets_.values())
                    whole = sum(widths.get(m, 1) for m in port.members)
                    text = "" if n in (0, whole) else f"[{n} of {whole}]"
                else:
                    text = net_text(nets_)
                setattr(e, side, text)
        edges.append(e)
    out = list(notes or [])
    used = {c: role for c, role in mod.control.items()}
    if used:
        clocks = [c for c, r in used.items() if r == "clock"]
        resets = [c for c, r in used.items() if r == "reset"]
        said = []
        if clocks:
            said.append("clocks (" + ", ".join(map(shorten, clocks[:6]))
                        + (f" +{len(clocks) - 6}" if len(clocks) > 6 else "") + ")")
        if resets:
            said.append("resets (" + ", ".join(map(shorten, resets[:6]))
                        + (f" +{len(resets) - 6}" if len(resets) > 6 else "") + ")")
        out.append("Badges, not lines, show " + " and ".join(said) + ".")
    if registers:
        out.append("An arrow means that a register or port feeds the next one, directly or "
                   "through logic. A register that only feeds itself has no arrow for it.")
    out += mod.notes
    unused = [p.name for p in mod.ports if p.name not in {
        m for n in nodes if n.kind == "port" for m in n.members} and p.name not in mod.control]
    if unused and (nodes or bundles):
        out.append("Ports without a data connection here (unused, tied to a constant, or "
                   "clock and reset only): " + ", ".join(map(shorten, unused[:10]))
                   + (f" +{len(unused) - 10} more" if len(unused) > 10 else "") + ".")
    return Diagram(mod.label, mod.key, shapes, edges, out, registers)


def trimmed(d: Diagram, boxes: int = MAX_BOXES, lines: int = MAX_LINES) -> Diagram:
    """The widest connections of a diagram that is too big to draw, for formats that have
    no matrix. The first note says what was left out."""
    order = sorted(d.edges, key=lambda e: (e.control, -(e.ab_bits + e.ba_bits)))
    keep: list[Edge] = []
    ids: dict[str, None] = {}
    for e in order:
        new = [i for i in (e.a, e.b) if i not in ids]
        if len(keep) < lines and len(ids) + len(new) <= boxes:
            keep.append(e)
            ids.update(dict.fromkeys(new))
    note = (f"Only the {len(keep)} widest of {len(d.edges)} connections and {len(ids)} of "
            f"{len(d.shapes)} boxes are drawn. The HTML output shows more.")
    return replace(d, shapes=[s for s in d.shapes if s.id in ids], edges=keep,
                   notes=[note, *d.notes])
