"""Block diagrams as data: the boxes inside one module and the wires between them.

Three cases share the code here:

* a module of an RTL netlist, where every instance is one opaque box. Only the wires of
  that one module are looked at, so a bus block that passes signals straight through
  still shows up between its masters and its slaves;
* a block recovered from a flattened netlist, where a cell's box follows from its owner
  path and such pass-through wiring is already gone;
* a module without instances, drawn as registers, memories and ports. Registers that
  feed each other in a loop (a state machine and its counters) become one box.

Clocks and resets are badges on the boxes, not lines.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from .netlist_domains import Control
from .netlist_flat import (
    FOLLOW, STD_CLOCK, Flat, InstPath, is_blackbox, is_buffer, module_label, plain)

RECOVERED = "\0recovered"  # type of an instance that only exists in flattened names
MAX_LOGIC_GROUPS = 5
MAX_CLOCK_LINES = 6


@dataclass
class Port:
    name: str
    direction: str
    width: int


@dataclass
class Node:
    """One box of a block diagram."""

    id: str  # unique within the module
    kind: str  # instance, macro, memory, register, logic, port, outside
    label: str
    module: str = ""  # key in Design.modules, for instances
    module_label: str = ""
    path: InstPath = ()
    ff_bits: int = 0
    mem_bits: int = 0
    cells: int = 0
    direction: str = ""  # ports: input, output, inout
    members: list[str] = field(default_factory=list)  # what a grouped box stands for
    clocks: list[str] = field(default_factory=list)
    resets: list[str] = field(default_factory=list)


@dataclass
class Bundle:
    """All wires between two boxes, both ways."""

    a: str
    b: str
    ab: dict[str, int] = field(default_factory=dict)  # net name -> bits, a drives b
    ba: dict[str, int] = field(default_factory=dict)

    @property
    def bits(self) -> int:
        return sum(self.ab.values()) + sum(self.ba.values())


@dataclass
class Module:
    key: str
    label: str
    src: str = ""
    params: dict[str, str] = field(default_factory=dict)
    ports: list[Port] = field(default_factory=list)
    paths: list[InstPath] = field(default_factory=list)  # where it is instantiated
    children: int = 0
    leaf: bool = False  # no instances; ``Design.registers`` draws what is inside
    cells: int = 0
    nodes: list[Node] = field(default_factory=list)
    bundles: list[Bundle] = field(default_factory=list)
    #: control nets: name -> clock or reset. They are badges, not bundles.
    control: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def node(self, node_id: str) -> Optional[Node]:
        return next((n for n in self.nodes if n.id == node_id), None)


def base_name(name: str) -> str:
    """``count[3]`` -> ``count``: standard-cell netlists name single bits."""
    return re.sub(r"(\[\d+\])+$", "", name)


class Wiring:
    """Collects who drives whom, wire by wire, and turns that into bundles."""

    def __init__(self) -> None:
        self.bundles: dict[tuple[str, str], Bundle] = {}

    def add(self, driver: str, reader: str, name: str, bits: int = 1) -> None:
        key = (driver, reader)
        if key not in self.bundles and (reader, driver) in self.bundles:
            key = (reader, driver)
        b = self.bundles.setdefault(key, Bundle(*key))
        side = b.ab if key[0] == driver else b.ba
        side[name] = side.get(name, 0) + bits

    def result(self) -> list[Bundle]:
        return sorted(self.bundles.values(), key=lambda b: (-b.bits, b.a, b.b))


def _components(items: Iterable[Any], links: Iterable[tuple[Any, Any]]) -> dict[Any, Any]:
    """Union-find: item -> a representative of its connected group."""
    parent = {i: i for i in items}

    def find(x: Any) -> Any:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in links:
        parent[find(a)] = find(b)
    return {i: find(i) for i in parent}


def loops(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Groups of nodes that reach each other (strongly connected, two or more)."""
    out: dict[str, set[str]] = defaultdict(set)
    back: dict[str, set[str]] = defaultdict(set)
    for a, b in edges:
        out[a].add(b)
        back[b].add(a)

    def reach(start: str, graph: dict[str, set[str]]) -> set[str]:
        seen, todo = {start}, [start]
        while todo:
            for n in graph[todo.pop()] - seen:
                seen.add(n)
                todo.append(n)
        return seen

    left, groups = dict.fromkeys(nodes), []
    while left:
        n = next(iter(left))
        group = reach(n, out) & reach(n, back)
        if len(group) > 1:
            groups.append([x for x in left if x in group])
        for g in group:
            left.pop(g, None)
    return groups


class _Builder:
    def __init__(self, flat: Flat, ctl: Control, path: InstPath, mod: Module) -> None:
        self.flat = flat
        self.ctl = ctl
        self.path = path
        self.mod = mod
        self.nodes: dict[str, Node] = {}
        self.node_of: dict[int, str] = {}  # cell -> box
        self.wiring = Wiring()
        self.badges: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self.ports: dict[str, Any] = {}
        if not path:
            self.ports = flat.modules.get(mod.key, {}).get("ports", {})
        self._owner_cache: dict[InstPath, Optional[str]] = {}
        self.port_in: dict[int, str] = {}
        self.port_out: dict[int, list[str]] = defaultdict(list)
        wires = flat.port_wires.get(path, {})
        for name, spec in self.ports.items():
            for w in wires.get(name, {}).values():
                if spec["direction"] != "output":
                    self.port_in.setdefault(w, name)
                if spec["direction"] != "input":
                    self.port_out[w].append(name)

    # boxes

    def put(self, node: Node) -> str:
        base, i = node.id, 1
        while node.id in self.nodes:
            i += 1
            node.id = f"{base}#{i}"
        self.nodes[node.id] = node
        return node.id

    def port(self, name: str) -> str:
        nid = f"port:{name}"
        if nid not in self.nodes:
            self.nodes[nid] = Node(nid, "port", name,
                                   direction=self.ports[name]["direction"], members=[name])
        return nid

    def outside(self) -> str:
        if "outside" not in self.nodes:
            self.nodes["outside"] = Node("outside", "outside", "rest of the design")
        return "outside"

    def box_of(self, ci: int) -> Optional[str]:
        """The box a cell belongs to, or None if it lies outside this module."""
        if ci in self.node_of:
            return self.node_of[ci]
        c = self.flat.cells[ci]
        full = c.owner + (c.name,) if c.kind == "box" else c.owner
        if full not in self._owner_cache:
            n = len(self.path)
            self._owner_cache[full] = full[n] if (
                len(full) > n and full[:n] == self.path) else None
        return self._owner_cache[full]

    def add_instances(self, children: list[InstPath], where: InstPath,
                      totals: dict[InstPath, dict[str, int]]) -> None:
        mods = self.flat.modules
        for p in children:
            t = self.flat.instances[p]
            tot = totals.get(where + p[len(self.path):], {})
            node = Node(p[-1], "instance", p[-1], t, module_label(t, mods.get(t, {})),
                        where + p[len(self.path):], tot.get("ff", 0), tot.get("mem", 0),
                        tot.get("cells", 0))
            if t == RECOVERED:
                node.module, node.module_label = ".".join(p), ""
            elif t not in mods or is_blackbox(mods[t]):
                node.kind, node.module, node.ff_bits, node.mem_bits, node.cells = \
                    "macro", "", 0, 0, 0
            self.put(node)

    def add_memory(self, ci: int) -> None:
        c = self.flat.cells[ci]
        name = base_name(plain(str(c.raw.get("parameters", {}).get("MEMID", c.name))))
        nid = f"mem:{name}"
        node = self.nodes.setdefault(nid, Node(nid, "memory", name.split(".")[-1]))
        node.mem_bits += c.width
        node.cells += 1
        self.node_of[ci] = nid

    def add_logic(self, loose: list[int]) -> None:
        """Boxes for the module's own gates and registers. Unrelated pieces of logic get
        separate boxes: one box for all would seem to connect everything to everything."""
        flat, inside = self.flat, set(loose)
        links, first = [], {}
        for ci in loose:
            for _, bits in flat.cells[ci].pins.values():
                for w in bits:
                    # Gates that only read the same signal from elsewhere stay apart.
                    if isinstance(w, int) and w not in self.ctl.clocks and \
                            w not in self.ctl.resets and flat.driver.get(w, (None,))[0] in inside:
                        links.append((ci, first.setdefault(w, ci)))
        group = _components(loose, links)
        if len(set(group.values())) > MAX_LOGIC_GROUPS:
            group = dict.fromkeys(loose, loose[0])
        members: dict[int, list[int]] = defaultdict(list)
        for ci in loose:
            members[group[ci]].append(ci)
        for i, cis in enumerate(members.values()):
            outs, ff = [], 0
            for ci in cis:
                c = flat.cells[ci]
                ff += c.width if c.kind in ("ff", "latch") else 0
                for _, _, w in c.outputs():
                    readers = [x for x in flat.loads.get(w, ()) if x[0] not in cis]
                    if readers or w in self.port_out:
                        name = self.net(w)
                        # In a flattened netlist the front part only repeats the block.
                        outs.append(name if flat.opaque else name.split(".")[-1])
            outs = [x for x in dict.fromkeys(outs) if x != "unnamed"]
            label = ", ".join(outs[:2]) + (f" +{len(outs) - 2}" if len(outs) > 2 else "")
            nid = self.put(Node(f"logic:{i}", "logic", label or "logic", ff_bits=ff,
                                cells=len(cis), members=outs))
            for ci in cis:
                self.node_of[ci] = nid

    def add_registers(self, cis: list[int]) -> None:
        for ci in cis:
            c = self.flat.cells[ci]
            names = (self.flat.name(w, self.path) for _, _, w in c.outputs())
            label = next((base_name(n.name) for n in names if n and n.rank != 9), "unnamed")
            nid = f"reg:{label}"
            node = self.nodes.get(nid) or self.nodes[self.put(
                Node(nid, "register", label, members=[label]))]
            node.ff_bits += c.width
            node.cells += 1
            self.node_of[ci] = nid

    # wires

    def net(self, w: int) -> str:
        """What this module calls a wire. A name as wide as the pin that drives it wins:
        ``mti`` over ``irq[3]``."""
        flat, path = self.flat, self.path
        drv = flat.driver.get(w)
        width = len(flat.cells[drv[0]].pins[drv[1]][1]) if drv else None
        here = [n for n in flat.names.get(w, ()) if n.owner == path and n.rank != 9]
        if here:
            best = min(here, key=lambda n: (width is not None and n.width != width, n.rank,
                                            len(n.name), n.name))
            return base_name(best.name)
        n = flat.name(w, path)
        if n and n.rank != 9:
            rel = n.owner[len(path):] if n.owner[:len(path)] == path else n.owner
            return ".".join((*rel, base_name(n.name)))
        # No name in this module: use the block pin at either end.
        for ci, pin, _ in ([drv] if drv else []) + list(flat.loads.get(w, ())):
            if flat.cells[ci].kind == "box":
                return f"{flat.cells[ci].name}.{plain(pin)}"
        return "unnamed"

    def control_net(self, wire: int) -> str:
        """The clock or reset as this module knows it; ``~rst`` for an inverted copy that
        has no name of its own here."""
        seen: set[int] = set()
        w, inverted = wire, False
        while w not in seen:
            seen.add(w)
            here = [n for n in self.flat.names.get(w, ())
                    if n.owner == self.path and n.rank != 9]
            if here:
                best = min(here, key=lambda n: (n.width, n.rank, len(n.name), n.name))
                return ("~" if inverted else "") + best.local
            passed = self.flat.follow(w, 1)
            w, inverted = passed[0], inverted ^ passed[1]
        n = self.flat.name(wire, self.path)
        return n.full if n and n.rank != 9 else self.ctl.names.get(w) or self.net(wire)

    def _add_control(self, w: int, inside: Optional[str], readers: set[str]) -> None:
        role = "clock" if w in self.ctl.clocks else "reset"
        label = self.control_net(w)
        for r in readers:
            self.badges[r][role].add(label)
        if readers:
            self.mod.control[label] = role
        maker = inside
        if maker is None and w in self.port_in and self.port_out.get(w):
            maker = self.port(self.port_in[w])
        for p in self.port_out.get(w, ()):  # a clock or reset that leaves the module
            if maker and maker != self.port(p):
                self.wiring.add(maker, self.port(p), label)
        # A clock or reset that is made here is worth a line from its maker.
        drv = self.flat.driver.get(w)
        far = sorted(r for r in readers if r != inside)
        if inside and far and drv and drv[0] not in self.ctl.cells:
            if len(far) <= MAX_CLOCK_LINES:
                for r in far:
                    self.wiring.add(inside, r, label)
            else:
                self.mod.notes.append(f"{label} comes from {inside} and reaches {len(far)} "
                                      "blocks. It is shown as a badge only.")

    def _add_shared(self, w: int, readers: set[str]) -> bool:
        """Lines for a wire with several drivers or with an inout pin: every driver goes
        to every reader, and an inout pin is both. False for an ordinary wire."""
        flat = self.flat
        drv = flat.shared.get(w) or [flat.driver[w]] if w in flat.driver else []
        two_way = {ci for ci, p, _ in drv if flat.cells[ci].pins[p][0] == "inout"}
        if len(drv) < 2 and not two_way:
            return False
        drivers = {box for ci, _, _ in drv if (box := self.box_of(ci))}
        readers = readers | {box for ci in two_way if (box := self.box_of(ci))}
        if w in self.port_in:
            drivers.add(self.port(self.port_in[w]))
        readers |= {self.port(p) for p in self.port_out.get(w, ())}
        if not self.ports and any(self.box_of(ci) is None for ci, _, _ in drv) and readers:
            drivers.add(self.outside())
        for a in sorted(drivers):
            for b in sorted(readers - {a}):
                self.wiring.add(a, b, self.net(w))
        return True

    def wire_blocks(self) -> None:
        flat, ctl = self.flat, self.ctl
        itself: Counter = Counter()
        known = bool(self.ports)  # else: a recovered block, whose ports are unknown
        for w in sorted({*flat.driver, *flat.loads, *self.port_in, *self.port_out}):
            drv = flat.driver.get(w)
            inside = self.box_of(drv[0]) if drv else None
            reading = {self.box_of(ci) for ci, _, _ in flat.loads.get(w, ())}
            readers = {r for r in reading if r}
            if w not in ctl.clocks and w not in ctl.resets and self._add_shared(w, readers):
                continue
            if inside is None and not readers and w not in self.port_out:
                continue
            if w in ctl.clocks or w in ctl.resets:
                self._add_control(w, inside, readers)
                continue
            if inside:
                src = inside
            elif w in self.port_in:
                src = self.port(self.port_in[w]) if readers or [
                    p for p in self.port_out.get(w, ()) if p != self.port_in[w]] else ""
            elif drv and not known and readers:
                src = self.outside()
            else:
                continue  # nothing drives it
            to = sorted(readers) + [self.port(p) for p in self.port_out.get(w, ())
                                    if p != self.port_in.get(w)]
            if inside and not known and None in reading:
                to.append(self.outside())
            if not to:
                continue
            name = self.net(w)
            for r in to:
                if r == src:
                    itself[self.nodes[r].label] += self.nodes[r].kind in ("instance", "macro")
                else:
                    self.wiring.add(src, r, name)
        for label, n in itself.items():
            if n and known and flat.opaque:
                self.mod.notes.append(f"{label} also feeds {n} of its own inputs directly.")

    def wire_registers(self) -> None:
        """Which registers and ports feed which, through any amount of logic. The count of
        a bundle is the number of the reader's bits that depend on the source."""
        flat, n = self.flat, len(self.flat.cells)
        feeds = flat.sources()
        source = {ci: nid for ci, nid in self.node_of.items() if flat.cells[ci].kind != "comb"}
        cache: dict[int, list[str]] = {}

        def names(mask: int) -> list[str]:
            if mask not in cache:
                out, m = [], mask
                while m:
                    i = (m & -m).bit_length() - 1
                    m &= m - 1
                    if i >= n:
                        out.append(self.port(flat.input_ports[i - n]))
                    elif i in source:
                        out.append(source[i])
                cache[mask] = list(dict.fromkeys(out))
            return cache[mask]

        skip = self.ctl.clocks | self.ctl.resets
        for ci, nid in list(source.items()):
            c = flat.cells[ci]
            shared, per_bit = 0, []  # enables, clears and addresses act on every bit
            for p, (d, bits) in c.pins.items():
                if d != "input" or p in ("CLK", "C", "ARST", "WR_CLK", "RD_CLK") or (
                        not c.type.startswith("$") and STD_CLOCK.fullmatch(p)):
                    continue
                masks = [feeds(b) for b in bits if isinstance(b, int) and b not in skip]
                if p in ("D", "WR_DATA"):
                    per_bit = masks
                else:
                    for m in masks:
                        shared |= m
            count: Counter = Counter({s: max(1, len(per_bit)) for s in names(shared)})
            for m in per_bit:
                count.update(names(m & ~shared))
            for s, k in count.items():
                if s != nid:
                    self.wiring.add(s, nid, "", k)
        for w, ports in self.port_out.items():
            for p in ports:
                for s in names(feeds(w)):
                    if s != self.port(p):
                        self.wiring.add(s, self.port(p), "")
        for w in {*self.port_in, *flat.loads}:
            if w in skip:
                self._add_control(w, None, {source[ci] for ci, _, _ in flat.loads.get(w, ())
                                            if ci in source})

    def merge_loops(self) -> None:
        """Draw registers that feed each other in a loop as one box."""
        regs = [n.id for n in self.nodes.values() if n.kind == "register"]
        edges = [e for b in self.wiring.bundles.values()
                 for e in ([(b.a, b.b)] if b.ab else []) + ([(b.b, b.a)] if b.ba else [])
                 if self.nodes[e[0]].kind == self.nodes[e[1]].kind == "register"]
        into: dict[str, str] = {}
        for i, group in enumerate(loops(regs, edges)):
            parts = [self.nodes[g] for g in group]
            parts.sort(key=lambda n: (-n.ff_bits, n.label))
            node = Node(f"loop:{i}", "register", f"{len(parts)} registers in a loop",
                        ff_bits=sum(p.ff_bits for p in parts), cells=sum(p.cells for p in parts),
                        members=[p.label for p in parts])
            for p in parts:
                into[p.id] = node.id
                del self.nodes[p.id]
                for role, got in self.badges.pop(p.id, {}).items():
                    self.badges[node.id][role] |= got
            self.nodes[node.id] = node
        if not into:
            return
        old, self.wiring = self.wiring, Wiring()
        for b in old.bundles.values():
            a, z = into.get(b.a, b.a), into.get(b.b, b.b)
            if a != z:
                if b.ab:
                    self.wiring.add(a, z, "", sum(b.ab.values()))
                if b.ba:
                    self.wiring.add(z, a, "", sum(b.ba.values()))
        self.mod.notes.append("Registers that feed each other in a loop, such as a state "
                              "machine and its counters, are drawn as one box.")

    def finish(self) -> Module:
        for nid, roles in self.badges.items():
            if nid in self.nodes:
                self.nodes[nid].clocks = sorted(roles["clock"])
                self.nodes[nid].resets = sorted(roles["reset"])
        self.mod.nodes = list(self.nodes.values())
        self.mod.bundles = self.wiring.result()
        return self.mod


def _start(flat: Flat, path: InstPath, key: str, where: InstPath) -> Module:
    raw = flat.modules.get(key, {})
    mod = Module(key, module_label(key, raw) if raw else ".".join(path) or key,
                 src=str(raw.get("attributes", {}).get("src", "")).split("|")[0],
                 params={plain(k): str(v) for k, v in
                         (raw.get("parameter_default_values") or {}).items()},
                 paths=[where])
    mod.ports = [Port(p, s["direction"], len(s["bits"]))
                 for p, s in raw.get("ports", {}).items()]
    return mod


def build_blocks(flat: Flat, ctl: Control, path: InstPath, key: str, where: InstPath,
                 totals: dict[InstPath, dict[str, int]]) -> Module:
    """The module at ``path`` of ``flat`` as instances, memories and local logic.

    ``where`` is its place in the whole design; it differs from ``path`` when ``flat``
    holds just this module.
    """
    n = len(path)
    children = [p for p in flat.instances if len(p) == n + 1 and p[:n] == path]
    mod = _start(flat, path, key, where)
    mod.children, mod.leaf = len(children), not children
    b = _Builder(flat, ctl, path, mod)
    local = [ci for ci, c in enumerate(flat.cells) if c.owner == path and c.kind != "box"]
    mod.cells = len(local)
    if mod.leaf:
        return mod
    b.add_instances(children, where, totals)
    loose = []
    for ci in local:
        if flat.cells[ci].kind == "mem":
            b.add_memory(ci)
        elif ci not in ctl.cells:
            loose.append(ci)
    if loose:
        b.add_logic(loose)
    b.wire_blocks()
    return b.finish()


def build_registers(flat: Flat, ctl: Control, key: str, where: InstPath) -> Module:
    """A module without instances as registers, memories and ports."""
    mod = _start(flat, (), key, where)
    mod.leaf, mod.cells = True, len(flat.cells)
    b = _Builder(flat, ctl, (), mod)
    regs = []
    for ci, c in enumerate(flat.cells):
        if c.kind == "mem":
            b.add_memory(ci)
        elif c.kind in ("ff", "latch"):
            regs.append(ci)
    b.add_registers(regs)
    b.wire_registers()
    b.merge_loops()
    return b.finish()


def local_control(whole: Flat, ctl: Control, path: InstPath, local: Flat) -> Control:
    """The clocks and resets of the whole design, seen from the module at ``path``."""
    out = Control()
    here = whole.scope.get(path, {})
    for bit, w in local.scope[()].items():
        g = here.get(bit)
        if g in ctl.clocks:
            out.clocks.add(w)
        if g in ctl.resets:
            out.resets.add(w)
    both = out.clocks | out.resets
    for ci, c in enumerate(local.cells):
        if (c.type in FOLLOW or is_buffer(c.type)) and all(
                b in both for _, bits in c.pins.values() for b in bits if isinstance(b, int)):
            out.cells.add(ci)
    return out

