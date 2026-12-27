"""Which of the author's own settings can explain a failure?

A run that worked yesterday and stops today often stops because of a value in the
config file, not because the design is too big or too slow. The tool's message never
says so: a core that a wrong margin made tiny reports "Utilization exceeds 100%".

* :data:`SETTINGS` holds LibreLane's usual value of the settings that do this, and the
  direction in which a change does harm.
* :func:`changed` compares them with a run's resolved config.
* :func:`usual_core` tells how large the core would be with the usual margins.
* :func:`parse_sdc` and :func:`constraints` tell what a custom SDC file really asks for.

The defaults are those of LibreLane 3.0.4 and its PDKs (``tests/test_settings.py``
re-checks them against a LibreLane checkout). A PDK or a newer LibreLane can have others,
so a value counts as the author's own only if the config file names it, or, where there is
no config file to look at, if the run used LibreLane 3.0 and the PDK has no say in it.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import targets as tg
from .edits import OLD_NAMES, current_value, read_source, same_value
from .gates import is_number

HIGHER, LOWER, ON, OFF, SET, LAYER_LOWER, LAYER_HIGHER = (
    "higher", "lower", "on", "off", "set", "layer lower", "layer higher")

# What a setting acts on.
CORE = "core"  # the size of the core
PLACE = "place"  # room for the cells
ROUTE = "route"  # both routers
GLOBAL_ROUTE = "global route"
DETAILED_ROUTE = "detailed route"
SPREAD = "spread"  # how wide global placement takes the cells to be
REPAIR = "repair"  # what timing repair after CTS adds
ROUTED_REPAIR = "routed repair"  # the same after global routing
POWER = "power"
DIODES = "diodes"  # antenna diodes put in before routing
SETUP = "setup"
HOLD = "hold"
SLEW = "slew"  # slew, capacitance and fanout
LAYOUT = "layout"  # DRC and LVS
VIEWS = "views"  # steps whose files later steps read


@dataclass(frozen=True)
class Setting:
    key: str
    usual: Any  # a dict is per PDK family
    worse: str  # the direction that does harm
    topics: tuple[str, ...]
    effect: str
    #: the PDK sets the usual value
    pdk: bool = False
    #: we hardened a passing design with the harmful value, and it failed (2026-12-25)
    tried: bool = False
    #: harm begins here, if not right beside the usual value (our judgment, per PDK or one)
    least: Any = None
    #: enough to be named as a cause; otherwise it is only listed
    suspect: bool = True


def _pdk(sky130: Any, gf180mcu: Any, ihp: Any) -> dict[str, Any]:
    return {"sky130": sky130, "gf180mcu": gf180mcu, "ihp-sg13g2": ihp}


SETTINGS: tuple[Setting, ...] = (
    # floorplan and placement
    Setting("CORE_AREA", None, SET, (CORE,), "It fixes the core, whatever the die size.",
            tried=True),
    Setting("TOP_MARGIN_MULT", 4, HIGHER, (CORE,), "It counts cell rows, not µm.", tried=True),
    Setting("BOTTOM_MARGIN_MULT", 4, HIGHER, (CORE,), "It counts cell rows, not µm.",
            tried=True),
    Setting("LEFT_MARGIN_MULT", 12, HIGHER, (CORE,), "It counts cell sites, not µm."),
    Setting("RIGHT_MARGIN_MULT", 12, HIGHER, (CORE,), "It counts cell sites, not µm."),
    Setting("DPL_CELL_PADDING", 0, HIGHER, (PLACE,),
            "Detailed placement then needs empty sites beside every cell.", True, True, 2),
    Setting("GPL_CELL_PADDING", 0, HIGHER, (SPREAD,),
            "Global placement then treats every cell as wider than it is.", True, least=2),
    Setting("FP_OBSTRUCTIONS", None, SET, (PLACE,), "No cell can be placed there."),
    Setting("PL_SOFT_OBSTRUCTIONS", None, SET, (PLACE,), "It keeps most cells out of there."),
    Setting("FP_MACRO_HORIZONTAL_HALO", 10, HIGHER, (PLACE,),
            "It keeps cells away from macros."),
    Setting("FP_MACRO_VERTICAL_HALO", 10, HIGHER, (PLACE,), "It keeps cells away from macros."),
    Setting("PL_MAX_DISPLACEMENT_X", 500, LOWER, (PLACE,),
            "It limits how far a cell may move to a legal place."),
    Setting("PL_MAX_DISPLACEMENT_Y", 100, LOWER, (PLACE,),
            "It limits how far a cell may move to a legal place."),
    Setting("PL_RESIZER_HOLD_SLACK_MARGIN", 0.1, HIGHER, (REPAIR,),
            "Repair adds buffers until every hold check has this much to spare, in ns."),
    Setting("GRT_RESIZER_HOLD_SLACK_MARGIN", 0.05, HIGHER, (ROUTED_REPAIR,),
            "Repair adds buffers until every hold check has this much to spare, in ns."),
    Setting("DESIGN_REPAIR_MAX_SLEW_PCT", 20, HIGHER, (PLACE,),
            "The repair step then adds more buffers."),
    Setting("DESIGN_REPAIR_MAX_CAP_PCT", 20, HIGHER, (PLACE,),
            "The repair step then adds more buffers."),
    Setting("HEURISTIC_ANTENNA_THRESHOLD", _pdk(90, 130, 90), LOWER, (DIODES,),
            "Every net that is longer than this, in µm, gets antenna diodes, and they take room.",
            True),
    # routing
    Setting("GRT_ADJUSTMENT", 0.3, HIGHER, (ROUTE,),
            "It is the share of the routing tracks that the router may not use."),
    Setting("GRT_LAYER_ADJUSTMENTS", _pdk([0.99, 0, 0, 0, 0, 0], [0] * 5, [0] * 7), HIGHER,
            (ROUTE,), "It is the share of each layer's routing tracks that the router may not "
            "use, and 0 means GRT_ADJUSTMENT.", True, True),
    Setting("RT_MAX_LAYER", _pdk("met5", "Metal5", "TopMetal2"), LAYER_LOWER, (ROUTE,),
            "Layers above it carry no signals.", True),
    Setting("RT_MIN_LAYER", _pdk("met1", "Metal2", "Metal2"), LAYER_HIGHER, (ROUTE,),
            "Layers below it carry no signals.", True),
    Setting("GRT_MACRO_EXTENSION", 0, HIGHER, (ROUTE,),
            "It enlarges the area around macros that wires avoid."),
    Setting("GRT_OVERFLOW_ITERS", 50, LOWER, (GLOBAL_ROUTE,),
            "The global router then gives up sooner."),
    Setting("GRT_ALLOW_CONGESTION", False, ON, (DETAILED_ROUTE,),
            "The flow then goes on when the global router ran out of tracks, and the detailed "
            "router meets the problem.", suspect=False),
    Setting("ROUTING_OBSTRUCTIONS", None, SET, (ROUTE,), "No wire can pass there.", tried=True),
    Setting("DRT_OPT_ITERS", 64, LOWER, (DETAILED_ROUTE,),
            "The detailed router starts with many violations and removes them pass by pass.",
            tried=True, least=20),
    # power grid
    Setting("PDN_VPITCH", _pdk(153.6, 153.6, 75.6), HIGHER, (POWER,),
            "It is the distance between power straps, so a wide one can miss a small core or "
            "macro.", True),
    Setting("PDN_HPITCH", _pdk(153.18, 153.18, 75.6), HIGHER, (POWER,),
            "It is the distance between power straps, so a wide one can miss a small core or "
            "macro.", True, True),
    Setting("PDN_VOFFSET", _pdk(16.32, 16.32, 13.6), HIGHER, (POWER,),
            "It is where the first power strap lies.", True),
    Setting("PDN_HOFFSET", _pdk(16.65, 16.65, 13.6), HIGHER, (POWER,),
            "It is where the first power strap lies.", True),
    Setting("PDN_VWIDTH", _pdk(1.6, 1.6, 2.2), HIGHER, (POWER, ROUTE),
            "Wide power straps take room from signals.", True, least=_pdk(3.2, 3.2, 4.4)),
    Setting("PDN_HWIDTH", _pdk(1.6, 1.6, 2.2), HIGHER, (POWER, ROUTE),
            "Wide power straps take room from signals.", True, least=_pdk(3.2, 3.2, 4.4)),
    Setting("PDN_HORIZONTAL_HALO", 10, HIGHER, (POWER,), "It keeps power straps off macros."),
    Setting("PDN_VERTICAL_HALO", 10, HIGHER, (POWER,), "It keeps power straps off macros."),
    Setting("PDN_OBSTRUCTIONS", None, SET, (POWER,), "No power strap can pass there."),
    Setting("PDN_MULTILAYER", True, OFF, (POWER,),
            "It is meant for a design that becomes a macro: the grid then has vertical straps "
            "only."),
    Setting("PDN_CONNECT_MACROS_TO_GRID", True, OFF, (POWER,),
            "Macros then get no power from the grid."),
    Setting("PDN_ENABLE_RAILS", True, OFF, (POWER,), "The cells then get no power rails."),
    Setting("PDN_ENABLE_GLOBAL_CONNECTIONS", True, OFF, (POWER,),
            "Power pins are then not connected by name."),
    Setting("PDN_CFG", None, SET, (POWER,), "It replaces LibreLane's power grid script."),
    Setting("VDD_NETS", None, SET, (POWER,), "It names the power nets."),
    Setting("GND_NETS", None, SET, (POWER,), "It names the ground nets."),
    # timing
    Setting("IO_DELAY_CONSTRAINT", 20, HIGHER, (SETUP,),
            "It reserves this percentage of the clock period outside the chip, once at the "
            "inputs and once at the outputs.", True, True),
    Setting("CLOCK_UNCERTAINTY_CONSTRAINT", 0.25, HIGHER, (SETUP, HOLD),
            "It is in ns and takes that much from every setup and every hold check.", True,
            True),
    Setting("TIME_DERATING_CONSTRAINT", 5, HIGHER, (SETUP, HOLD),
            "It is a percentage by which every delay is made worse.", True),
    Setting("OUTPUT_CAP_LOAD", _pdk(33.442, 72.91, 6), HIGHER, (SETUP, SLEW),
            "It is the load on every output, in fF.", True),
    Setting("MAX_FANOUT_CONSTRAINT", 10, HIGHER, (SETUP, SLEW),
            "One cell may then drive more others, which is slower.", True),
    Setting("RUN_CTS", True, OFF, (SETUP, HOLD, SLEW),
            "Without a clock tree one driver feeds every register."),
    Setting("RUN_POST_CTS_RESIZER_TIMING", True, OFF, (SETUP, HOLD),
            "It is the step that repairs setup and hold."),
    Setting("RUN_POST_GPL_DESIGN_REPAIR", True, OFF, (SETUP, SLEW),
            "It is the step that puts buffers on long and heavily loaded wires."),
    Setting("PL_RESIZER_SETUP_MAX_BUFFER_PCT", 50, LOWER, (SETUP,),
            "It limits the buffers that timing repair may add."),
    Setting("PL_RESIZER_HOLD_MAX_BUFFER_PCT", 50, LOWER, (HOLD,),
            "It limits the buffers that timing repair may add."),
    Setting("GRT_RESIZER_SETUP_MAX_BUFFER_PCT", 50, LOWER, (ROUTED_REPAIR,),
            "It limits the buffers that timing repair after routing may add."),
    Setting("GRT_RESIZER_HOLD_MAX_BUFFER_PCT", 50, LOWER, (ROUTED_REPAIR,),
            "It limits the buffers that timing repair after routing may add."),
    # layout and signoff
    Setting("RUN_MAGIC_STREAMOUT", True, OFF, (VIEWS,),
            "On most PDKs this step writes the GDS that later steps read.", tried=True),
    Setting("RUN_KLAYOUT_STREAMOUT", True, OFF, (VIEWS,),
            "This step writes KLayout's GDS, which the XOR check reads."),
    Setting("RUN_TAP_ENDCAP_INSERTION", True, OFF, (LAYOUT, POWER),
            "Tap cells tie the wells to the supplies. Without them DRC or LVS can fail."),
    Setting("RUN_FILL_INSERTION", True, OFF, (LAYOUT, POWER),
            "Fill cells join the wells and power rails across the gaps between cells."),
    Setting("RUN_DRT", True, OFF, (LAYOUT, VIEWS), "The layout then has no wires."),
    Setting("RUN_SPEF_EXTRACTION", True, OFF, (VIEWS,),
            "Later steps then lack the wire delays."),
    Setting("MAGIC_DEF_LABELS", False, ON, (LAYOUT,), "Extra labels can confuse LVS."),
    Setting("MAGIC_EXT_USE_GDS", False, ON, (LAYOUT,),
            "Magic then extracts the netlist from the GDS, where some net names are lost."),
)

BY_KEY = {s.key: s for s in SETTINGS}

#: what the Tiny Tapeout template sets, so nothing its authors chose
_TINYTAPEOUT = {"TOP_MARGIN_MULT": 1, "BOTTOM_MARGIN_MULT": 1, "LEFT_MARGIN_MULT": 6,
                "RIGHT_MARGIN_MULT": 6, "GRT_ALLOW_CONGESTION": True}
#: the same for the project template of wafer.space (gf180mcu)
_WAFER_SPACE = {"GRT_ALLOW_CONGESTION": True, "PL_RESIZER_HOLD_SLACK_MARGIN": 0.35}
#: what a shuttle's own tools or template fix, with a value per PDK
_SHUTTLE_OWN = ("RT_", "PDN_", "VDD_", "GND_")

#: site width and height in µm, used only where a run does not show them
_SITES = {"sky130": (0.46, 2.72), "gf180mcu": (0.56, 3.92), "ihp-sg13g2": (0.48, 3.78)}

_KEY_LINE = re.compile(r'^[ \t]*"?([A-Z][A-Z0-9_]+)"?[ \t]*:', re.M)
#: old names that LibreLane still accepts, next to those in ``edits.OLD_NAMES``
_MORE_OLD_NAMES = frozenset("""
    BASE_SDC_FILE CARRY_SELECT_ADDER_MAP CELLS_GDS CELLS_LEF CHECK_UNMAPPED_CELLS
    CLOCK_WIRE_RC_LAYER CTS_CLK_BUFFER_LIST DATA_WIRE_RC_LAYER DECAP_CELL
    DRC_EXCLUDE_CELL_LIST DRT_THREADS EXTRA_GDS_FILES FALLBACK_SDC_FILE FILL_CELL
    FP_ENDCAP_CELL FP_IO_HEXTEND FP_IO_HLAYER FP_IO_HLENGTH FP_IO_HTHICKNESS_MULT
    FP_IO_MIN_DISTANCE FP_IO_VEXTEND FP_IO_VLAYER FP_IO_VLENGTH FP_IO_VTHICKNESS_MULT
    FP_PIN_ORDER_CFG FP_PPL_MODE FP_WELLTAP_CELL FULL_ADDER_MAP GDS_FILES
    GLB_RESIZER_ALLOW_SETUP_VIOS GLB_RESIZER_MAX_CAP_MARGIN GLB_RESIZER_MAX_WIRE_LENGTH
    GLB_RESIZER_SETUP_SLACK_MARGIN GLB_RESIZER_TIMING_OPTIMIZATIONS GRT_REPAIR_ANTENNAS
    GRT_RESIZER_GATE_CLONING KLAYOUT_ANTENNA_OPTIONS KLAYOUT_DENSITY_OPTIONS
    KLAYOUT_DRC_OPTIONS KLAYOUT_DRC_TECH_SCRIPT KLAYOUT_FILLER_OPTIONS KLAYOUT_PRIORITIZE_GDS
    LIB LINTER_VLT LVS_CONNECT_BY_LABEL MAGIC_DISABLE_HIER_GDS MAGIC_GENERATE_LEF
    MAGIC_MAGICRC MAGIC_NO_EXT_UNIQUE MAGIC_TECH_FILE NETGEN_SETUP_FILE NO_SYNTH_CELL_LIST
    PL_RESIZER_BUFFER_INPUT_PORTS PL_RESIZER_BUFFER_OUTPUT_PORTS PL_RESIZER_GATE_CLONING
    PL_RESIZER_MAX_WIRE_LENGTH PL_RESIZER_REPAIR_TIE_FANOUT PL_RESIZER_TIE_SEPERATION
    PL_TIME_DRIVEN PL_WIRELENGTH_COEF PNR_EXCLUSION_CELL_LIST PRIMARY_SIGNOFF_TOOL
    RIPPLE_CARRY_ADDER_MAP ROUTING_CORES RUN_SPEF_STA RUN_VERILATOR SDC_FILE
    STD_CELL_GROUND_PINS STD_CELL_LIBRARY_CDL STD_CELL_POWER_PINS SYNTH_BUFFERING
    SYNTH_BUFFER_DIRECT_WIRES SYNTH_DEFINES SYNTH_ELABORATE_FLATTEN SYNTH_EXCLUSION_CELL_LIST
    SYNTH_FLAT_TOP SYNTH_MAX_TRAN SYNTH_NO_FLAT SYNTH_POWER_DEFINE SYNTH_USE_PG_PINS_DEFINES
    TIMING_VIOLATIONS_CORNERS TRACKS_INFO_FILE TRISTATE_BUFFER_MAP TRISTATE_CELL_PREFIX
    UNBUFFER_NETS USE_LIGHTER USE_SYNLIG VERILATOR_RELATIVE_INCLUDES VERILOG_FILES_BLACKBOX
    WIRE_RC_LAYER
""".split())
#: what a design is, as opposed to how it is hardened
_IDENTITY = frozenset({
    "DESIGN_NAME", "VERILOG_FILES", "CLOCK_PORT", "CLOCK_NET", "CLOCK_PERIOD", "DIE_AREA",
    "PDK", "STD_CELL_LIBRARY", "MACROS", "FP_DEF_TEMPLATE", "FP_SIZING", "FP_CORE_UTIL",
    "PL_TARGET_DENSITY_PCT"})


@dataclass
class Changed:
    """One setting that differs from the usual, in the direction that does harm."""

    setting: Setting
    value: Any
    usual: Any

    @property
    def key(self) -> str:
        return self.setting.key

    @property
    def text(self) -> str:
        usual = "" if self.usual is None else f" (usually {show(self.usual)})"
        return f"{self.key} is {show(self.value)}{usual}. {self.setting.effect}"

    def to_dict(self) -> dict[str, Any]:
        d = {"key": self.key, "value": self.value, "usual": self.usual,
             "effect": self.setting.effect}
        return {k: v for k, v in d.items() if v is not None}


def show(v: Any) -> str:
    s = v if isinstance(v, str) else json.dumps(v)
    return s if len(s) <= 100 else s[:99] + "…"


def config_keys(path: Optional[Path]) -> Optional[set[str]]:
    """The settings a config file names, under their present names. None if unreadable."""
    if path is None:
        return None
    try:
        found = set(_KEY_LINE.findall(read_source(path)))
    except (OSError, UnicodeDecodeError):
        return None
    return found | {new for new, olds in OLD_NAMES.items() if found & set(olds)}


def set_twice(path: Optional[Path]) -> set[str]:
    """Settings that a YAML config names more than once at the top level: the last counts."""
    if path is None or path.suffix == ".json":
        return set()
    try:
        keys = re.findall(r"^([A-Z][A-Z0-9_]+)[ \t]*:", read_source(path), re.M)
    except (OSError, UnicodeDecodeError):
        return set()
    return {k for k in keys if keys.count(k) > 1} if len(keys) < 2000 else set()


def config_drift(path: Optional[Path], resolved: dict[str, Any]) -> list[str]:
    """The top-level settings of a config file that a run certainly did not have: another
    plain value, or in YAML a name that LibreLane would have refused. File times cannot
    tell this: a checkout renews them, and so does an edit to a comment."""
    try:
        text = read_source(path) if path else ""
    except (OSError, UnicodeDecodeError):
        return []
    is_json = path is not None and path.suffix == ".json"
    if is_json:
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return []
        keys = [k for k in data if re.fullmatch(r"[A-Z][A-Z0-9_]+", k)] \
            if isinstance(data, dict) else []
    else:
        keys = re.findall(r"^([A-Z][A-Z0-9_]+)[ \t]*:", text, re.M)
    present = {old: new for new, olds in OLD_NAMES.items() for old in olds}
    out = []
    for key in dict.fromkeys(keys):
        name = present.get(key, key)
        if name not in resolved:
            known = key in _MORE_OLD_NAMES or key.startswith(("QUIT_ON_", "FP_PDN_"))
            if not is_json and not known and path is not None:
                out.append(key)
            continue
        now, then = data[key] if is_json else current_value(path, key), resolved[name]
        if not plain_value(now) or not plain_value(then) or isinstance(now, list) \
                is not isinstance(then, list):
            continue
        if not same_value(now, then):
            out.append(key)
    return out


def plain_value(v: Any) -> bool:
    """A number, a switch, a name or a list of numbers. Not a path or an expression, which
    a run records in another form."""
    if isinstance(v, list):
        return bool(v) and all(is_number(x) for x in v)
    return isinstance(v, bool) or is_number(v) or \
        isinstance(v, str) and bool(re.fullmatch(r"[\w.-]+", v))


def _pad_ring(resolved: dict[str, Any]) -> bool:
    """A chip with its own pads or a ring around the core. The core then has to leave room
    for them, and a large margin or a CORE_AREA is no mistake."""
    meta = resolved.get("meta")
    return bool(any(resolved.get(f"PAD_{s}") for s in ("SOUTH", "EAST", "NORTH", "WEST", "CFG"))
                or resolved.get("PDN_CORE_RING")
                or isinstance(meta, dict) and meta.get("flow") == "Chip")


def usual_value(s: Setting, resolved: dict[str, Any], target: tg.Target) -> tuple[bool, Any]:
    """(known, value)."""
    if target.key == tg.TINYTAPEOUT and s.key in _TINYTAPEOUT:
        return True, _TINYTAPEOUT[s.key]
    if target.key == tg.WAFER_SPACE and s.key in _WAFER_SPACE:
        return True, _WAFER_SPACE[s.key]
    if target.die_locked and s.key.startswith(_SHUTTLE_OWN):
        return False, None
    if target.key == tg.WAFER_SPACE and CORE in s.topics:
        return False, None  # the slot sets the core
    if s.key == "GPL_CELL_PADDING" and is_number(resolved.get("DPL_CELL_PADDING")):
        # detailed placement may not pad more than global placement
        return True, max(s.usual, resolved["DPL_CELL_PADDING"])
    return _per_pdk(s.usual, resolved)


def _per_pdk(v: Any, resolved: dict[str, Any]) -> tuple[bool, Any]:
    if not isinstance(v, dict):
        return True, v
    family = tg.tile_family(resolved.get("PDK")) or ""
    return family in v, v.get(family)


def _layer_rank(name: Any) -> Optional[int]:
    m = re.fullmatch(r"(li|met|Metal|TopMetal)(\d+)", str(name))
    if not m:
        return None
    return {"li": 0, "TopMetal": 10}.get(m.group(1), 1) + int(m.group(2))


def _does_harm(value: Any, usual: Any, worse: str) -> bool:
    if worse == SET:
        return value not in (None, "", [], {}, False)
    if worse in (ON, OFF):
        return value in (True, False) and bool(value) is (worse == ON) and value != usual
    if worse in (LAYER_LOWER, LAYER_HIGHER):
        a, b = _layer_rank(value), _layer_rank(usual)
        return a is not None and b is not None and (a < b if worse == LAYER_LOWER else a > b)
    if isinstance(value, (list, tuple)) and isinstance(usual, (list, tuple)):
        return any(_does_harm(a, b, worse) for a, b in zip(value, usual))
    if not is_number(value) or not is_number(usual):
        return False
    return value > usual + 1e-9 if worse == HIGHER else value < usual - 1e-9


def _acts(s: Setting, value: Any, usual: Any, resolved: dict[str, Any]) -> bool:
    """Whether this harmful value can matter, given the other settings."""
    layers, share = resolved.get("GRT_LAYER_ADJUSTMENTS"), resolved.get("GRT_ADJUSTMENT", 0.3)
    if s.key == "GRT_LAYER_ADJUSTMENTS":  # the router puts GRT_ADJUSTMENT where this has a 0
        return isinstance(value, (list, tuple)) and is_number(share) and any(
            is_number(v) and is_number(u) and v > (u or share) + 1e-9
            for v, u in zip(value, usual))
    if s.key == "GRT_ADJUSTMENT" and isinstance(layers, (list, tuple)) and layers:
        return any(v == 0 for v in layers)
    if DIODES in s.topics:
        return bool(resolved.get("RUN_HEURISTIC_DIODE_INSERTION"))
    if CORE in s.topics:
        return not _pad_ring(resolved)
    if s.key in ("RT_MAX_LAYER", "PDN_MULTILAYER") and resolved.get("PDN_MULTILAYER") is False:
        # both together are how LibreLane's manual hardens a macro
        family = tg.tile_family(resolved.get("PDK")) or ""
        top = BY_KEY["RT_MAX_LAYER"].usual.get(family)
        return s.key == "PDN_MULTILAYER" and not _does_harm(
            resolved.get("RT_MAX_LAYER"), top, LAYER_LOWER)
    least = _per_pdk(s.least, resolved)[1]
    if is_number(least) and is_number(value):
        return value >= least if s.worse == HIGHER else value < least
    return True


def changed(resolved: dict[str, Any], target: tg.Target, *topics: str) -> list[Changed]:
    """The author's settings that can do harm to one of ``topics``, in table order."""
    named = config_keys(target.config_path())
    meta = resolved.get("meta")
    version = str(meta.get("librelane_version") or "") if isinstance(meta, dict) else ""
    out = []
    for s in SETTINGS:
        if topics and not set(topics) & set(s.topics):
            continue
        value = resolved.get(s.key)
        if value is None:
            continue
        if s.key not in named if named is not None else s.pdk or not version.startswith("3.0"):
            continue
        known, usual = usual_value(s, resolved, target)
        if known and _does_harm(value, usual, s.worse) and _acts(s, value, usual, resolved):
            out.append(Changed(s, value, usual))
    return out


def other_keys(step_config: dict[str, Any], target: tg.Target) -> list[tuple[str, Any]]:
    """What else the config file sets that a step read. For a failure nobody recognises,
    this is the short list to look through. Not for a shuttle, whose template sets dozens."""
    if target.die_locked:
        return []
    named = config_keys(target.config_path()) or set()
    return [(k, step_config[k]) for k in sorted(named - _IDENTITY - set(BY_KEY))
            if step_config.get(k) is not None]


# --- the core ---------------------------------------------------------------

@dataclass
class CoreLoss:
    """A core that is smaller than the die allows."""

    now_um2: float
    usual_um2: float
    keys: list[str]
    margins: tuple[float, float]  # the usual ones, both sides summed
    now_size: tuple[float, float]


def _box(metrics: dict[str, Any], key: str) -> Optional[list[float]]:
    try:
        box = [float(x) for x in str(metrics[key]).split()]
    except (KeyError, ValueError):
        return None
    return box if len(box) == 4 and box[2] > box[0] and box[3] > box[1] else None


def usual_core(resolved: dict[str, Any], metrics: dict[str, Any], target: tg.Target
               ) -> Optional[CoreLoss]:
    """What the author's margins or CORE_AREA cost, if that is a lot. Only a fixed die
    loses room to them: with FP_SIZING relative the die grows instead."""
    if not target.fixed_die or target.key == tg.WAFER_SPACE or _pad_ring(resolved):
        return None
    die, core = _box(metrics, "design__die__bbox"), _box(metrics, "design__core__bbox")
    keys = [c.key for c in changed(resolved, target, CORE)]
    if die is None or core is None or not keys:
        return None
    by_area = "CORE_AREA" in keys
    keys = ["CORE_AREA"] if by_area else keys
    site = _SITES.get(tg.tile_family(resolved.get("PDK")) or "")
    margins = [0.0, 0.0]
    for side, axis, now in (("LEFT", 0, core[0] - die[0]), ("RIGHT", 0, die[2] - core[2]),
                            ("BOTTOM", 1, core[1] - die[1]), ("TOP", 1, die[3] - core[3])):
        key = f"{side}_MARGIN_MULT"
        usual = usual_value(BY_KEY[key], resolved, target)[1]
        mult = resolved.get(key)
        if not by_area and key not in keys:
            margins[axis] += now
        elif not by_area and is_number(mult) and mult > 0:
            margins[axis] += now * usual / mult
        elif site:
            margins[axis] += site[axis] * usual
        else:
            return None
    size = (die[2] - die[0] - margins[0], die[3] - die[1] - margins[1])
    now_size = (core[2] - core[0], core[3] - core[1])
    now = now_size[0] * now_size[1]
    if min(size) <= 0 or size[0] * size[1] < 1.15 * now:
        return None
    return CoreLoss(now, size[0] * size[1], keys, (margins[0], margins[1]), now_size)


# --- power straps over macros -----------------------------------------------

@dataclass
class MissedMacro:
    """A macro that no pair of horizontal power straps crosses."""

    instance: str
    bottom: float
    top: float
    straps: list[float]  # where the straps lie, power and ground


def missed_macro(resolved: dict[str, Any], metrics: dict[str, Any], root: Optional[Path]
                 ) -> Optional[MissedMacro]:
    """The first placed macro without a horizontal strap for both supplies, if its height
    and place are known. ``pdn_cfg.tcl`` puts the first strap ``PDN_HOFFSET`` above the
    core's lower edge, the ground strap beside it, and repeats both every ``PDN_HPITCH``."""
    core = _box(metrics, "design__core__bbox")
    v = [resolved.get(f"PDN_{k}") for k in ("HOFFSET", "HPITCH", "HWIDTH", "HSPACING")]
    macros = resolved.get("MACROS")
    if core is None or not all(is_number(x) for x in v) or v[1] <= 0 \
            or resolved.get("PDN_CFG") or not isinstance(macros, dict):
        return None
    offset, pitch, width, spacing = v
    if (core[3] - core[1]) / pitch > 10_000:
        return None
    first, straps = core[1] + offset, []
    while first < core[3]:
        straps += [first, first + width + spacing]
        first += pitch
    for macro in macros.values():
        if not isinstance(macro, dict) or not isinstance(macro.get("instances"), dict):
            continue
        lefs = macro.get("lef")
        lef = find_file(lefs[0], root) if isinstance(lefs, list) and lefs else None
        size = _lef_size(lef) if lef else None
        for name, inst in macro["instances"].items():
            at = inst.get("location") if isinstance(inst, dict) else None
            if size is None or not isinstance(at, (list, tuple)) or len(at) != 2 \
                    or not all(is_number(x) for x in at):
                continue
            turned = str(inst.get("orientation") or "N").lstrip("F") in ("E", "W", "R90", "R270")
            low, high = at[1], at[1] + size[0 if turned else 1]
            pairs = zip(straps[::2], straps[1::2])
            if not any(low <= a and b <= high for a, b in pairs):
                return MissedMacro(str(name), low, high, straps)
    return None


def _lef_size(path: Path) -> Optional[tuple[float, float]]:
    try:
        with open(path, "rb") as f:
            text = f.read(200_000).decode("utf-8", "replace")
    except OSError:
        return None
    m = re.search(r"^[ \t]*SIZE\s+(\d+(?:\.\d+)?)\s+BY\s+(\d+(?:\.\d+)?)\s*;", text, re.M)
    return (float(m.group(1)), float(m.group(2))) if m else None


# --- constraint files -------------------------------------------------------

@dataclass
class Constraints:
    """What a set of timing constraints asks for. None: we could not tell."""

    name: str  # the file, or "CLOCK_PERIOD" and friends for LibreLane's own
    custom: bool = False
    period: Optional[float] = None  # of the first clock
    setup_uncertainty: Optional[float] = None
    hold_uncertainty: Optional[float] = None
    clocks: int = 1
    #: the period of each clock, by name; None if the file computes it
    periods: dict[str, Optional[float]] = field(default_factory=dict)
    #: the file takes the period from CLOCK_PERIOD, so changing that acts
    follows_config: bool = True
    #: the settings that the file reads; None for LibreLane's own, which reads them all
    reads: Optional[frozenset[str]] = None
    #: the input and output delays grow with CLOCK_PERIOD
    delays_follow: bool = True
    #: "set_false_path -from [get_clocks clk]": every path that starts at a register
    false_from_clock: Optional[str] = None
    #: "set_case_analysis 0 [get_ports rst_n]": paths through a fixed net are not checked
    case_analysis: Optional[str] = None
    #: a multicycle path for setup, in a file with none for hold
    setup_multicycle: Optional[str] = None


_NUMBER = r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"


def _sdc_lines(text: str) -> list[str]:
    text = re.sub(r"\\\r?\n", " ", text)
    lines = [re.sub(r"(^|;)\s*#.*", "", ln).strip() for ln in text.splitlines()]
    known: dict[str, str] = {}
    out = []
    for ln in lines:
        ln = re.sub(r"\$\{?(\w+)\}?", lambda m: known.get(m.group(1), m.group(0)), ln)
        m = re.fullmatch(rf"set\s+(\w+)\s+(?:\{{|\")?({_NUMBER})(?:\}}|\")?", ln)
        if m:
            known[m.group(1)] = m.group(2)
        elif re.match(r"set\s+\w+\s", ln):
            known.pop(ln.split()[1], None)
        out.append(ln)
    return [ln for ln in out if ln]


def _clock_name(line: str, n: int) -> str:
    m = re.search(r"-name\s+[{\"]?([^\s{}\"\]]+)", line) or re.search(
        r"get_ports\s+[{\"]?([^\s{}\"\]]+)", line)
    return m.group(1) if m else f"#{n}"


def parse_sdc(text: str, name: str, resolved: Optional[dict[str, Any]] = None) -> Constraints:
    """The few numbers that decide most timing failures. Anything computed stays None,
    except a clock uncertainty that is simply the setting."""
    present = {old: new for new, olds in OLD_NAMES.items() for old in olds}
    reads = {present.get(k, k) for k in re.findall(r"env\((\w+)\)", text)}
    lines = _sdc_lines(text)
    more = any(re.match(r"source\b", ln) for ln in lines)  # another file, which can set anything
    c = Constraints(name, custom=True, reads=None if more else frozenset(reads))
    clocks = [ln for ln in lines if re.search(r"\bcreate_clock\b", ln)]
    c.clocks = len(clocks)
    for n, ln in enumerate(clocks):
        m = re.search(rf"-period\s+[{{\"]?({_NUMBER})(?=[\s}}\"\]]|$)", ln)
        c.periods[_clock_name(ln, n)] = float(m.group(1)) if m else None
    c.period = next(iter(c.periods.values()), None)
    c.follows_config = c.period is None and (more or bool(clocks) and "CLOCK_PERIOD" in text)
    c.setup_uncertainty = c.hold_uncertainty = None if more else 0.0
    delays = [ln for ln in lines if re.match(r"set_(?:in|out)put_delay\b", ln)]
    c.delays_follow = more if not delays else not all(
        re.search(rf"(?:^|\s)(?<!-)({_NUMBER})(?=\s|$)", ln) for ln in delays)
    for ln in lines:
        if ln.startswith("set_clock_uncertainty"):
            m = re.search(rf"\s({_NUMBER})(?=\s|$)", ln)
            env = re.search(r"\$::env\((\w+)\)", ln)
            v: Any = None
            if "expr" not in ln:
                v = m.group(1) if m else (resolved or {}).get(
                    present.get(env.group(1), env.group(1))) if env else None
            v = float(v) if m and v or is_number(v) else None
            if "-hold" not in ln:
                c.setup_uncertainty = v
            if "-setup" not in ln:
                c.hold_uncertainty = v
        elif re.match(r"set_false_path\s+-from\s+\[(?:get_clocks|all_clocks)\b[^\]]*\]\s*$", ln):
            c.false_from_clock = ln[:200]
        elif ln.startswith("set_case_analysis"):
            c.case_analysis = c.case_analysis or ln[:200]
        elif ln.startswith("set_multicycle_path") and "-setup" in ln:
            c.setup_multicycle = c.setup_multicycle or ln[:200]
    if any(ln.startswith("set_multicycle_path") and "-hold" in ln for ln in lines):
        c.setup_multicycle = None
    return c


def find_file(path: Any, root: Optional[Path]) -> Optional[Path]:
    """A file of the project by the path a run recorded. The run may have been made in a
    container or on another machine, so a path that ends the same way will do. Never a file
    outside the project: the path comes from the run directory, which can be anyone's."""
    if root is None or not isinstance(path, str) or not path or "\0" in path:
        return None
    parts = [p for p in Path(path).parts if p not in ("/", ".")]
    if ".." in parts:
        return None
    try:
        top = root.resolve()
        candidates = [Path(path)] if Path(path).is_absolute() else []
        candidates += [top.joinpath(*parts[i:]) for i in range(max(0, len(parts) - 6), len(parts))]
        for p in candidates:
            if p.is_file() and top in p.resolve().parents:
                return p
    except OSError:
        pass
    return None


def _sdc_path(resolved: dict[str, Any], stage: str) -> Any:
    """Signoff takes the file of place and route if it has none of its own."""
    own = resolved.get("SIGNOFF_SDC_FILE") if stage == "SIGNOFF" else None
    return own or resolved.get("PNR_SDC_FILE") or resolved.get("FALLBACK_SDC") \
        or resolved.get("FALLBACK_SDC_FILE")


def constraints(resolved: dict[str, Any], root: Optional[Path], stage: str
                ) -> Optional[Constraints]:
    """The constraints of ``stage`` ("PNR" or "SIGNOFF"). None if they are in a file that
    is not here to read."""
    path = _sdc_path(resolved, stage)
    if not path or str(path).endswith("librelane/scripts/base.sdc"):
        def num(key: str) -> Optional[float]:
            v = resolved.get(key)
            return float(v) if is_number(v) else None

        unc, period = num("CLOCK_UNCERTAINTY_CONSTRAINT"), num("CLOCK_PERIOD")
        clock = resolved.get("CLOCK_PORT")
        clock = clock[0] if isinstance(clock, list) and clock else clock
        return Constraints("CLOCK_PERIOD", period=period, setup_uncertainty=unc,
                           hold_uncertainty=unc, periods={str(clock): period})
    file = find_file(path, root)
    if file is None:
        return None
    try:
        c = parse_sdc(read_source(file), file.name, resolved)
    except (OSError, UnicodeDecodeError):
        return None
    period = resolved.get("CLOCK_PERIOD")
    if c.follows_config and is_number(period):
        c.period = float(period)
        if c.clocks == 1:
            c.periods = dict.fromkeys(c.periods, c.period)
    return c


#: what LibreLane passes on through its SDC file, so a custom one can leave it out
_VIA_SDC = frozenset({"IO_DELAY_CONSTRAINT", "CLOCK_UNCERTAINTY_CONSTRAINT",
                      "TIME_DERATING_CONSTRAINT",
                      "OUTPUT_CAP_LOAD", "MAX_FANOUT_CONSTRAINT"})


def reaches_timing(key: str, sdc: Optional[Constraints]) -> bool:
    """Whether a setting acts under these constraints. Not, if a custom file ignores it."""
    if key not in _VIA_SDC:
        return True
    return sdc is not None and (sdc.reads is None or key in sdc.reads)


@dataclass
class Mismatch:
    """Signoff asks for more than place and route worked for."""

    file: str
    ns: float  # how much slack the difference costs
    what: list[str] = field(default_factory=list)


def _same_clock(a: Constraints, b: Constraints, clock: Optional[str]
                ) -> tuple[Optional[float], Optional[float]]:
    """The period of one clock in both. With one clock in each, its name does not matter."""
    if clock and clock in a.periods and clock in b.periods:
        return a.periods[clock], b.periods[clock]
    if len(a.periods) == len(b.periods) == 1:
        return a.period, b.period
    return None, None


def stricter_signoff(resolved: dict[str, Any], root: Optional[Path], kind: str,
                     clock: Optional[str] = None) -> Optional[Mismatch]:
    """How much more signoff asks for than place and route did, for ``setup`` or ``hold``.
    ``clock`` is that of the failing path."""
    if _sdc_path(resolved, "PNR") == _sdc_path(resolved, "SIGNOFF"):
        return None
    pnr, sign = (constraints(resolved, root, s) for s in ("PNR", "SIGNOFF"))
    if pnr is None or sign is None:
        return None
    out = Mismatch(sign.name if sign.custom else pnr.name, 0.0)
    who = sign.name if sign.custom else "signoff"
    was, now = _same_clock(pnr, sign, clock)
    if kind == SETUP and was and now and now < was:
        out.ns += was - now
        out.what.append(f"{who} sets the clock period to {now:g} ns, but place and "
                        f"route worked with {was:g} ns")
    a, b = ((c.setup_uncertainty if kind == SETUP else c.hold_uncertainty) for c in (pnr, sign))
    if a is not None and b is not None and a < b:
        out.ns += b - a
        out.what.append(f"{who} takes {b:g} ns of clock uncertainty from every {kind} check, "
                        f"but place and route used {a:g} ns")
    return out if out.what else None


__all__ = ["BY_KEY", "SETTINGS", "Changed", "Constraints", "CoreLoss", "Mismatch", "Setting",
           "MissedMacro", "changed", "config_drift", "config_keys", "constraints", "find_file",
           "missed_macro", "other_keys", "parse_sdc", "reaches_timing", "same_value", "set_twice", "show",
           "stricter_signoff", "usual_core", "usual_value"]
