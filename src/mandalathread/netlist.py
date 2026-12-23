"""The block structure of a design, read from Yosys JSON.

``load_design`` returns a ``Design``: its modules, the bundles of wires between the
instances in each module, clock and reset domains, and what registers feed each other.
Everything is computed from pins and wires, never from fan-out. Names decide only where
pins cannot: a synchronous clear counts as a reset when it comes from an input pin or when
its net is named like one, and of the inputs of a clock gate one that no register uses as
a clock counts as the clock if it is named like one.

Two sorts of netlist come in. RTL elaborated without flattening keeps its hierarchy.
A run's own netlist is flattened; there the owner of a cell is recovered from names
that Yosys gives flattened objects (``$flatten\\u_soc.\\u_bus.$procdff$12`` and the
``hdlname`` attribute). ``Design.recovered`` tells which one it is.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .netlist_blocks import (
    RECOVERED, Module, base_name, build_blocks, build_registers, local_control)
from .netlist_domains import ClockDomain, Control, Crossing, Domains, ResetDomain
from .netlist_flat import (
    STD_CLOCK, Flat, InstPath, is_blackbox, is_std_cell, module_label, plain)
from .netlist_source import NETLIST, POST_SYNTH, RTL, InspectError, Loaded, load


@dataclass
class Design:
    top: str
    kind: str  # rtl, run-header, post-synthesis or netlist
    modules: dict[str, Module]
    clocks: list[ClockDomain]
    resets: list[ResetDomain]
    flat: Flat
    notes: list[str] = field(default_factory=list)
    recovered: bool = False
    loaded: Optional[Loaded] = None
    totals: dict[InstPath, dict[str, int]] = field(default_factory=dict)
    clock_of: dict[int, str] = field(default_factory=dict)
    control: Control = field(default_factory=Control)

    def find_module(self, name: str) -> Module:
        """By module name, or by instance path (``u_soc.u_cpu``)."""
        for m in self.modules.values():
            if name in (m.label, m.key):
                return m
        for m in self.modules.values():
            if any(".".join(p) == name for p in m.paths):
                return m
        known = ", ".join(sorted({m.label for m in self.modules.values()})[:20])
        raise InspectError(f"no module or instance named {name!r}. Modules: {known}")

    @property
    def main(self) -> Module:
        """The first module, from the top down, with something to show. Shuttle tops
        are often a wrapper around one instance."""
        m = self.modules[self.top]
        seen = set()
        while m.children == 1 and m.key not in seen:
            seen.add(m.key)
            inst = next(n for n in m.nodes if n.kind in ("instance", "macro"))
            inner = self.modules.get(inst.module)
            local = sum(n.ff_bits + n.mem_bits for n in m.nodes if n.kind != "instance")
            if inner is None or local or inner.children == 0:
                break
            m = inner
        return m

    def registers(self, mod: Module) -> Module:
        """The inside of a module without instances: registers, memories and ports, and
        which of them feed each other through logic."""
        if mod.key not in self.flat.modules:
            raise InspectError(
                f"{mod.label} is a leaf block of a flattened netlist. Its registers can only "
                "be drawn from the sources")
        path = mod.paths[0]
        flat = Flat(self.flat.modules, mod.key, split=self.flat.split)
        allowed = None
        if path:
            ports = self.flat.port_wires.get(path, {})
            allowed = {p for p, ws in ports.items()
                       if any(w in self.control.resets for w in ws.values())}
        out = build_registers(flat, Domains(flat, allowed).control, mod.key, path)
        out.paths = mod.paths
        return out

    def crossings(self) -> list[Crossing]:
        """Register-to-register paths between different clocks."""
        names = sorted({d.name for d in self.clocks})
        if len(names) < 2:
            return []
        parents = {d.name: set(d.parents) for d in self.clocks}
        by_clock = {n: 0 for n in names}
        for ci, clk in self.clock_of.items():
            if clk in by_clock:
                by_clock[clk] |= 1 << ci
        feeds = self.flat.sources()
        found: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
        for ci, clk in self.clock_of.items():
            if clk not in by_clock:
                continue
            c = self.flat.cells[ci]
            mask = 0
            skip = {"CLK", "ARST", "SRST", "WR_CLK", "RD_CLK"}
            for p, (d, bits) in c.pins.items():
                if d == "input" and p not in skip and not STD_CLOCK.fullmatch(p):
                    for b in bits:
                        if isinstance(b, int):
                            mask |= feeds(b)
            for other, members in by_clock.items():
                hits = mask & members if other != clk else 0
                while hits:
                    low = hits & -hits
                    found[(other, clk)].append((low.bit_length() - 1, ci))
                    hits ^= low
        return [Crossing(a, b, bool(parents[a] & parents[b]), len(pairs),
                         [f"{self.register_name(s)} -> {self.register_name(d)}"
                          for s, d in pairs[:5]])
                for (a, b), pairs in sorted(found.items(), key=lambda x: -len(x[1]))]

    def register_name(self, ci: int) -> str:
        c = self.flat.cells[ci]
        if c.kind == "mem":
            mem = str(c.raw.get("parameters", {}).get("MEMID", c.name))
            return ".".join((*c.owner, plain(mem)))
        for _, _, b in c.outputs():
            n = self.flat.name(b, c.owner)
            if n and n.rank != 9:
                return ".".join((*n.owner, base_name(n.name)))
        return ".".join((*c.owner, c.name))


def _top_of(modules: dict[str, Any], top: Optional[str]) -> str:
    if top:
        for k, m in modules.items():
            if top in (k, plain(k), module_label(k, m)):
                return k
        raise InspectError(f"the netlist has no module {top!r}")
    real = {k: m for k, m in modules.items() if not is_blackbox(m)}
    marked = [k for k, m in real.items() if "top" in m.get("attributes", {})]
    if marked:
        return marked[0]
    used = {c["type"] for m in real.values() for c in m.get("cells", {}).values()}
    free = [k for k in real if k not in used]
    if len(free) == 1:
        return free[0]
    raise InspectError("the netlist does not mark its top module; pass --top with one of "
                       + ", ".join(sorted(map(plain, free or real))[:10]))


def _add_recovered_instances(flat: Flat) -> bool:
    """Add the blocks that exist only in flattened names. True if there are any."""
    before = len(flat.instances)
    paths = {c.owner for c in flat.cells}
    paths |= {n.owner for names in flat.names.values() for n in names}
    for p in sorted(paths, key=len):
        for i in range(1, len(p) + 1):
            flat.instances.setdefault(p[:i], RECOVERED)
    return len(flat.instances) > before


def _assign_unnamed(flat: Flat) -> None:
    """In a standard-cell netlist only nets keep names. A register belongs to the block
    that its output net names; other cells stay in the top module, unassigned."""
    for c in flat.cells:
        if c.owner or c.kind == "box":
            continue
        for _, _, b in c.outputs():
            n = flat.name(b)
            if n and n.rank != 9:
                c.owner = n.owner
                break


def recovered_flat(modules: dict[str, Any], top: Optional[str] = None) -> Flat:
    """The flat view of a flattened netlist, with its blocks recovered from names."""
    flat = Flat(modules, _top_of(modules, top))
    _add_recovered_instances(flat)
    return flat


def build_design(got: Loaded) -> Design:
    modules = got.data["modules"]
    top = _top_of(modules, got.top)
    flat = Flat(modules, top, split=got.kind != RTL)
    if not flat.cells and len(flat.instances) == 1:
        raise InspectError(f"module {plain(top)} is empty: it has no cells and no instances")
    mapped = sum(is_std_cell(c.type) for c in flat.cells) > len(flat.cells) / 2
    if mapped:
        _assign_unnamed(flat)
    recovered = _add_recovered_instances(flat) if got.kind != RTL else False
    kind = got.kind
    if kind == NETLIST and mapped:
        kind = POST_SYNTH
    notes = list(got.notes)
    if flat.undirected:
        some = sorted(flat.undirected)
        notes.append("The netlist does not say which pins are inputs and outputs for "
                     f"{', '.join(some[:5])}{' and others' if len(some) > 5 else ''}. "
                     "Connections of these cells are missing.")
    if recovered and got.run_dir is None:
        notes.append("This netlist is flattened. Blocks are recovered from names, and wires "
                     "that only pass through a block are missing.")

    dom = Domains(flat)
    clocks = dom.finish_clocks()
    resets = sorted(dom.resets.values(), key=lambda r: -r.ff_bits)
    notes += dom.notes

    totals: dict[InstPath, dict[str, int]] = defaultdict(lambda: {"ff": 0, "mem": 0, "cells": 0})
    for c in flat.cells:
        full = c.owner + (c.name,) if c.kind == "box" else c.owner
        for i in range(len(full) + 1):
            t = totals[full[:i]]
            t["cells"] += 1
            if c.kind in ("ff", "latch"):
                t["ff"] += c.width
            elif c.kind == "mem":
                t["mem"] += c.width

    built: dict[str, Module] = {}
    for path, t in sorted(flat.instances.items(), key=lambda x: (len(x[0]), x[0])):
        if t != RECOVERED and (t not in modules or is_blackbox(modules[t])):
            continue
        key = ".".join(path) if t == RECOVERED else t
        if key in built:
            built[key].paths.append(path)
        elif recovered:
            built[key] = build_blocks(flat, dom.control, path, key, path, totals)
        else:
            local = Flat(modules, key, opaque=True, split=flat.split)
            built[key] = build_blocks(local, local_control(flat, dom.control, path, local),
                                      (), key, path, totals)
    return Design(top, kind, built, clocks, resets, flat, notes, recovered, got,
                  dict(totals), dom.clock_of, dom.control)


def load_design(path: str | Path, top: Optional[str] = None) -> Design:
    """Read ``path`` (run, design directory or Yosys JSON) into a ``Design``."""
    return build_design(load(path, top))
