"""Faults that every check of a run passes.

LibreLane compares the layout with a netlist that it made itself, so a mistake that is
already in that netlist goes through unseen: another parameter than the RTL's, an old copy
of a header, a macro without ground. The files of the run and the project still show it.

Only what those files prove is said here. :func:`macro_power` finds a mistake; the others
find something that can be on purpose, so they are worded as a thing to check.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from . import settings as st
from .evidence import clip, read_tail, shorten, step_log
from .runstate import RunState

MAX_SOURCES = 200
MAX_SOURCE_BYTES = 1_000_000


# ------------------------------------------------------ the supply of a macro

@dataclass
class WrongSupply:
    entry: str  # as in PDN_MACRO_CONNECTIONS
    instance: str
    says: str  # what is wrong, to follow the name of the instance
    right: str  # the entry in the right order, if that is clear


def _names(resolved: dict[str, Any], *keys: str) -> set[str]:
    out: set[str] = set()
    for key in keys:
        v = resolved.get(key)
        out |= {str(x) for x in (v if isinstance(v, (list, tuple)) else [v]) if x}
    return out


def macro_power(resolved: dict[str, Any]) -> Optional[WrongSupply]:
    """An entry of ``PDN_MACRO_CONNECTIONS`` that mixes up power and ground. Its fields are
    the instance, both nets and then both pins, the supply first each time."""
    entries = resolved.get("PDN_MACRO_CONNECTIONS")
    power = _names(resolved, "VDD_NETS", "VDD_PIN", "SCL_POWER_PINS")
    ground = _names(resolved, "GND_NETS", "GND_PIN", "SCL_GROUND_PINS")
    if power & ground:
        return None

    def wrong(vdd_net: str, gnd_net: str, vdd_pin: str, gnd_pin: str) -> str:
        for pin, net in ((vdd_pin, vdd_net), (gnd_pin, gnd_net)):
            if pin in ground and net in power or pin in power and net in ground:
                return f"has its pin {pin} on the net {net}"
        return f"has both {vdd_pin} and {gnd_pin} on the net {vdd_net}" if vdd_net == gnd_net else ""

    for entry in entries if isinstance(entries, (list, tuple)) else ():
        fields = str(entry).split()
        if len(fields) != 5:
            continue
        says = wrong(*fields[1:])
        if not says:
            continue
        right = next((o for o in itertools.permutations(fields[1:])
                      if o[0] in power and o[1] in ground and not wrong(*o)
                      and o[2] not in ground and o[3] not in power), None)
        return WrongSupply(clip(str(entry), 200), fields[0], says,
                           " ".join((fields[0], *right)) if right else "")
    return None


# ---------------------------------------------------- what synthesis was given

def _sources(resolved: dict[str, Any], root: Optional[Path]) -> list[Path]:
    files = resolved.get("VERILOG_FILES")
    found = (st.find_file(f, root) for f in (files if isinstance(files, list) else [])[:MAX_SOURCES])
    return [f for f in found if f is not None]


def _code(path: Path) -> str:
    """Verilog without its comments. An open string or comment ends the match too: looking
    for the end again from every start would take hours on a hostile file."""
    text = read_tail(path, MAX_SOURCE_BYTES)
    return re.sub(r'("(?:\\.|[^"\\\n])*"?)|//[^\n]*|/\*.*?(?:\*/|\Z)',
                  lambda m: m[1] or " ", text, flags=re.S)


def _number(text: str) -> Any:
    """A Verilog constant as a number, else the text itself."""
    s = text.strip().replace("_", "")
    m = re.fullmatch(r"(?:\d+)?'s?([bodh])([0-9a-f]+)", s, re.I)
    try:
        return int(m[2], {"b": 2, "o": 8, "d": 10, "h": 16}[m[1].lower()]) if m else int(s)
    except ValueError:
        return s


def _default(head: str, name: str) -> Optional[str]:
    """What a module sets a parameter to. Not a localparam or an assignment in its code."""
    places = re.finditer(rf"(?<![\w$.]){re.escape(name)}\s*=\s*([^,;)\n]+)", head)
    for m in itertools.islice(places, 20):
        statement = head[head.rfind(";", 0, m.start()) + 1:m.start()]
        words = re.findall(r"\b(?:local)?param(?:eter)?\b", statement)
        if words and words[-1] == "parameter":
            return m[1].strip()
    return None


def parameters(resolved: dict[str, Any], root: Optional[Path]) -> list[str]:
    """``SYNTH_PARAMETERS`` that give the top module another value than its source does."""
    given = resolved.get("SYNTH_PARAMETERS")
    pairs = [str(p).partition("=") for p in given if "=" in str(p)] \
        if isinstance(given, (list, tuple)) else []
    if not pairs:
        return []
    top = str(resolved.get("DESIGN_NAME") or "")
    head = ""
    for f in _sources(resolved, root):
        code = _code(f)
        m = re.search(rf"\bmodule\s+{re.escape(top)}\b", code)
        if m:
            head = code[m.end():].partition("endmodule")[0]
            break
    out = []
    for name, _, value in pairs[:20]:
        usual = _default(head, name.strip())
        if usual is None or _number(usual) == _number(value):
            continue
        out.append(f"Synthesis used {name.strip()} = {value.strip()}, from SYNTH_PARAMETERS. The "
                   f"source of {top} says {usual}, and that is what the linter sees, and a "
                   "simulation too unless it sets the parameter itself.")
    return out


def headers(resolved: dict[str, Any], root: Optional[Path]) -> list[str]:
    """Included files of which there are two that differ, one of them beside the source."""
    dirs = resolved.get("VERILOG_INCLUDE_DIRS")
    dirs = [str(d) for d in dirs[:50]] if isinstance(dirs, (list, tuple)) else []
    if not dirs or root is None:
        return []
    top, out, seen = root.resolve(), [], set()
    for source in _sources(resolved, root):
        for name in re.findall(r'^[ \t]*`include[ \t]+"([^"\n]+)"', _code(source), re.M)[:50]:
            beside = st.find_file(str(source.parent / name), root)
            if beside is None or beside.resolve() != (source.parent / name).resolve() \
                    or beside in seen:
                continue
            seen.add(beside)
            for d in dirs:
                other = st.find_file(f"{d}/{name}", root)
                if other is None or other.resolve() == beside.resolve() \
                        or _code(other).split() == _code(beside).split():
                    continue
                a, b, s = (str(p.resolve().relative_to(top)) for p in (beside, other, source))
                out.append(f"{a} and {b} are not the same, and {s} includes {name}. Synthesis "
                           f"takes the one beside the source, {a}, before it looks in "
                           "VERILOG_INCLUDE_DIRS.")
                break
    return out


# ---------------------------------------------------------------- the source

_OUT_OF_RANGE = re.compile(
    r"^%Warning-SELRANGE: (?P<file>[^:\n]+):(?P<line>\d+):\d+: (?P<msg>.+)$"
    r"|^(?P<yfile>[^:\n]+):(?P<yline>\d+)(?:\.[\d.-]+)?: Warning: "
    r"(?P<ymsg>Range (?:\[[^\]\n]+\] )?select .*out of bounds.*)$", re.M)


def out_of_range(state: RunState, root: Optional[Path]) -> list[str]:
    """Places in the project's source that select bits that do not exist."""
    found: dict[str, str] = {}
    for part in ("-verilator-lint", "-yosys-synthesis"):
        step = next((s for s in reversed(state.steps) if s.name.endswith(part)), None)
        log = step_log(step.path) if step else None
        for m in _OUT_OF_RANGE.finditer(read_tail(log)) if log else ():
            file, line, msg = (m["file"], m["line"], m["msg"]) if m["file"] else \
                (m["yfile"], m["yline"], m["ymsg"])
            path = st.find_file(file, root)
            if root is not None and path is None:
                continue  # a cell model of the PDK
            where = f"{shorten(str(path or file), root.resolve() if root else None)}:{line}"
            found.setdefault(where, clip(msg, 160).rstrip("."))
    out = [f"{where}: {msg}. The bits that do not exist have no defined value, and synthesis "
           "makes them constant." for where, msg in list(found.items())[:2]]
    if len(found) > 2:
        out.append(f"{len(found) - 2} more places select bits that do not exist. See the log of "
                   "the lint step.")
    return out


def find(state: RunState, root: Optional[Path]) -> list[str]:
    """What to check although no check of LibreLane asks for it."""
    root = root.resolve() if root else None
    return (out_of_range(state, root) + parameters(state.resolved, root)[:3]
            + headers(state.resolved, root)[:3])
