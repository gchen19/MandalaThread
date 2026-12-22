"""Every cell and wire of a design on one level, with the block that owns each cell.

Clock tracing, register connectivity and the block diagrams all read this view. It is
built from Yosys JSON, hierarchical or flattened. In a flattened netlist the owner is
recovered from the names Yosys gives flattened objects:
``$flatten\\u_soc.\\u_bus.$procdff$12`` and the ``hdlname`` attribute.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

from .netlist_source import InspectError

InstPath = tuple[str, ...]  # an instance path, () for the top module
MAX_INSTANCES = 100_000

_FF = re.compile(r"\$(_?)(sdffce|sdffe|sdff|adffe|adff|aldffe|aldff|dffsre|dffsr|dffe|dff"
                 r"|SDFFCE|SDFFE|SDFF|ALDFFE|ALDFF|DFFSRE|DFFSR|DFFE|DFF|FF|ff)(_\w+)?")
_LATCH = re.compile(r"\$(adlatch|dlatchsr|dlatch|sr|_DLATCH_\w+|_DLATCHSR_\w+)")
STD_CELL = re.compile(r"(sky130_\w+_sc_\w+?__|gf180mcu_\w+_sc_\w+?__|sg13g2_|sg13cmos5l_)(\w+)")
_STD_FF = re.compile(r"(e?s?dff?[a-z]*|dfr?bpq?|sdf[a-z]*|edf[a-z]*|df[a-z]+)(_\d+)?(_\d+)?$")
_STD_LATCH = re.compile(r"(dlx[a-z]*|dlatch\w*|lat[a-z]*|dlh[a-z]*|dll[a-z]*|dlr[a-z]*)(_\d+)*$")
_STD_BUF = re.compile(r"(clk)?(buf|dly\w*|delay\w*)(_\d+)?$|(clkdly|dlymet|dlygate)\w*$|clkbuf\w*$")
_STD_INV = re.compile(r"(clk)?inv(lp)?(_\d+)?$")
STD_CLOCK = re.compile(r"CLK|CLK_N|CLKN|CK|CP|GATE|GATE_N|E")
STD_ASYNC = re.compile(r"RESET_B|SET_B|RN|SETN|RESET|SET|RESETN")
#: word operators whose output bit i depends only on bit i of A and B
_BITWISE = {"$and", "$or", "$xor", "$xnor", "$not", "$buf", "$pos", "$mux", "$pmux",
            "$bwmux", "$bweqx"}
#: cells that pass one signal through, possibly inverted
FOLLOW = {"$not": True, "$buf": False, "$pos": False, "$_NOT_": True, "$_BUF_": False,
           "$logic_not": True, "$reduce_or": False, "$reduce_and": False,
           "$reduce_bool": False}


def plain(name: str) -> str:
    """A design name without Yosys's leading backslash."""
    return name[1:] if name.startswith("\\") else name


def is_std_cell(cell_type: str) -> bool:
    return bool(STD_CELL.match(plain(cell_type)))


def param(cell: dict[str, Any], key: str, default: int = 0) -> int:
    v = cell.get("parameters", {}).get(key, default)
    if isinstance(v, int):
        return v
    try:
        return int(str(v).replace("x", "0").replace("z", "0") or "0", 2)
    except ValueError:
        return default


def cell_kind(cell_type: str) -> str:
    """``ff``, ``latch``, ``mem`` or ``comb``."""
    if cell_type.startswith("$mem"):
        return "mem"
    if _FF.fullmatch(cell_type):
        return "ff"
    if _LATCH.fullmatch(cell_type):
        return "latch"
    m = STD_CELL.match(plain(cell_type))
    if m:
        if _STD_FF.match(m.group(2)):
            return "ff"
        if _STD_LATCH.match(m.group(2)):
            return "latch"
    return "comb"


def split_flat_name(name: str) -> InstPath:
    """Instance path of a cell that Yosys flattened.

    ``$flatten\\u_soc.\\u_cpu.$procdff$12`` belongs to ``("u_soc", "u_cpu")``.
    """
    if not name.startswith("$flatten\\"):
        return ()
    parts, rest = [], name[len("$flatten"):]
    while rest.startswith("\\"):
        m = re.search(r"\.(?=[\\$])", rest)
        if not m:
            break
        parts.append(rest[1:m.start()])
        rest = rest[m.end():]
    return tuple(parts)


def is_buffer(cell_type: str) -> bool:
    """A library buffer or inverter."""
    m = STD_CELL.match(plain(cell_type))
    return bool(m and (_STD_BUF.match(m.group(2)) or _STD_INV.match(m.group(2))))


def module_label(name: str, mod: dict[str, Any]) -> str:
    """The name in the source; parameterized modules get a mangled one in Yosys."""
    hdl = mod.get("attributes", {}).get("hdlname")
    if hdl:
        return plain(str(hdl))
    m = re.match(r"\$paramod(?:\$[0-9a-f]+)?\\([^\\]+)", name)
    return m.group(1) if m else plain(name)


@dataclass
class Cell:
    owner: InstPath
    name: str
    type: str
    kind: str  # ff, latch, mem, comb, box (a macro or another module without contents)
    pins: dict[str, tuple[str, list[Any]]]  # port -> (direction, wires or constants)
    raw: dict[str, Any]
    mem_bits: int = 0

    @property
    def width(self) -> int:
        """Stored bits, for registers and memories."""
        if self.kind == "mem":
            return self.mem_bits
        for pin in ("Q", "Q_N"):
            if pin in self.pins:
                return len(self.pins[pin][1])
        return 0

    def wires(self, *pins: str) -> list[int]:
        return [b for p in pins if p in self.pins for b in self.pins[p][1] if isinstance(b, int)]

    def outputs(self) -> Iterable[tuple[str, int, int]]:
        for p, (d, bits) in self.pins.items():
            if d != "input":
                for i, b in enumerate(bits):
                    if isinstance(b, int):
                        yield p, i, b


@dataclass
class NetName:
    owner: InstPath
    name: str
    index: int
    width: int
    rank: int  # lower is better: ports and declared names before generated ones

    @property
    def local(self) -> str:
        return self.name if self.width == 1 else f"{self.name}[{self.index}]"

    @property
    def full(self) -> str:
        return ".".join((*self.owner, self.local))


class Flat:
    """All cells and wires of a design, joined across module boundaries.

    With ``opaque`` the instances of the top module stay closed boxes, and only its own
    wires are read. ``split`` takes the block of a cell or net from its name. That is for
    flattened netlists; in RTL such a name only holds the scopes of generate blocks.
    """

    def __init__(self, modules: dict[str, Any], top: str, opaque: bool = False,
                 split: bool = True) -> None:
        self.opaque = opaque
        self.split = split
        #: instance path -> bit number in the JSON -> wire
        self.scope: dict[InstPath, dict[int, int]] = {}
        self.modules = modules
        self.top = top
        self.cells: list[Cell] = []
        self.instances: dict[InstPath, str] = {(): top}
        self._parent: list[int] = []
        self._names: list[tuple[int, NetName]] = []
        self._sized: set[str] = set()
        #: types of cells whose pins have no direction, so that their wires are unknown
        self.undirected: set[str] = set()
        ports: dict[str, list[Any]] = {}
        self._visit(top, (), ports, 0)
        self._settle(ports)

    # building

    def _new(self) -> int:
        self._parent.append(len(self._parent))
        return len(self._parent) - 1

    def _find(self, a: int) -> int:
        p = self._parent
        while p[a] != a:
            p[a] = p[p[a]]
            a = p[a]
        return a

    def _visit(self, name: str, path: InstPath, bound: dict[str, list[Any]], depth: int) -> None:
        if depth > 60:
            raise InspectError("the hierarchy is deeper than 60 levels; is it recursive?")
        if len(self.instances) > MAX_INSTANCES:
            raise InspectError(f"the design has more than {MAX_INSTANCES} instances")
        mod = self.modules[name]
        wires = self.scope[path] = {}

        def wire(b: Any) -> Any:
            if not isinstance(b, int):
                return b
            if b not in wires:
                wires[b] = self._new()
            return wires[b]

        for port, spec in mod.get("ports", {}).items():
            outer = bound.get(port)
            inner = [wire(b) for b in spec["bits"]]
            if outer is None:
                bound[port] = inner
                continue
            for a, b in zip(inner, outer):
                if isinstance(a, int) and isinstance(b, int):
                    self._parent[self._find(a)] = self._find(b)
        ports = mod.get("ports", {})
        for net, spec in mod.get("netnames", {}).items():
            hdl = spec.get("attributes", {}).get("hdlname")
            words = str(hdl).split(" ") if hdl and self.split else []
            owner, local = path, plain(net)
            if len(words) > 1:
                owner, local = path + tuple(plain(w) for w in words[:-1]), words[-1]
            rank = 9 if spec.get("hide_name") or net.startswith("$") else (
                1 if net in ports else 2)
            width = len(spec["bits"])
            for i, b in enumerate(spec["bits"]):
                if isinstance(b, int):
                    # A flattened netlist splits "count" into nets named "count[3]".
                    self._names.append((wire(b), NetName(owner, local, i, width, rank)))
        for cname, c in mod.get("cells", {}).items():
            ctype = c["type"]
            child = self.modules.get(ctype)
            dirs = c.get("port_directions") or {
                p: s["direction"] for p, s in (child or {}).get("ports", {}).items()}
            pins = {p: (dirs.get(p, "unknown"), [wire(b) for b in bits])
                    for p, bits in c.get("connections", {}).items()}
            hdl = c.get("attributes", {}).get("hdlname")
            if not self.split:
                inst = path + (plain(cname),)
            elif hdl and " " in str(hdl):
                inst = path + tuple(plain(w) for w in str(hdl).split(" "))
            else:
                inst = path + split_flat_name(cname) + (plain(cname),)
            library = is_std_cell(ctype)
            if child is not None and not (self.opaque or library or is_blackbox(child)):
                self.instances[inst] = ctype
                self._visit(ctype, inst, {p: b for p, (_, b) in pins.items()}, depth + 1)
                continue
            kind = cell_kind(ctype)
            if not library and (child is not None or (
                    kind == "comb" and not ctype.startswith("$"))):
                kind = "box"
                self.instances[inst] = ctype
            cell = Cell(inst[:-1], inst[-1], ctype, kind, pins, c)
            if any(d == "unknown" for d, _ in pins.values()):
                self.undirected.add(plain(ctype))
            if kind == "mem":
                self._size_memory(cell, mod)
            self.cells.append(cell)

    def _size_memory(self, c: Cell, mod: dict[str, Any]) -> None:
        """Count a memory's bits once. Before ``memory_collect`` each read and write port
        is a cell of its own, and the size is in the module's memory table."""
        size, width = param(c.raw, "SIZE"), param(c.raw, "WIDTH")
        if not size:
            memid = str(c.raw.get("parameters", {}).get("MEMID", ""))
            if memid in self._sized:
                return
            self._sized.add(memid)
            table = mod.get("memories", {})
            spec = table.get(memid) or table.get(plain(memid)) or {}
            size, width = int(spec.get("size", 0)), int(spec.get("width", 0))
        c.mem_bits = size * width

    def _settle(self, ports: dict[str, list[Any]]) -> None:
        """Replace every wire by its representative, then index drivers and loads."""
        find = self._find
        for wires in self.scope.values():
            for bit, w in wires.items():
                wires[bit] = find(w)
        self.names: dict[int, list[NetName]] = defaultdict(list)
        for w, n in self._names:
            self.names[find(w)].append(n)
        self._names = []
        #: instance path -> port -> bit -> wire
        self.port_wires: dict[InstPath, dict[str, dict[int, int]]] = {}
        for w, names in self.names.items():
            for n in names:
                if n.rank == 1:
                    self.port_wires.setdefault(n.owner, {}).setdefault(n.name, {})[n.index] = w
        drivers: dict[int, list[tuple[int, str, int]]] = defaultdict(list)
        self.loads: dict[int, list[tuple[int, str, int]]] = defaultdict(list)
        for ci, c in enumerate(self.cells):
            for p, (d, bits) in c.pins.items():
                bits[:] = [find(b) if isinstance(b, int) else b for b in bits]
                for i, b in enumerate(bits):
                    if isinstance(b, int):
                        if d == "input":
                            self.loads[b].append((ci, p, i))
                        elif d == "output":
                            drivers[b].insert(0, (ci, p, i))
                        elif d == "inout":
                            drivers[b].append((ci, p, i))
        #: the driver of a wire: an output pin if there is one, else an inout pin
        self.driver = {w: found[0] for w, found in drivers.items()}
        #: all drivers of a wire that has several, such as a tri-state bus
        self.shared = {w: found for w, found in drivers.items() if len(found) > 1}
        self.inputs: dict[int, tuple[str, int]] = {}
        self.outputs: dict[int, list[tuple[str, int]]] = defaultdict(list)
        for port, spec in self.modules[self.top].get("ports", {}).items():
            for i, b in enumerate(ports.get(port, [])):
                if isinstance(b, int):
                    b = find(b)
                    if spec["direction"] != "output":
                        self.inputs.setdefault(b, (port, i))
                    if spec["direction"] != "input":
                        self.outputs[b].append((port, i))

    # queries

    def name(self, wire: int, under: InstPath = ()) -> Optional[NetName]:
        """The best name of a wire, preferring one declared right in ``under``."""
        names = self.names.get(wire)
        if not names:
            return None
        n = len(under)
        return min(names, key=lambda x: (x.rank == 9, x.owner != under, x.owner[:n] != under,
                                         len(x.owner), x.rank, -x.width, x.name))

    def follow(self, wire: int, limit: int = 1000) -> tuple[int, bool, list[int], list[int]]:
        """Go back through buffers and inverters. Returns the root wire, whether the
        signal was inverted, and the wires and cells passed on the way. ``limit`` stops
        after that many cells."""
        inverted, wires, cells = False, [wire], []
        while len(cells) < limit and wire not in self.inputs and wire in self.driver:
            ci, _, i = self.driver[wire]
            c = self.cells[ci]
            m = STD_CELL.match(plain(c.type))
            if c.type in FOLLOW:
                bits = c.pins.get("A", ("", []))[1]
                if c.type in ("$not", "$buf", "$pos"):
                    bits = bits[i:i + 1]
                flips = FOLLOW[c.type]
            elif m and is_buffer(c.type):
                bits = [b for d, bs in c.pins.values() if d == "input" for b in bs]
                flips = bool(_STD_INV.match(m.group(2)))
            else:
                break
            if len(bits) != 1 or not isinstance(bits[0], int) or bits[0] in wires:
                break
            wire = bits[0]
            inverted ^= flips
            wires.append(wire)
            cells.append(ci)
        return wire, inverted, wires, cells

    def sources(self) -> Callable[[int], int]:
        """What feeds a wire through logic alone, as a bit set.

        Bit ``i`` stands for ``self.cells[i]`` (a register, memory or box), and bit
        ``len(cells) + j`` for input port ``j`` in ``input_ports``. Loops in the logic
        are handled by treating each strongly connected group as one node.
        """
        n = len(self.cells)
        self.input_ports = [p for p, s in self.modules[self.top].get("ports", {}).items()
                            if s["direction"] != "output"]
        port_bit = {p: n + j for j, p in enumerate(self.input_ports)}
        memo: dict[int, int] = {}

        def step(v: int) -> tuple[int, list[int]]:
            """(own sources, wires or cells to go on with). Cells are ~index."""
            if v < 0:
                c = self.cells[~v]
                return 0, [b for d, bs in c.pins.values() if d == "input"
                           for b in bs if isinstance(b, int)]
            if v in self.inputs:
                return 1 << port_bit[self.inputs[v][0]], []
            if v in self.shared:
                own, more = 0, []
                for ci, _, _ in self.shared[v]:
                    if self.cells[ci].kind == "comb":
                        more.append(~ci)
                    else:
                        own |= 1 << ci
                return own, more
            if v not in self.driver:
                return 0, []
            ci, _, i = self.driver[v]
            c = self.cells[ci]
            if c.kind == "mem":
                if param(c.raw, "RD_CLK_ENABLE") or param(c.raw, "CLK_ENABLE"):
                    return 1 << ci, []
                return 1 << ci, c.wires("RD_ADDR", "RD_EN", "ADDR", "EN")
            if c.kind != "comb":
                return 1 << ci, []
            if c.type in _BITWISE:
                width = len(c.pins["Y"][1])
                bits = []
                for p, (d, bs) in c.pins.items():
                    if d != "input":
                        continue
                    if p == "S" and c.type != "$bwmux":
                        bits += bs
                    elif i < len(bs):
                        bits += bs[i::width]
                    elif param(c.raw, f"{p}_SIGNED"):  # sign extension repeats the top bit
                        bits += bs[-1:]
                return 0, [b for b in bits if isinstance(b, int)]
            return 0, [~ci]

        def solve(start: int) -> int:
            """Tarjan's algorithm without recursion."""
            index: dict[int, int] = {}
            low: dict[int, int] = {}
            acc: dict[int, int] = {}
            stack: list[int] = []
            on: set[int] = set()
            work: list[tuple[int, list[int], int]] = []

            def enter(v: int) -> None:
                index[v] = low[v] = len(index)
                acc[v], succ = step(v)
                stack.append(v)
                on.add(v)
                work.append((v, succ, 0))

            enter(start)
            while work:
                v, succ, k = work.pop()
                if k < len(succ):
                    work.append((v, succ, k + 1))
                    w = succ[k]
                    if w in memo:
                        acc[v] |= memo[w]
                    elif w not in index:
                        enter(w)
                    elif w in on:
                        low[v] = min(low[v], index[w])
                    continue
                if low[v] == index[v]:
                    group = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        group.append(w)
                        if w == v:
                            break
                    total = 0
                    for w in group:
                        total |= acc[w]
                    for w in group:
                        memo[w] = total
                    result = total
                else:
                    result = acc[v]
                if work:
                    u = work[-1][0]
                    low[u] = min(low[u], low[v])
                    acc[u] |= result
            return memo[start]

        return lambda w: memo[w] if w in memo else solve(w)


def is_blackbox(mod: dict[str, Any]) -> bool:
    a = mod.get("attributes", {})
    return "blackbox" in a or "whitebox" in a
