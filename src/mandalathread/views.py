"""Show a person how a design is built and where a timing path runs through it.

Three functions, all of which return plain dictionaries:

* ``design_overview``: modules, clocks, resets, memories and the main connections;
* ``block_diagram``: a picture of one module as Mermaid, SVG, DOT or an HTML page;
* ``explain_path``: one setup path of a run, cell by cell and block by block.

A path can be a LibreLane run, a design directory or a Yosys JSON netlist.
``netlist_source`` describes how the netlist is found.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from . import render
from .netlist import Design, load_design
from .netlist_blocks import RECOVERED, Module
from .netlist_flat import InstPath, module_label, plain
from .netlist_source import NETLIST, POST_SYNTH, RTL, RUN_HEADER, InspectError, read_info
from .render_svg import matrix_note, picture
from .runstate import load_json
from .views_diagram import Diagram, make_diagram
from .views_path import explain_path

__all__ = ["block_diagram", "design_overview", "explain_path", "register_cli"]

FORMATS = ("mermaid", "svg", "html", "dot")
MAX_MODULES = 40
MAX_LIST = 20
MAX_CONNECTIONS = 60
MAX_PAGE_DIAGRAMS = 12

_SOURCE = {
    RTL: "the RTL",
    RUN_HEADER: "the run's flattened word-level netlist",
    POST_SYNTH: "a standard-cell netlist",
    NETLIST: "a Yosys JSON netlist",
}


def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _where(blocks: dict[str, int]) -> list[str]:
    """The blocks with the most bits first; the empty path is the top module."""
    names = [b or "top module" for b in sorted(blocks, key=lambda b: -blocks[b])]
    return names[:6] + ([f"+{len(names) - 6} more"] if len(names) > 6 else [])


def _areas(design: Design) -> tuple[dict[str, float], str]:
    """Cell area per module and what it covers, if synthesis kept the hierarchy. Usually it
    did not. Newer Yosys versions count the instances inside a module, older ones do not;
    the area of the whole design tells which."""
    got = design.loaded
    if got is None or got.run_dir is None:
        return {}, ""
    for stat in sorted(got.run_dir.glob("*-yosys-synthesis/reports/stat.json"))[-1:]:
        report = load_json(stat)
        modules, whole = report.get("modules"), report.get("design")
        if not isinstance(modules, dict) or not isinstance(whole, dict) or len(modules) < 2:
            continue
        found: dict[str, list[float]] = defaultdict(list)
        for k, m in modules.items():
            if isinstance(m, dict) and isinstance(m.get("area"), (int, float)):
                found[module_label(k, {})].append(float(m["area"]))
        # Variants of one module with other parameters share a label; which is which is lost.
        areas = {k: v[0] for k, v in found.items() if len(v) == 1}
        top = areas.get(design.modules[design.top].label)
        total = whole.get("area")
        if top is None or not isinstance(total, (int, float)):
            continue
        return areas, (" Area is from the synthesis report." if abs(top - total) < 1e-3 * total
                       else " Area is from the synthesis report and leaves out the "
                       "instances inside a module.")
    return {}, ""


def _pins(design: Design) -> list[dict[str, Any]]:
    """What each Tiny Tapeout pin is called and which blocks it reaches."""
    ports = design.flat.modules[design.top].get("ports", {})
    if not {"ui_in", "uo_out", "uio_in", "uio_out", "uio_oe"} <= set(ports):
        return []
    flat = design.flat
    info = read_info(design.loaded.root if design.loaded else None).get("pinout")
    labels = info if isinstance(info, dict) else {}
    # What is a constant in the JSON is missing from the wires.
    wires = flat.port_wires.get((), {})

    def name(owner: InstPath) -> str:
        return ".".join(owner) or "top module"

    def readers(port: str, i: int) -> list[str]:
        w = wires.get(port, {}).get(i)
        found = {name(flat.cells[ci].owner) for ci, _, _ in flat.loads.get(w, [])}
        return sorted(found) + sorted(f"port {p}[{k}]" for p, k in flat.outputs.get(w, []))

    def writer(port: str, i: int) -> tuple[list[str], str]:
        bit = ports[port]["bits"][i]
        if not isinstance(bit, int):
            return [], f"constant {bit}"
        w = wires.get(port, {}).get(i)
        if w in flat.driver:
            return [name(flat.cells[flat.driver[w][0]].owner)], ""
        if w in flat.inputs:
            return ["port {}[{}]".format(*flat.inputs[w])], ""
        return [], "not driven"

    out = []
    for group, width in (("ui", "ui_in"), ("uo", "uo_out"), ("uio", "uio_oe")):
        for i in range(len(ports[width]["bits"])):
            pin = {"pin": f"{group}[{i}]", "label": str(labels.get(f"{group}[{i}]") or "")}
            if group == "ui":
                blocks, state, direction = readers("ui_in", i), "not used", "input"
            elif group == "uo":
                blocks, state = writer("uo_out", i)
                direction = "output"
            else:
                enable = ports["uio_oe"]["bits"][i]
                direction = {"0": "input", "1": "output"}.get(str(enable), "both")
                blocks = readers("uio_in", i) if direction != "output" else []
                state = "not used"
                if direction != "input":
                    more, state = writer("uio_out", i)
                    blocks = sorted({*blocks, *more})
            out.append({**pin, "direction": direction, "blocks": blocks, "state": state})
    return out


def _overview(design: Design, limits: bool = True) -> dict[str, Any]:
    main = design.main
    top = design.modules[design.top]
    areas, area_note = _areas(design)
    modules = []
    for m in design.modules.values():
        path = m.paths[0]
        t = design.totals.get(path, {"ff": 0, "mem": 0, "cells": 0})
        row = {"name": m.label, "instances": len(m.paths), "at": ".".join(path),
               "register_bits": t["ff"], "memory_bits": t["mem"], "cells": t["cells"]}
        if m.label in areas:
            row["area_um2"] = round(areas[m.label], 1)
        modules.append(row)
    # The top first, then by what they hold.
    modules[1:] = sorted(modules[1:], key=lambda m: -(m["register_bits"] + m["memory_bits"]
                                                      + m["cells"] / 1000))
    total = design.totals.get((), {"ff": 0, "mem": 0, "cells": 0})
    clocks = [{"name": c.name, "edge": c.edge, "source": c.source,
               "register_bits": c.ff_bits + c.latch_bits, "memory_bits": c.mem_bits,
               "derived_from": c.parents, "blocks": _where(c.blocks)} for c in design.clocks]
    resets = [{"name": r.name, "kind": r.kind, "active": r.active, "source": r.source,
               "register_bits": r.ff_bits, "blocks": _where(r.blocks)} for r in design.resets]
    crossings = [{"from": c.src_clock, "to": c.dst_clock, "related": c.related,
                  "pairs": c.paths, "examples": c.examples[:3]} for c in design.crossings()]
    memories = sorted(({"name": ".".join((*c.owner, plain(str(
                            c.raw.get("parameters", {}).get("MEMID", c.name))))),
                        "bits": c.mem_bits} for c in design.flat.cells if c.mem_bits),
                      key=lambda m: -m["bits"])
    diagram = _diagram_of(design, main)
    edges = sorted(render.connection_rows(diagram)[0], key=lambda r: -r[2])
    notes = list(design.notes)
    left_out: dict[str, int] = {}

    def cap(key: str, items: list[Any], n: int) -> list[Any]:
        if limits and len(items) > n:
            left_out[key] = len(items) - n
            return items[:n]
        return items

    n_clocks = len({c.name for c in design.clocks})
    blocks = sum(1 for p, t in design.flat.instances.items() if p)
    kinds = {t for p, t in design.flat.instances.items() if p and t != RECOVERED}
    kinds |= {m.key for m in design.modules.values() if m.key != design.top}
    inside = (f"{_count(blocks, 'block')} of {_count(len(kinds), 'module')}"
              if blocks else "A single module")
    summary = (f"{inside}, "
               f"{_count(total['ff'], 'register bit')}, {_count(total['mem'], 'memory bit')}, "
               f"{_count(n_clocks, 'clock')}. Read from {_SOURCE[design.kind]}.")
    if design.kind != RTL and not any(r.kind == "sync" for r in design.resets):
        notes.append("This netlist does not mark synchronous resets. Registers that have one are "
                     "listed as 'none visible'.")
    out: dict[str, Any] = {
        "top": top.label,
        "summary": summary,
        "source": design.kind,
        "main_module": main.label,
        "ports": cap("ports", [{"name": p.name, "direction": p.direction, "width": p.width}
                               for p in top.ports], MAX_CONNECTIONS),
        "modules": cap("modules", modules, MAX_MODULES),
        "size_note": {
            RTL: "Counted before mapping to standard cells, without registers that nothing reads.",
            POST_SYNTH: "Only registers can be assigned to a block in a standard-cell netlist.",
        }.get(design.kind, "Counted in the netlist that was read, before mapping to standard "
                           "cells."),
        "clocks": cap("clocks", clocks, MAX_LIST),
        "resets": cap("resets", resets, MAX_LIST),
        "crossings": cap("crossings", crossings, MAX_LIST),
        "memories": cap("memories", memories, MAX_LIST),
        "connections": [{"from": a, "to": b, "wires": n, "nets": nets}
                        for a, b, n, nets in cap("connections", edges, MAX_CONNECTIONS)],
        "pins": _pins(design),
        "notes": notes,
    }
    if diagram.registers:
        for c in out["connections"]:  # these mean "feeds", there is no net to name
            c.pop("nets")
            c.pop("wires")
    if areas:
        out["size_note"] += area_note
    if left_out:
        out["left_out"] = left_out
        if "modules" in left_out:
            out["modules_left_out"] = left_out["modules"]
    return out


def design_overview(path: str | Path, top: Optional[str] = None) -> dict[str, Any]:
    """What a design consists of. Lists are capped; ``left_out`` says what was cut."""
    return _overview(load_design(path, top))


def _diagram_of(design: Design, mod: Module) -> Diagram:
    notes = []
    if mod.leaf and mod.key in design.flat.modules:
        mod = design.registers(mod)
        if design.kind == RTL:
            notes.append("Registers that nothing reads are removed and not shown.")
    elif mod.leaf:
        notes.append("This block is a leaf of a flattened netlist. Its registers can only be "
                     "drawn from the sources.")
    return make_diagram(mod, notes)


def _module_order(design: Design) -> list[Module]:
    """Modules worth a picture, biggest first, without the wrappers above the main one."""
    main = design.main
    above = {p[:i] for p in main.paths for i in range(len(p))}
    out = [m for m in design.modules.values()
           if m is not main and not (set(m.paths) & above)
           and (not m.leaf or m.key in design.flat.modules)]
    return sorted(out, key=lambda m: -design.totals.get(m.paths[0], {}).get("cells", 0))


def _page(design: Design, module: Optional[str]) -> tuple[str, list[str]]:
    main = design.find_module(module) if module else design.main
    order = [] if module else _module_order(design)
    if module:
        inside = {k for p in main.paths[:1] for q, k in design.flat.instances.items()
                  if q[:len(p)] == p and q != p}
        order = [m for m in _module_order(design)
                 if m is not main and (m.key in inside or RECOVERED in inside
                                       and m.paths[0][:len(main.paths[0])] == main.paths[0])]
    diagrams = [_diagram_of(design, main)]
    for m in order[:MAX_PAGE_DIAGRAMS]:
        d = _diagram_of(design, m)
        if d.edges:
            diagrams.append(d)
    timing, notes = None, []
    if design.loaded is not None and design.loaded.run_dir is not None:
        try:
            timing = explain_path(design.loaded.run_dir)
        except InspectError as e:
            notes.append(f"No timing path: {e}.")
        else:
            _mark(diagrams[0], main, timing)
    overview = _overview(design)
    overview["notes"] += notes
    drawn = {d.module for d in diagrams}
    skipped = sorted({m.label for m in order if m.key not in drawn})
    return render.page(overview, diagrams, skipped, timing), overview["notes"]


def _mark(d: Diagram, mod: Module, timing: dict[str, Any]) -> None:
    """Outline the blocks that the path is known to touch."""
    on = {s["block"] for s in timing["stages"] if s.get("block")}
    on |= {timing[k]["block"] for k in ("start", "end") if timing[k].get("block")}
    for n in mod.nodes:
        full = ".".join((*mod.paths[0], n.label)) if n.kind == "instance" else ""
        if full and any((b + ".").startswith(full + ".") for b in on):
            d.marked.add(n.id)
    if d.marked and not d.too_big:
        d.notes.insert(0, "A red outline marks the blocks that the timing path above is known "
                          "to run through.")


def block_diagram(path: str | Path, top: Optional[str] = None, module: Optional[str] = None,
                  format: str = "mermaid", out: Optional[str | Path] = None) -> dict[str, Any]:
    """Draw a design, or one module of it. ``content`` is the picture; with ``out`` it is
    written there and ``file`` names it. ``notes`` belong next to the picture: they say
    what it leaves out."""
    if format not in FORMATS:
        raise InspectError(f"unknown format {format!r}; use one of {', '.join(FORMATS)}")
    design = load_design(path, top)
    mod = design.find_module(module) if module else design.main
    if format == "html":
        content, notes = _page(design, module)
        d = None
    else:
        d = _diagram_of(design, mod)
        if format == "svg":
            content, notes = picture(d), list(d.notes)
            if d.too_big:
                notes.insert(0, matrix_note(d))
        else:
            content, notes = (render.mermaid if format == "mermaid" else render.dot)(d)
        notes = [*design.notes, *notes]
        if not module and mod.key != design.top:
            notes.insert(0, f"This is the inside of {mod.label}. The modules above it, from "
                            f"{design.modules[design.top].label} down, only wrap it.")
    result: dict[str, Any] = {"top": design.modules[design.top].label, "module": mod.label,
                              "format": format, "source": design.kind, "notes": notes}
    if d is not None:
        result["description"] = d.describe()
    if out is None:
        result["content"] = content
    else:
        Path(out).write_text(content, encoding="utf-8")
        result["file"] = str(out)
    return result


# --- command line -----------------------------------------------------------------------------


def _emit(text: str, out: Optional[str]) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"Wrote {out}")
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


def _overview_text(o: dict[str, Any]) -> str:
    lines = [f"{o['top']}: {o['summary']}"]
    lines += [f"Note: {n}" for n in o["notes"]]
    if o["main_module"] != o["top"]:
        lines.append(f"The structure starts in {o['main_module']}; the modules above it only "
                     "wrap it.")
    lines += ["", "Modules (register bits, memory bits, instances):"]
    wide = max(len(m["name"]) for m in o["modules"])
    for m in o["modules"]:
        lines.append(f"  {m['name']:<{wide}}  {m['register_bits']:>7}  {m['memory_bits']:>8}  "
                     f"{m['instances']:>3}x")
    if "modules_left_out" in o:
        lines.append(f"  +{o['modules_left_out']} smaller modules")
    for word, items in (("Clocks", o["clocks"]), ("Resets", o["resets"])):
        by: dict[str, int] = defaultdict(int)
        for c in items:
            kind = c["source"] if word == "Clocks" else c["kind"]
            name = c["name"] if word == "Clocks" else render.reset_name(c, o["source"])
            by[f"{name} ({kind})" if c["name"] else name] += c["register_bits"]
        lines.append(f"{word}: " + (", ".join(f"{k} {v} bits" for k, v in by.items()) or "none"))
    if o["crossings"]:
        lines.append(f"Clock crossings to check: {len(o['crossings'])} clock pairs")
    lines += ["", "Draw it with --format html -o FILE."]
    return render.terminal(lines)


def cmd_inspect(args: argparse.Namespace) -> int:
    try:
        if args.format in (None, "json"):
            if args.module:
                raise InspectError("--module needs --format html, svg, mermaid or dot")
            o = design_overview(args.path, args.top)
            _emit(json.dumps(o, indent=2) if args.format else _overview_text(o), args.out)
            return 0
        got = block_diagram(args.path, args.top, args.module, args.format, args.out)
    except (InspectError, OSError) as e:
        sys.stderr.write(render.terminal([f"mandalathread: {e}"]))
        return 2
    if args.out:
        print(f"Wrote {args.out}")
    else:
        _emit(got["content"], None)
    for n in got["notes"]:
        sys.stderr.write(render.terminal([f"Note: {n}"]))
    return 0


def cmd_path(args: argparse.Namespace) -> int:
    try:
        x = explain_path(args.run_dir, args.index)
        text = {"text": render.path_text, "html": render.path_page,
                "json": lambda v: json.dumps(v, indent=2)}[args.format](x)
        _emit(text, args.out)
    except (InspectError, OSError) as e:
        sys.stderr.write(render.terminal([f"mandalathread: {e}"]))
        return 2
    return 0


def register_cli(subparsers: Any) -> None:
    """Add ``inspect`` and ``path`` to the command line."""
    p = subparsers.add_parser("inspect", help="show how a design is built: blocks, "
                              "connections, clocks and resets")
    p.add_argument("path", help="run directory, design directory or Yosys JSON netlist")
    p.add_argument("--top", help="top module, if the design does not say")
    p.add_argument("--module", help="draw the inside of this module or instance")
    p.add_argument("--format", choices=("html", "svg", "mermaid", "dot", "json"),
                   help="default: a short text overview")
    p.add_argument("-o", "--out", help="write to this file")
    p.set_defaults(func=cmd_inspect)
    q = subparsers.add_parser("path", help="follow a run's worst timing path through the "
                              "blocks of the design")
    q.add_argument("run_dir", help="run directory")
    q.add_argument("--index", type=int, default=0, help="0 is the worst path, 1 the next")
    q.add_argument("--format", choices=("text", "html", "json"), default="text")
    q.add_argument("-o", "--out", help="write to this file")
    q.set_defaults(func=cmd_path)
