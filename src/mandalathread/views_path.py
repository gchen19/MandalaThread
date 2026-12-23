"""Explain one timing path: which blocks it runs through and where the time goes.

The path comes from OpenROAD's ``report_checks`` table, cell by cell. Which block a cell
belongs to is a question of names, because LibreLane flattens the design:

* a cell whose output net has a name from the RTL belongs to the block that drives that
  net, as the run's word-level netlist or the register's source line shows (``named``).
  If neither does, the block that declares the net is only ``likely``: the net may be an
  input of it;
* a buffer that the flow inserted belongs with the signal it repeats (``buffer``);
* any other cell came out of logic optimization, which works across block borders. If
  every named signal that feeds it and every named signal it feeds is in one block, it is
  ``likely`` there. Otherwise the block is unknown, and the answer says between
  which blocks it lies.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from .gates import counts_for_signoff
from .ingest import failing_paths_from_run, find_report_checks, newest_timing
from .models import TimingPath
from .netlist_flat import STD_CELL, Flat, InstPath, is_buffer
from .netlist_source import InspectError, read_netlist, run_netlist
from .runstate import find_runs, is_step_name, load_json, looks_like_run
from .timing_paths import parse_failing_paths, parse_paths

_F = r"-?\d+(?:\.\d+)?"
_PIN_ROW = re.compile(rf"^(?P<num>(?:\s+{_F})*)\s+[\^v]\s+(?P<pin>\S+)\s+\((?P<cell>\S+)\)\s*$")
_NET_ROW = re.compile(r"^\s+(\S+) \(net(?:, .*)?\)\s*$")
_ROW = re.compile(  # an ideal clock edge has a slew in front of the delay
    rf"^\s*(?:(?:{_F}\s+)?(?P<delay>{_F}))?\s+(?P<time>{_F})\s+(?:[\^v]\s+)?"
    r"(?P<what>[a-z].*)$")
_CORNER = re.compile(r"^=+ (\S+) Corner =+\s*$", re.M)
#: one instance, on the text between two semicolons
_CELL = re.compile(r"^[ \t]*([\w$]+)\s+(\\\S+|[\w$]+)\s*\(\s*(\.[^;]*)\)\Z", re.M)
_PIN = re.compile(r"\.(\w+)\s*\(([^()]*)\)")
_OUTPUT_PIN = re.compile(r"X|Y|Z|ZN|Q|QN|Q_N|CO|CON|COUT|COUT_N|SUM|GCLK|HI|LO|L_HI|L_LO")
MAX_CONE = 3000


@dataclass
class Stage:
    cell: str
    type: str
    net: str
    delay_ns: float  # through the cell
    wire_ns: float  # on the wire in front of it
    at_ns: float  # when its output switches
    fanout: Optional[int] = None
    block: Optional[str] = None  # instance path, "" for the top module, None if unknown
    basis: str = "unknown"  # named, buffer, likely, port or unknown
    between: list[str] = field(default_factory=list)  # for unknown: blocks around it
    inserted: bool = False  # a buffer that is not in the RTL
    x_um: Optional[float] = None
    y_um: Optional[float] = None


@dataclass
class PathTable:
    """The numbers of one ``report_checks`` block."""

    stages: list[Stage]
    launch_ns: float = 0.0  # clock arrival at the first register, or input delay
    arrival_ns: Optional[float] = None
    required_ns: Optional[float] = None
    capture_edge_ns: Optional[float] = None  # the period, unless an edge or cycle is skipped
    setup_ns: Optional[float] = None
    uncertainty_ns: Optional[float] = None
    end_wire_ns: float = 0.0
    check: str = "setup"  # or "recovery": a reset released too close to the clock edge


def parse_table(text: str, path: TimingPath) -> Optional[PathTable]:
    """The table of ``path`` in a report, matched by its end points and slack."""
    for block in re.split(r"(?m)^(?=Startpoint: )", text)[1:]:
        found = parse_paths(block)
        if found and (found[0].startpoint, found[0].endpoint, round(found[0].slack_ns, 4)) == (
                path.startpoint, path.endpoint, round(path.slack_ns, 4)):
            return _read_table(block, path)
    return None


def _read_table(block: str, path: TimingPath) -> PathTable:
    out = PathTable([])
    if re.search(r"(?m)^Endpoint: .*\(recovery check", block):
        out.check = "recovery"
    started = arrived = False
    wire = 0.0
    for line in block.splitlines():
        m = _PIN_ROW.match(line)
        if m and not arrived:
            nums = [float(v) for v in m.group("num").split()]
            inst, _, _ = m.group("pin").rpartition("/")
            inst = inst or m.group("pin")
            if len(nums) >= 4:  # a driver: (fanout) cap slew delay time
                if not started and inst != path.startpoint:
                    continue
                started = True
                out.stages.append(Stage(
                    inst, "" if m.group("cell") in ("in", "out") else m.group("cell"), "",
                    nums[-2], wire, nums[-1], int(nums[0]) if len(nums) == 5 else None))
                wire = 0.0
            elif len(nums) >= 2:  # a load: slew delay time
                wire = nums[-2]
                if not started and inst == path.startpoint:
                    out.launch_ns = nums[-1]
                    wire = 0.0
            continue
        m = _NET_ROW.match(line)
        if m and not arrived:
            if started and not out.stages[-1].net:
                out.stages[-1].net = m.group(1)
            continue
        m = _ROW.match((" " if line[:1].isspace() else "") + line.strip())
        if not m:
            continue
        what, delay, time = m.group("what"), m.group("delay"), float(m.group("time"))
        if what == "data arrival time" and out.arrival_ns is None:
            arrived, out.arrival_ns, out.end_wire_ns = True, time, wire
        elif what == "data required time" and out.required_ns is None:
            out.required_ns = time
        elif not arrived and what == "input external delay":
            out.launch_ns = time
        elif arrived and what.endswith("edge)") and out.capture_edge_ns is None and delay:
            out.capture_edge_ns = time
        elif arrived and what == "clock uncertainty" and delay:
            out.uncertainty_ns = abs(float(delay))
        elif arrived and re.match(r"library (setup|recovery)", what) and delay:
            out.setup_ns = abs(float(delay))
    return out


# --- owners ---------------------------------------------------------------------------------


def _plain(name: str) -> str:
    """One spelling for Verilog's ``\\a.b [3]``, JSON's ``a.b`` and STA's ``a.b[3]``."""
    return name.strip().lstrip("\\").replace("\\", "").replace(" ", "")


class Owners:
    """Finds the block of a cell in the run's flattened standard-cell netlist."""

    def __init__(self, run: Path) -> None:
        self.net_block: dict[str, InstPath] = {}
        self.blocks: set[str] = set()
        self.cells: dict[str, tuple[str, list[str], list[str]]] = {}  # type, inputs, outputs
        self.driver: dict[str, str] = {}
        self.loads: dict[str, list[str]] = defaultdict(list)
        self.synthesized: set[str] = set()
        self._src_block: dict[str, set[InstPath]] = defaultdict(set)
        self._net_src: dict[str, str] = {}
        header = run_netlist(run, ("-yosys-jsonheader/*.h.json",))
        if header:
            self._read_header(header)
        mapped = run_netlist(run, ("-yosys-synthesis/*.nl.v.json",))
        if mapped and self._src_block:
            self._read_register_sources(mapped)
        nets = sorted(run.glob("*-yosys-synthesis/*.nl.v"))
        if nets:
            self.synthesized = set(self._read_verilog(nets[-1]))
        steps = [p for p in run.glob("*-*/*.nl.v") if "yosys" not in p.parent.name]
        last = sorted(run.glob("final/nl/*.nl.v")) or sorted(
            steps, key=lambda p: int(p.parent.name.split("-")[0])
            if p.parent.name.split("-")[0].isdigit() else -1)
        for path in last[-1:] or nets[-1:]:
            self.cells = self._read_verilog(path)
        for name, (_, inputs, outputs) in self.cells.items():
            for n in outputs:
                self.driver[n] = name
            for n in inputs:
                self.loads[n].append(name)

    def _read_header(self, path: Path) -> None:
        from .netlist import recovered_flat

        try:
            flat = recovered_flat(read_netlist(path)["modules"])
        except InspectError:
            return
        self._index(flat)
        self.blocks = {".".join(p) for p in flat.instances if p}

    def _index(self, flat: Flat) -> None:
        for c in flat.cells:
            src = c.raw.get("attributes", {}).get("src")
            if src and c.kind in ("ff", "latch", "mem"):
                self._src_block[src].add(c.owner)
        for wire, names in flat.names.items():
            drv = flat.driver.get(wire)
            if drv is None:
                continue
            cell = flat.cells[drv[0]]
            owner = cell.owner + (cell.name,) if cell.kind == "box" else cell.owner
            for n in names:
                if n.rank != 9:
                    self.net_block[n.full] = owner
                    if n.width == 1:
                        self.net_block[f"{n.full}[0]"] = owner

    def _read_register_sources(self, path: Path) -> None:
        """Registers keep the source line of their ``always`` block through synthesis."""
        try:
            modules = read_netlist(path)["modules"]
        except InspectError:
            return
        for mod in modules.values():
            by_bit = {}
            for c in mod.get("cells", {}).values():
                src = c.get("attributes", {}).get("src")
                for pin in ("Q", "Q_N") if src else ():
                    for b in c.get("connections", {}).get(pin, []):
                        by_bit[b] = src
            for name, spec in mod.get("netnames", {}).items() if by_bit else ():
                for i, b in enumerate(spec["bits"]):
                    if b in by_bit and not spec.get("hide_name"):
                        self._net_src[_plain(name)] = by_bit[b]
                        self._net_src[f"{_plain(name)}[{i}]"] = by_bit[b]

    def _read_verilog(self, path: Path) -> dict[str, tuple[str, list[str], list[str]]]:
        out = {}
        text = path.read_text(encoding="utf-8", errors="replace")
        for statement in text.split(";")[:-1]:
            statement = statement.rstrip()
            m = _CELL.search(statement) if statement.endswith(")") else None
            if not m or m.group(1) in ("module", "assign"):
                continue
            inputs, outputs = [], []
            for pin, net in _PIN.findall(m.group(3)):
                net = net.strip()
                if net and "'" not in net:
                    # sky130's mux select is called S, its adder's sum too.
                    is_out = bool(_OUTPUT_PIN.fullmatch(pin)) or (
                        pin == "S" and bool(re.search(r"add[hf]|_(h|f)a_", m.group(1))))
                    (outputs if is_out else inputs).append(_plain(net))
            out[_plain(m.group(2))] = (m.group(1), inputs, outputs)
        return out

    def of_net(self, net: str) -> Optional[tuple[str, bool]]:
        """(block that drives a net named in the RTL, whether that is certain). None for a
        generated name."""
        net = _plain(net)
        base = re.sub(r"(\[\d+\])+$", "", net)
        for name in (net, base):
            if name in self.net_block:
                return ".".join(self.net_block[name]), True
        declared = None
        parts = net.split(".")
        for i in range(len(parts) - 1, 0, -1):
            if ".".join(parts[:i]) in self.blocks:
                declared = ".".join(parts[:i])
                break
        owners = {".".join(p) for p in self._src_block.get(self._net_src.get(net, ""), ())}
        if len(owners) > 1 and declared:  # one source line, several instances
            owners = {o for o in owners if (o + ".").startswith(declared + ".")}
        if len(owners) == 1:
            return owners.pop(), True
        return (declared, False) if declared else None

    def of_register(self, cell: str) -> Optional[tuple[str, str]]:
        """(block, net) of a register, from the net it drives."""
        for net in self.cells.get(cell, ("", [], []))[2]:
            found = self.of_net(net)
            if found:
                return found[0], net
        return None

    def around(self, cell: str) -> tuple[set[str], bool]:
        """The blocks of the first named signals before and after a cell, and whether the
        search saw all of them."""
        blocks: set[str] = set()
        complete = True
        for forward in (False, True):
            seen, todo = {cell}, [cell]
            while todo and len(seen) < MAX_CONE:
                _, inputs, outputs = self.cells.get(todo.pop(), ("", [], []))
                for net in outputs if forward else inputs:
                    named = self.of_net(net)
                    if named:
                        blocks.add(named[0])
                        continue
                    for c in self.loads[net] if forward else [self.driver.get(net)]:
                        if c and c not in seen:
                            seen.add(c)
                            todo.append(c)
            complete &= not todo
        return blocks, complete


def _assign(stages: list[Stage], owners: Owners) -> None:
    last: Optional[Stage] = None
    for s in stages:
        s.inserted = bool(owners.synthesized) and s.type != "" and \
            _plain(s.cell) not in owners.synthesized
        found = owners.of_net(s.net) if s.net else None
        if not s.type:
            s.basis = "port"
        elif found and not s.inserted:
            s.block, s.basis = found[0], "named" if found[1] else "likely"
        elif s.inserted and is_buffer(s.type) and last is not None:
            s.block, s.basis, s.between = last.block, "buffer", list(last.between)
        else:
            blocks, complete = owners.around(_plain(s.cell))
            if complete and len(blocks) == 1:
                s.block, s.basis = next(iter(blocks)), "likely"
            else:
                s.between = sorted(blocks)
        last = s


# --- placement --------------------------------------------------------------------------------


def _find_def(run: Path) -> Optional[Path]:
    final = sorted(run.glob("final/def/*.def"))
    if final:
        return final[-1]
    best = [p for p in run.glob("*-*/*.def") if p.parent.name.split("-")[0].isdigit()]
    return max(best, key=lambda p: int(p.parent.name.split("-")[0]), default=None)


def read_def(path: Path, wanted: Iterable[str]) -> dict[str, Any]:
    """Die outline and the positions of some cells and pins, in microns."""
    want = set(wanted)
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"UNITS DISTANCE MICRONS (\d+)", text)
    scale = 1.0 / int(m.group(1)) if m else 0.001
    out: dict[str, Any] = {"die": None, "cells": {}}
    m = re.search(r"DIEAREA((?:\s*\(\s*-?\d+\s+-?\d+\s*\))+)", text)
    if m:
        pts = [(int(a), int(b)) for a, b in re.findall(r"(-?\d+)\s+(-?\d+)", m.group(1))]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        out["die"] = [round(v * scale, 3) for v in (min(xs), min(ys), max(xs), max(ys))]
    for m in re.finditer(r"^\s*- (\S+) [^;]*?\+ (?:PLACED|FIXED|FIRM|COVER) \( (-?\d+) (-?\d+) \)",
                         text, re.M):
        name = _plain(m.group(1))
        if name in want:
            out["cells"].setdefault(name, (round(int(m.group(2)) * scale, 3),
                                           round(int(m.group(3)) * scale, 3)))
    return out


# --- entry point ------------------------------------------------------------------------------


def _ns(v: Optional[float]) -> Optional[float]:
    return None if v is None else round(v, 3)


def find_run(path: str | Path) -> Path:
    """The run at ``path``, or the newest one below it."""
    path = Path(path)
    if looks_like_run(path):
        return path
    runs = find_runs(path)
    if not runs:
        raise InspectError(f"{path} is not a LibreLane run and holds none")
    return runs[-1]


def _corner(rpt: Path) -> Optional[str]:
    m = _CORNER.search(rpt.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else None


def _corner_notes(run: Path, step: Path, resolved: dict[str, Any], corner: Optional[str],
                  failing: bool) -> list[str]:
    """What the verdict on one corner does not say about the others."""
    notes = []
    if "staprepnr" in step.name:
        notes.append(f"This timing is from before placement ({step.name}). Wire delays are not "
                     "in it yet.")
    elif "stapostpnr" not in step.name and step != run:
        notes.append(f"This is the last timing analysis of the run ({step.name}). It is an "
                     "estimate, and there is no sign-off timing.")
    others = [] if failing else [r for r in find_report_checks(run) if step not in r.parents]
    early = [(p.slack_ns, c) for r in others if (c := _corner(r)) and c != corner
             for p in parse_failing_paths(r.read_text(encoding="utf-8", errors="replace"))[:1]]
    if early:
        slack, where = min(early)
        notes.append(f"An earlier step reported a miss of {-slack:.3g} ns at corner {where}. "
                     "That corner was not analysed again.")
    if failing and corner and not counts_for_signoff(
            corner, "SETUP_VIOLATION_CORNERS", resolved):
        notes.append(f"The flow does not enforce setup at {corner}, so this miss does not "
                     "fail the run by itself.")
    return notes


def _select(run: Path, index: int) -> tuple[TimingPath, int, bool, Path, list[str]]:
    resolved = load_json(run / "resolved.json")
    step, reports = newest_timing(run)
    paths = failing_paths_from_run(step, resolved)
    failing = bool(paths)
    if not reports:
        raise InspectError(f"{run} has no timing report (report_checks). The run stopped "
                           "before timing analysis, or its reports were not kept")
    if not failing:
        for rpt in reports:  # nothing fails: the tightest path is still worth a look
            for p in parse_paths(rpt.read_text(encoding="utf-8", errors="replace")):
                if p.delay_type == "max":
                    p.corner = rpt.parent.name
                    paths.append(p)
        paths.sort(key=lambda p: p.slack_ns)
    if not paths:
        raise InspectError(f"the timing reports of {run} list no setup path")
    if not 0 <= index < len(paths):
        raise InspectError(f"path {index} does not exist; the reports list {len(paths)}")
    p = paths[index]
    for rpt in reports:
        if (p.corner in (None, rpt.parent.name) or is_step_name(rpt.parent.name)) and any(
                (q.startpoint, q.endpoint, q.slack_ns) == (p.startpoint, p.endpoint, p.slack_ns)
                for q in parse_paths(rpt.read_text(encoding="utf-8", errors="replace"))):
            p.corner = _corner(rpt) or (p.corner if rpt.parent.parent == step else None)
            return p, len(paths), failing, rpt, _corner_notes(run, step, resolved, p.corner,
                                                              failing)
    raise InspectError("the path is no longer in the timing reports")


def explain_path(run_dir: str | Path, index: int = 0) -> dict[str, Any]:
    """Setup path number ``index`` (0 is the worst) as blocks, stages, delays and places."""
    run = find_run(run_dir)
    path, count, failing, rpt, notes = _select(run, index)
    table = parse_table(rpt.read_text(encoding="utf-8", errors="replace"), path)
    if table is None or not table.stages:
        raise InspectError(f"cannot read the path table in {rpt.relative_to(run)}")
    stages = table.stages
    owners = Owners(run)
    _assign(stages, owners)

    if not owners.net_block:
        notes.append("The run has no usable word-level netlist, so blocks are not known.")
    known = [s for s in stages if s.block is not None]
    logic = [s for s in stages if s.type]
    if owners.net_block and not owners.blocks:
        notes.append("The design has a single block, so the path cannot be split by block.")
    elif owners.net_block and not owners.cells:
        notes.append("The run's gate-level netlist is not here, so only cells that drive a "
                     "named net can be assigned to a block.")
    elif owners.net_block and len(known) < len(logic):
        notes.append(f"The block of {len(logic) - len(known)} of {len(logic)} cells is not "
                     "known: synthesis merged that logic across block borders.")

    die = None
    def_file = _find_def(run)
    start, end = _plain(path.startpoint), _plain(path.endpoint)
    ends: dict[str, Any] = {}
    if def_file is not None:
        got = read_def(def_file, [_plain(s.cell) for s in stages] + [start, end])
        die, ends = got["die"], got["cells"]
        for s in stages:
            s.x_um, s.y_um = ends.get(_plain(s.cell), (None, None))

    def endpoint(cell: str, desc: str) -> dict[str, Any]:
        reg = owners.of_register(cell)
        out: dict[str, Any] = {"cell": cell, "kind": desc}
        if reg:
            out["block"], out["register"] = reg
        if cell in ends:
            out["x_um"], out["y_um"] = ends[cell]
        return out

    kinds = {"reg2reg": ("register", "register"), "in2reg": ("input port", "register"),
             "reg2out": ("register", "output port"), "in2out": ("input port", "output port"),
             "other": ("", "register" if table.check == "recovery" else "")}
    a, b = kinds.get(path.path_type, ("", ""))
    by_block: dict[str, dict[str, Any]] = {}
    route: list[dict[str, Any]] = []
    for s in stages:
        t = s.delay_ns + s.wire_ns
        name = _block_name(s)
        slot = by_block.setdefault(name, {"block": name, "ns": 0.0, "cells": 0})
        slot["ns"] += t
        slot["cells"] += bool(s.type)
        if not route or route[-1]["block"] != name:
            route.append({"block": name, "ns": 0.0, "cells": 0, "stages": 0})
        route[-1]["stages"] += 1
        route[-1]["ns"] += t
        route[-1]["cells"] += bool(s.type)
    for x in [*by_block.values(), *route]:
        x["ns"] = _ns(x["ns"])
    buffers = [s for s in logic if s.inserted and is_buffer(s.type)]
    total = sum(s.delay_ns + s.wire_ns for s in stages) + table.end_wire_ns
    slow = max(stages, key=lambda s: s.delay_ns)
    out = {
        "run": str(run),
        "report": str(rpt.relative_to(run)),
        "corner": path.corner,
        "check": table.check,
        "index": index,
        "paths_listed": count,
        "violated": failing,
        "slack_ns": _ns(path.slack_ns),
        "start": endpoint(start, a),
        "end": endpoint(end, b),
        "arrival_ns": _ns(table.arrival_ns),
        "required_ns": _ns(table.required_ns),
        "capture_edge_ns": _ns(table.capture_edge_ns),
        "launch_ns": _ns(table.launch_ns),
        "setup_ns": _ns(table.setup_ns),
        "path_ns": _ns(total),
        "cells_ns": _ns(sum(s.delay_ns for s in stages)),
        "wires_ns": _ns(sum(s.wire_ns for s in stages) + table.end_wire_ns),
        "inserted_buffers": {"count": len(buffers),
                             "ns": _ns(sum(s.delay_ns + s.wire_ns for s in buffers))},
        "slowest": {"cell": slow.cell, "type": slow.type, "net": slow.net,
                    "ns": _ns(slow.delay_ns), "fanout": slow.fanout},
        "route": route,
        "by_block": sorted(by_block.values(), key=lambda x: -x["ns"]),
        "stages": [{k: (round(v, 3) if isinstance(v, float) else v)
                    for k, v in vars(s).items() if v not in (None, [], "", False)
                    or k in ("block", "delay_ns", "wire_ns")} for s in stages],
        "die_um": die,
        "placement": str(def_file.relative_to(run)) if def_file is not None else None,
        "notes": notes,
    }
    out["summary"] = summarize(out)
    return out


def _block_name(s: Stage) -> str:
    if s.basis == "port":
        return "input port"
    if s.block is not None:
        return s.block or "top module"
    if not s.between:
        return "unknown"
    names = [x or "top module" for x in s.between]
    # Say which blocks it could be, as long as that helps.
    return " or ".join(names) if len(names) == 2 else f"shared by {len(names)} blocks"


def _end_text(e: dict[str, Any]) -> str:
    if "register" in e:
        return f"{e['register']} ({e['cell']})"
    return f"{e['kind']} {e['cell']}".strip()


def summarize(x: dict[str, Any]) -> str:
    """Two or three plain sentences."""
    n = sum(1 for s in x["stages"] if s.get("type"))
    verdict = (f"misses {x['check']} by {-x['slack_ns']:g} ns" if x["violated"]
               else f"meets {x['check']} with {x['slack_ns']:g} ns to spare")
    where = f" at corner {x['corner']}" if x["corner"] else ""
    text = (f"The path from {_end_text(x['start'])} to {_end_text(x['end'])} {verdict}{where}. "
            f"It takes {x['path_ns']:g} ns through {n} cells: {x['cells_ns']:g} ns in cells, "
            f"{x['wires_ns']:g} ns on wires.")
    b = x["inserted_buffers"]
    if b["count"] and b["ns"] >= 0.2 * (x["path_ns"] or 1):
        text += (f" {b['count']} of the cells are buffers that the flow inserted; they take "
                 f"{b['ns']:g} ns.")
    slow = x["slowest"]
    if n > 1 and slow["ns"] >= 0.25 * x["path_ns"] or (slow["fanout"] or 0) >= 100:
        drives = f", which drives {slow['fanout']} inputs," if (slow["fanout"] or 0) > 1 else ""
        text += f" {slow['cell']}{drives} alone takes {slow['ns']:g} ns."
    return text


def library_name(cell_type: str) -> str:
    """``o211a_2`` for ``sky130_fd_sc_hd__o211a_2``."""
    m = STD_CELL.match(cell_type)
    return m.group(2) if m else cell_type
