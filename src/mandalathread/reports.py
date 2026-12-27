"""Read what the step before a checker wrote.

A LibreLane checker only compares a count with a limit. Its own directory says "1 Yosys
check error"; which net it is stands in a report of the step that counted. These readers
fetch it: the net, instance or file and line that a person needs to start.

Each one takes text and returns plain data. They never raise on odd input, and what they
return is untrusted text that the renderers escape.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

Finding = tuple[str, Optional[str]]  # (message, file:line)

_LOCATION = re.compile(r"(/?[^\s:$|']+\.\w+:\d+)(?:\.\d+(?:-\d+\.\d+)?)?")


def _bits(names: list[str]) -> list[str]:
    """``a [1]``, ``a [0]`` and ``b`` become ``a[1:0]`` and ``b``."""
    bits: dict[str, list[int]] = {}
    for n in names:
        m = re.fullmatch(r"(.*?)\s*\[(\d+)\]", n)
        bits.setdefault(m.group(1) if m else n, []).extend([int(m.group(2))] if m else [])
    out = []
    for name, idx in bits.items():
        idx = sorted(set(idx), reverse=True)
        if not idx:
            out.append(name)
        elif len(idx) == 1:
            out.append(f"{name}[{idx[0]}]")
        elif idx[0] - idx[-1] == len(idx) - 1:
            out.append(f"{name}[{idx[0]}:{idx[-1]}]")
        else:
            out.append(f"{name}[{','.join(map(str, idx))}]")
    return out


def _signal(name: str) -> tuple[str, str]:
    """(module, signal) of a Yosys name such as ``top.\\rx_byte [7]``."""
    module, dot, signal = name.strip().rpartition(".\\")
    return (module.lstrip("\\"), signal) if dot else ("", name.strip().lstrip("\\"))


def yosys_checks(text: str) -> list[Finding]:
    """The problems in ``pre_synth_chk.rpt``, one per signal or loop."""
    loops: dict[str, list[str]] = {}
    drivers: dict[str, list[str]] = {}
    undriven: dict[str, list[str]] = {}
    other: list[str] = []
    module = None
    for line in text.splitlines():
        if module is not None and not line.startswith("Warning:"):
            m = re.search(r"source: (.*)$", line)
            at = _LOCATION.search(m.group(1)) if m else None
            if at and at.group(1) not in loops[module]:
                loops[module].append(at.group(1))
            continue
        module = None
        if m := re.match(r"Warning: found logic loop in module (\S+?):?$", line):
            module = m.group(1).lstrip("\\")
            loops.setdefault(module, [])
        elif m := re.match(r"Warning: multiple conflicting drivers for (.+?):$", line):
            mod, sig = _signal(m.group(1))
            drivers.setdefault(mod, []).append(sig)
        elif m := re.match(r"Warning: Wire (.+?) is used but has no driver\.$", line):
            mod, sig = _signal(m.group(1))
            undriven.setdefault(mod, []).append(sig)
        elif m := re.match(r"Warning: (.+)$", line):
            other.append(m.group(1))
    out: list[Finding] = []
    for mod, where in loops.items():
        more = f" It also passes {', '.join(where[1:4])}." if len(where) > 1 else ""
        out.append((f"combinational loop in module {mod}.{more}", where[0] if where else None))
    for found, what in ((drivers, "has more than one driver"),
                        (undriven, "is used but nothing drives it")):
        for mod, names in found.items():
            place = f" in module {mod}" if mod else ""
            out += [(f"{sig}{place} {what}", None) for sig in _bits(names)]
    return out + [(x, None) for x in dict.fromkeys(other)]


def latches(text: str) -> list[Finding]:
    """The signals for which Yosys inferred a latch (``latch.rpt``)."""
    seen: dict[tuple[str, Optional[str]], list[str]] = {}
    for m in re.finditer(r"^Latch inferred for signal `(.+?)' from process `(.+?)'", text, re.M):
        mod, sig = _signal(m.group(1))
        at = _LOCATION.search(m.group(2).split("$proc$")[-1])
        seen.setdefault((mod, at.group(1) if at else None), []).append(sig)
    return [(f"latch for {sig}" + (f" in module {mod}" if mod else ""), where)
            for (mod, where), names in seen.items() for sig in _bits(names)]


@dataclass
class OpenPins:
    """The unconnected pins of one instance, or of the design itself."""

    instance: str
    signal: list[str] = field(default_factory=list)
    power: list[str] = field(default_factory=list)
    connected_signals: int = 0


def disconnected_pins(text: str) -> list[OpenPins]:
    """``full_disconnected_pins_table.txt``: a drawn table in which the rows of one
    instance continue with an empty first cell."""
    out: list[OpenPins] = []
    for line in text.splitlines():
        if not line.startswith("│"):
            continue
        cells = [c.strip() for c in line.strip().strip("│").split("│")]
        if len(cells) != 5:
            continue
        if cells[0]:
            out.append(OpenPins(cells[0]))
        if not out:
            continue
        pins = out[-1]

        def short(pin: str) -> str:
            return pin.removeprefix(pins.instance + "/")

        if cells[2]:
            pins.power.append(short(cells[2]))
        if cells[3]:
            pins.connected_signals += 1
        if cells[4]:
            pins.signal.append(short(cells[4]))
    for p in out:
        p.signal, p.power = _bits(p.signal), _bits(p.power)
    return [p for p in out if p.signal or p.power]


@dataclass
class RouteErrors:
    """What the detailed router left behind (``<design>.drc``)."""

    total: int = 0
    kinds: Counter = field(default_factory=Counter)
    layers: Counter = field(default_factory=Counter)
    on_obstruction: int = 0
    example: str = ""  # the place of the first one

    @property
    def text(self) -> str:
        kinds = ", ".join(f"{n} {k}" for k, n in self.kinds.most_common(3))
        layers = ", ".join(k for k, _ in self.layers.most_common(2))
        return f"{kinds} on {layers}" + (f", the first at {self.example}" if self.example else "")


def route_errors(text: str) -> RouteErrors:
    out = RouteErrors()
    for block in text.split("violation type:")[1:]:
        kind = block.split("\n", 1)[0].strip()
        box = re.search(r"bbox = \(([-\d.]+), ([-\d.]+)\) - .* on Layer (\S+)", block)
        if not kind or not box:
            continue
        out.total += 1
        out.kinds[kind] += 1
        out.layers[box.group(3)] += 1
        out.on_obstruction += bool(re.search(r"srcs:.*\bobstruction:", block))
        out.example = out.example or (
            f"({float(box.group(1)):.1f}, {float(box.group(2)):.1f}) µm"
            if _is_float(box.group(1)) and _is_float(box.group(2)) else "")
    return out


def _is_float(s: str) -> bool:
    try:
        float(s)
    except ValueError:
        return False
    return True


@dataclass
class Coverage:
    """What signoff timing did not look at (the end of ``checks.rpt``)."""

    unclocked: int = 0
    unclocked_pins: list[str] = field(default_factory=list)
    unconstrained: int = 0


def coverage(text: str) -> Coverage:
    out = Coverage()
    m = re.search(r"^Warning: There (?:are|is) (\d{1,9}) unclocked register/latch pins?\.((?:\n  \S+)*)",
                  text, re.M)
    if m:
        out.unclocked = int(m.group(1))
        out.unclocked_pins = m.group(2).split()[:50]
    m = re.search(r"^Warning: There (?:are|is) (\d{1,9}) unconstrained endpoints?\.", text, re.M)
    if m:
        out.unconstrained = int(m.group(1))
    return out


def clock_nets(pins: list[str], netlist: str) -> list[str]:
    """The nets on some register clock pins (``_250_/CLK``), most frequent first. Not those
    that synthesis numbered, which the author would not recognise."""
    nets: Counter = Counter()
    for pin in pins[:12]:
        inst, _, port = pin.rpartition("/")
        m = re.search(rf"\s\\?{re.escape(inst)}\s*\(([^;]{{0,5000}}?)\);", netlist) if inst else None
        net = re.search(rf"\.{re.escape(port)}\(([^()]*)\)", m.group(1)) if m else None
        if net and net.group(1).strip() and not re.fullmatch(r"_\d+_", net.group(1).strip()):
            nets[net.group(1).strip().lstrip("\\").replace(" ", "")] += 1
    return [n for n, _ in nets.most_common(3)]


def instance_has_nets(instance: str, netlist: str) -> bool:
    """Whether a macro instance has a pin that signals can go through, in an unpowered
    netlist. A logo or an ID block has none, and an analog block may have only pads: nets
    that are inout ports of the top."""
    m = re.search(rf"\s\\?{re.escape(instance)}\s*\(", netlist)
    end = netlist.find(");", m.end()) if m else -1
    if not m or end < 0:
        return False
    nets = re.findall(r"\.[^\s()]+\s*\(\s*([^\s)][^()]*)\)", netlist[m.end():end + 1])
    pads = {x.strip(" \\") for d in re.findall(r"^[ \t]*inout\s+(?:wire\s+)?(?:\[[^\]\n]*\]\s*)?([^;]+);",
                                              netlist, re.M) for x in d.split(",")}
    return any(name not in pads for net in nets
               for name in re.findall(r"\\?([^\s,{}\[\]]+)(?:\s*\[[^\]]*\])?", net))


def gated_by(text: str) -> Optional[tuple[str, str]]:
    """If the first path of a timing report ends at a clock gate: that gate, and the start."""
    m = re.search(r"^Startpoint: (\S+)[^\n]*\n(?:[ \t]+\([^\n]*\n)?Endpoint: (\S+)([^\n]*)\n([^\n]*)",
                  text, re.M)
    return (m[2], m[1]) if m and "clock gating-check" in m[3] + m[4] else None


def virtual_clocks(text: str) -> set[str]:
    """Clocks that clock.rpt calls virtual. LibreLane 3.0.4 also says so of every propagated clock."""
    return {m[1] for m in re.finditer(
        r"^Clock: (\S+)\n(?:(?!Clock:)\S.*\n){0,3}?Virtual: yes$", text, re.M)}


def endpoints(text: str) -> tuple[int, int]:
    """How many paths a timing report lists, and how many of them end at an output port."""
    kinds = re.findall(r"^Endpoint: \S+[ \t]*(?:\n[ \t]*)?\((.*)\)", text, re.M)
    return len(kinds), sum(k.startswith("output port") for k in kinds)


def black_boxes(text: str) -> dict[str, str]:
    """Instances that the timing tool found no model for, one per module."""
    out: dict[str, str] = {}
    for m in re.finditer(r"module (\S+) not found\. +Creating black box for (\S+?)\.?$", text, re.M):
        out.setdefault(m.group(1), m.group(2))
    return {inst: module for module, inst in out.items()}


@dataclass
class SetupPath:
    """The slowest path of a corner."""

    start: str
    end: str
    from_input: bool
    to_output: bool
    external_ns: float  # reserved outside the chip, at both ends together
    slack_ns: float
    clock: Optional[str] = None  # the one that captures it
    from_clock: Optional[str] = None  # the clock that launches the path


def worst_path(text: str) -> Optional[SetupPath]:
    """The first path of ``max.rpt``, which lists the worst one first."""
    begin = text.find("Startpoint:")
    stop = re.compile(r"^[ \t]*(-?[\d.]+)[ \t]+slack \((?:MET|VIOLATED)\)", re.M).search(
        text, max(begin, 0))
    if begin < 0 or not stop or not _is_float(stop.group(1)):
        return None
    block = text[begin:stop.end()]
    start = re.search(r"^Startpoint: (\S+)\s*(?:\n\s*)?\((.*)\)", block, re.M)
    end = re.search(r"^Endpoint: (\S+)\s*(?:\n\s*)?\((.*)\)", block, re.M)
    if not start or not end:
        return None
    external = 0.0
    for m in re.finditer(r"^[ \t]*(-?[\d.]+)[ \t]+-?[\d.]+(?: [v^])?[ \t]+(?:input|output) external delay",
                         block, re.M):
        external += abs(float(m.group(1))) if _is_float(m.group(1)) else 0.0
    clock = re.search(r"clocked by (\S+)", end.group(2))
    launch = re.search(r"clocked by (\S+)", start.group(2))
    return SetupPath(start.group(1), end.group(1), "input port" in start.group(2),
                     "output port" in end.group(2), external, float(stop.group(1)),
                     clock.group(1).rstrip("')") if clock else None,
                     launch.group(1).rstrip("')") if launch else None)
