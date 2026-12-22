"""Clock and reset domains, traced from the pins of the registers.

Nothing here goes by fan-out. A clock is whatever net drives a clock pin, followed back
through buffers and inverters to where it starts. An asynchronous reset is whatever
drives an asynchronous pin. A synchronous clear counts as a reset only if it comes from
an input port, or if its net is named like one: Yosys turns ``if (flush) q <= 0`` into
the same cell as a real reset.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .netlist_flat import STD_ASYNC, STD_CLOCK, Cell, Flat, param

_RESET_NAME = re.compile(r"rst|reset", re.I)
_CLOCK_NAME = re.compile(r"clk|clock|(^|_)ck(_|$)", re.I)
#: logic that may combine a reset with something else
_GATING = {"$and", "$or", "$logic_and", "$logic_or", "$reduce_or", "$reduce_and",
           "$reduce_bool", "$not", "$logic_not", "$eq", "$ne", "$mux"}


@dataclass
class ClockDomain:
    name: str  # full name of the net where the clock starts
    edge: str  # rising, falling, or level for latches
    source: str  # input, gated, register, macro or undriven
    ff_bits: int = 0
    latch_bits: int = 0
    mem_bits: int = 0
    #: the input clocks (or register-made clocks) it comes from; itself if primary
    parents: list[str] = field(default_factory=list)
    blocks: dict[str, int] = field(default_factory=dict)  # instance path -> bits
    root: int = -1  # the wire that ``name`` names


@dataclass
class ResetDomain:
    name: Optional[str]  # None: these bits have no reset
    kind: str  # async, sync, clear or none
    active: str = ""  # high or low, at the root
    source: str = ""  # input, register, logic, macro or undriven
    ff_bits: int = 0
    blocks: dict[str, int] = field(default_factory=dict)


@dataclass
class Crossing:
    """Registers of one clock feed registers of another. A candidate, not a verdict:
    whether a synchronizer handles it is not checked here."""

    src_clock: str
    dst_clock: str
    related: bool  # both clocks come from the same input clock
    paths: int
    examples: list[str]


@dataclass
class Control:
    """Which wires carry clocks and resets, for the badges."""

    clocks: set[int] = field(default_factory=set)
    resets: set[int] = field(default_factory=set)
    cells: set[int] = field(default_factory=set)  # buffers and inverters on the way
    names: dict[int, str] = field(default_factory=dict)  # labels for those without a name


def _levels(c: Cell) -> str:
    """``PN0`` of ``$_DFF_PN0_``: pin levels and the reset value."""
    return c.type.rstrip("_").rsplit("_", 1)[-1]


def _clock_pins(c: Cell) -> list[tuple[str, int, Any, bool]]:
    """(role, stored bits, wire, rising) for each clock of a cell."""
    if c.kind == "mem" and "WR_CLK" not in c.pins:  # a separate $memrd or $memwr cell
        bits = c.pins.get("CLK", ("", []))[1]
        if bits and param(c.raw, "CLK_ENABLE"):
            return [("mem", c.width, bits[0], param(c.raw, "CLK_POLARITY", 1) == 1)]
        return []
    if c.kind == "mem":
        # A memory can be written on several clocks. Its bits count for the first one.
        out = []
        bits = c.pins.get("WR_CLK", ("", []))[1]
        for i, b in enumerate(bits[:param(c.raw, "WR_PORTS")]):
            if param(c.raw, "WR_CLK_ENABLE") >> i & 1 and b not in [x[2] for x in out]:
                pol = bool(param(c.raw, "WR_CLK_POLARITY", 1) >> i & 1)
                out.append(("mem", 0 if out else c.width, b, pol))
        return out
    if c.type.startswith("$_"):
        # The first letter of the last part is the level of the clock or enable: $_DFFE_NP_
        bits = c.pins.get("C" if c.kind == "ff" else "E", ("", []))[1]
        return [(c.kind, c.width, bits[0], _levels(c)[0] == "P")] if bits else []
    if c.type.startswith("$"):
        pin, level = ("CLK", "CLK_POLARITY") if c.kind == "ff" else ("EN", "EN_POLARITY")
        bits = c.pins.get(pin, ("", []))[1]
        return [(c.kind, c.width, bits[0], param(c.raw, level, 1) == 1)] if bits else []
    for p, (d, bits) in c.pins.items():
        if d == "input" and STD_CLOCK.fullmatch(p) and (p != "E" or c.kind == "latch") and bits:
            return [(c.kind, c.width or 1, bits[0], not p.endswith("N"))]
    return []


def _reset_pins(c: Cell) -> list[tuple[str, int, Any, bool]]:
    """(kind, bits, wire, active high) for each reset or clear pin of a register."""
    out = []
    if c.type.startswith("$_"):
        kind = "sync" if "_SDFF" in c.type else "async"
        for pin, at in (("S", 1), ("R", 2)) if "DFFSR" in c.type else (("R", 1),):
            if c.pins.get(pin, ("", []))[1]:
                return [(kind, c.width, c.pins[pin][1][0], _levels(c)[at:at + 1] == "P")]
        return []
    if c.type.startswith("$"):
        for pin, kind in (("ARST", "async"), ("SRST", "sync"), ("ALOAD", "async"),
                          ("SET", "async"), ("CLR", "async")):
            if pin in c.pins and c.pins[pin][1]:
                pol = param(c.raw, f"{pin}_POLARITY", 1) == 1
                out.append((kind, c.width, c.pins[pin][1][0], pol))
        return out[:1]
    for p, (d, bits) in c.pins.items():
        if d == "input" and STD_ASYNC.fullmatch(p) and bits:
            return [("async", c.width or 1, bits[0], not p.endswith(("_B", "N")))]
    return []


class Domains:
    def __init__(self, flat: Flat, reset_ports: Optional[set[str]] = None) -> None:
        """``reset_ports`` limits which input ports may be resets. It is given for a module
        inside a design, where the design as a whole has already settled that."""
        self.flat = flat
        self._reset_ports = reset_ports
        self.control = Control()
        self.clocks: dict[tuple[str, str], ClockDomain] = {}
        self.resets: dict[tuple, ResetDomain] = {}
        self.clock_of: dict[int, str] = {}  # register cell -> clock name
        self.notes: list[str] = []
        self._parents: dict[int, list[str]] = {}
        self._reset_roots: set[int] = set()
        for ci, c in enumerate(flat.cells):
            if c.kind in ("ff", "latch", "mem"):
                self._clock(ci, c)
        for only_async in (True, False):  # async pins first: they prove what is a reset
            for c in flat.cells:
                if c.kind == "ff":
                    self._reset(c, only_async)

    def _full(self, wire: int) -> str:
        n = self.flat.name(wire)
        if n is None or n.rank == 9:
            d = self.flat.driver.get(wire)
            c = self.flat.cells[d[0]] if d else None
            where = ".".join(c.owner) if c else ""
            names = self.control.names
            if wire not in names:  # numbered, so that two of them do not look like one
                names[wire] = f"unnamed {len(names) + 1}" + (f" in {where}" if where else "")
            return names[wire]
        return n.full

    def _source(self, wire: int) -> str:
        if wire in self.flat.inputs:
            return "input"
        d = self.flat.driver.get(wire)
        if d is None:
            return "undriven"
        kind = self.flat.cells[d[0]].kind
        return {"box": "macro", "comb": "logic", "mem": "logic"}.get(kind, "register")

    def _primary(self, wire: int, depth: int = 0) -> list[str]:
        """The clocks that a generated clock is made from. Logic also takes in enables;
        of its inputs only known clocks count, or else ports that are named like one."""
        if wire in self._parents:
            return self._parents[wire]
        self._parents[wire] = [self._full(wire)]  # also stops loops
        d = self.flat.driver.get(wire)
        if wire in self.flat.inputs or d is None or depth > 200:
            return self._parents[wire]
        c = self.flat.cells[d[0]]
        found: list[str] = []
        if c.kind in ("ff", "latch"):  # a divider runs on the clock it divides
            for _, _, b, _ in _clock_pins(c):
                if isinstance(b, int):
                    found += self._primary(self.flat.follow(b)[0], depth + 1)
        elif c.kind == "comb":
            roots = {self.flat.follow(b)[0] for dr, bs in c.pins.values() if dr == "input"
                     for b in bs if isinstance(b, int)}
            clocks = {r for r in roots if r in self.control.clocks} or {
                r for r in roots if _CLOCK_NAME.search(self.flat.inputs.get(r, ("", 0))[0])}
            for r in clocks:
                found += self._primary(r, depth + 1)
        self._parents[wire] = sorted(set(found)) or [self._full(wire)]
        return self._parents[wire]

    def _clock(self, ci: int, c: Cell) -> None:
        pins = _clock_pins(c)
        if len(pins) > 1:
            self.notes.append(f"Memory {c.name} is written on {len(pins)} clocks. Crossings "
                              "are listed for the first one only.")
        for role, bits, wire, rising in pins:
            if not isinstance(wire, int):
                self.clock_of.setdefault(ci, "constant")
                continue
            root, inverted, wires, cells = self.flat.follow(wire)
            name = self._full(root)
            self.clock_of.setdefault(ci, name)
            edge = "level" if role == "latch" else ("rising" if rising != inverted else "falling")
            dom = self.clocks.get((name, edge))
            if dom is None:
                src = self._source(root)
                dom = self.clocks[(name, edge)] = ClockDomain(
                    name, edge, "gated" if src == "logic" else src, root=root)
            if role == "latch":
                dom.latch_bits += bits
            elif role == "mem":
                dom.mem_bits += bits
            else:
                dom.ff_bits += bits
            where = ".".join(c.owner)
            dom.blocks[where] = dom.blocks.get(where, 0) + bits
            if role != "latch":
                self.control.clocks.update(wires)
                self.control.cells.update(cells)

    def finish_clocks(self) -> list[ClockDomain]:
        out = sorted(self.clocks.values(), key=lambda d: -(d.ff_bits + d.mem_bits + d.latch_bits))
        for d in out:
            d.parents = self._primary(d.root)
        return out

    def _through_logic(self, wire: int, depth: int = 4) -> Optional[int]:
        """A reset that a synchronous clear is combined from, if there is one."""
        root = self.flat.follow(wire)[0]
        if root in self._reset_roots or (
                root in self.flat.inputs and _RESET_NAME.search(self.flat.inputs[root][0])):
            return root
        d = self.flat.driver.get(root)
        if d is None or depth == 0 or self.flat.cells[d[0]].type not in _GATING:
            return None
        c = self.flat.cells[d[0]]
        for b in dict.fromkeys(b for dr, bs in c.pins.values() if dr == "input"
                               for b in bs if isinstance(b, int)):
            hit = self._through_logic(b, depth - 1)
            if hit is not None:
                return hit
        return None

    def _reset(self, c: Cell, only_async: bool) -> None:
        pins = _reset_pins(c)
        if not pins:
            if only_async:
                self._add_reset(None, "none", "", "", c)
            return
        kind, _, wire, high = pins[0]
        if (kind == "async") != only_async:
            return
        if not isinstance(wire, int):
            self._add_reset(None, "none", "", "", c)
            return
        root, inverted, wires, cells = self.flat.follow(wire)
        source = self._source(root)
        active = "high" if high != inverted else "low"
        named = any(_RESET_NAME.search(n.name) for w in wires for n in self.flat.names.get(w, ())
                    if n.rank != 9)
        if source == "input" and self._reset_ports is not None and kind == "sync":
            is_reset = self.flat.inputs[root][0] in self._reset_ports
        else:
            is_reset = kind == "async" or source == "input" or named
        parent = None if is_reset and (named or source != "logic") else self._through_logic(root)
        if is_reset:
            self._reset_roots.add(root)
            self.control.resets.update(wires)
            self.control.cells.update(cells)
        if parent is not None:
            self._add_reset(self._full(parent), kind, "", "logic", c)
        elif is_reset:
            self._add_reset(self._full(root), kind, active, source, c)
        else:
            self._add_reset(None, "clear", "", "", c)

    def _add_reset(self, name: Optional[str], kind: str, active: str, source: str,
                   c: Cell) -> None:
        key = (name, kind, active, source)
        dom = self.resets.setdefault(key, ResetDomain(name, kind, active, source))
        dom.ff_bits += c.width
        where = ".".join(c.owner)
        dom.blocks[where] = dom.blocks.get(where, 0) + c.width
