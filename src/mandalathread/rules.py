"""The rule table: from what a run says went wrong to what may fix it.

One table for everyone: ``diagnose``, ``classify``, the iterate loop, the report
card and the MCP tools all call :func:`propose`. A rule sees a :class:`Context`
(failed gates, tool errors of the stopped step, resolved config, target) and
returns :class:`Fix` objects.

Ground rules, each learned from a real run where breaking it gave bad advice:

* **Match exact codes at error level.** ``GRT-``/``DRT-`` prefixes call an
  unplaced pad cell or a router bug "congestion".
* **Never propose a setting that cannot act.** ``FP_CORE_UTIL`` is ignored when
  ``FP_SIZING`` is ``absolute``; a target density below the utilization is raised
  back by the placer (``GPL-0302``).
* **A waiver is not a fix.** ``ERROR_ON_*``, ``RUN_LVS`` or narrower
  ``*_VIOLATION_CORNERS`` never appear here.
* **Say how we know.** Every fix carries an evidence level and a source.
* **No rule, no guess.** Unknown failures return no fix; the caller shows the
  evidence.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from . import targets as tg
from .edits import read_source
from .evidence import Evidence, ToolError
from .gates import FAIL, WAIVED, GateResult, by_corner, evaluate, is_number
from .runstate import RunState

# --- how sure are we? -------------------------------------------------------
MEASURED = "measured"  # we hardened a design with and without the change
OBSERVED = "observed"  # a public project went from failing to passing with it
DOCUMENTED = "documented"  # LibreLane or OpenROAD source or docs say so
INFERRED = "inferred"  # follows from the message; not tested

# --- what kind of change is it? ---------------------------------------------
CONFIG = "config"  # a LibreLane variable
INFO_YAML = "info.yaml"  # Tiny Tapeout project file
RTL = "rtl"
INSPECT = "inspect"  # look at something first
RETRY = "retry"

LL = "https://github.com/librelane/librelane/blob/3.0.19/librelane/"
OR = "https://github.com/The-OpenROAD-Project/OpenROAD/blob/dcf3613/src/"

#: a setup miss this small is worth a repair pass before touching the clock (ns).
#: On our PWM tile (sky130, 3.6 ns clock) the pass gained 0.01 ns, so not much.
SMALL_SETUP_SLACK_NS = 0.1
#: placement gets hard above this; used to pick a new FP_CORE_UTIL
TARGET_UTIL_PCT = 80.0
MIN_CORE_UTIL = 5
#: below this many cells the logic was almost certainly optimised away
SUSPICIOUS_INSTANCE_COUNT = 5
#: LibreLane's default for PL_RESIZER_HOLD_SLACK_MARGIN
HOLD_MARGIN_NS = 0.1
#: cell area AREA 0 saved over DELAY 4 on our 4-tap dot product, sky130, 3.0.4
#: (18232 against 23810 um2). One design, so it only orders the suggestions.
AREA0_SAVING = 0.23
#: below this the cells are not what fills the tile
ROOMY_UTIL_PCT = 60.0


@dataclass
class Fix:
    name: str
    title: str  # one imperative sentence
    why: str
    kind: str = CONFIG
    changes: dict[str, Any] = field(default_factory=dict)
    evidence: str = INFERRED
    source: str = ""
    caution: str = ""
    #: the iterate loop may apply it without asking (it is guarded and logged)
    auto: bool = False
    #: PDK families the numbers were tried on; empty = nobody has measured them
    validated_pdks: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in asdict(self).items() if v not in ("", {}, ())}
        d["auto"] = self.auto
        return d

    @property
    def rationale(self) -> str:
        return self.why

    @property
    def config_changes(self) -> dict[str, Any]:
        """LibreLane variables to set; empty for RTL, info.yaml and inspections."""
        return dict(self.changes) if self.kind == CONFIG else {}


@dataclass
class Context:
    resolved: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    gates: list[GateResult] = field(default_factory=list)
    evidence: Evidence = field(default_factory=Evidence)
    target: tg.Target = field(default_factory=lambda: tg.Target(tg.GENERIC))
    step_id: Optional[str] = None  # the step that stopped the flow, if one did
    clock_hz: Optional[float] = None  # Tiny Tapeout info.yaml

    @property
    def aborted(self) -> bool:
        return self.step_id is not None

    @property
    def util_pct(self) -> Optional[float]:
        """Utilization as the placer saw it, else as last reported."""
        if self.evidence.placement_util_pct is not None:
            return self.evidence.placement_util_pct
        for e in self.evidence.errors:  # the message itself carries it
            m = re.match(r"Utilization ([\d.]+) ?% exceeds", e.message)
            if m:
                return float(m.group(1))
        u = self.metrics.get("design__instance__utilization")
        return u * 100 if is_number(u) else None

    @property
    def core_um2(self) -> Optional[float]:
        if self.evidence.placement_core_um2:
            return self.evidence.placement_core_um2
        a = self.metrics.get("design__core__area")
        return a if is_number(a) and a > 0 else None

    def cfg(self, key: str, default: Any = None) -> Any:
        v = self.resolved.get(key)
        return default if v is None else v

    def num(self, key: str, default: float) -> float:
        try:
            return float(self.cfg(key, default))
        except (TypeError, ValueError):
            return default

    def failed(self, check: str) -> Optional[GateResult]:
        return next((g for g in self.gates
                     if g.check == check and g.status in (FAIL, WAIVED)), None)


def build_context(state: RunState, evidence: Evidence, gates: list[GateResult],
                  target: Optional[tg.Target] = None) -> Context:
    target = target or tg.detect(state.run_dir, state.resolved)
    step = state.aborted_step
    return Context(
        resolved=state.resolved, metrics=state.metrics(), gates=gates,
        evidence=evidence, target=target,
        step_id=(step.step_id or step.name) if step else None,
        clock_hz=read_clock_hz(target))


def context_from_metrics(metrics: dict[str, Any], resolved: dict[str, Any]) -> Context:
    """For callers that hold metrics and config but no run directory."""
    return Context(resolved=resolved, metrics=metrics,
                   gates=evaluate(metrics, resolved),
                   target=tg.detect(None, resolved))


def read_clock_hz(target: tg.Target) -> Optional[float]:
    if target.key != tg.TINYTAPEOUT or target.repo_root is None:
        return None
    try:
        text = read_source(Path(target.repo_root) / "info.yaml")
    except (OSError, UnicodeDecodeError):
        return None
    m = re.search(r"^[ \t]*clock_hz:\s*[\"']?([\d_.eE+]+)", text, re.M)
    try:
        hz = float(m.group(1).replace("_", "")) if m else 0.0
    except ValueError:
        return None
    return hz or None


Rule = Callable[[Context], list[Fix]]
_CODE_RULES: dict[str, list[Callable[[Context, ToolError], list[Fix]]]] = {}
_CHECK_RULES: dict[str, list[Callable[[Context, GateResult], list[Fix]]]] = {}
_STEP_RULES: list[Rule] = []


def for_code(*codes: str):
    def deco(fn):
        for c in codes:
            _CODE_RULES.setdefault(c, []).append(fn)
        return fn
    return deco


def for_check(*checks: str):
    def deco(fn):
        for c in checks:
            _CHECK_RULES.setdefault(c, []).append(fn)
        return fn
    return deco


def for_step(fn: Rule) -> Rule:
    _STEP_RULES.append(fn)
    return fn


def propose(ctx: Context) -> list[Fix]:
    """Every fix that applies, best first, without duplicates."""
    out: list[Fix] = []
    if ctx.aborted:
        by_code = [f for err in ctx.evidence.errors
                   for rule in _CODE_RULES.get(err.code or "", []) for f in rule(ctx, err)]
        by_step = [f for rule in _STEP_RULES for f in rule(ctx)]
        # In an optional step, a free setting comes before a larger die.
        out = by_step + by_code if ctx.step_id in _OPTIONAL_STEPS else by_code + by_step
    for gate in ctx.gates:
        if gate.status in (FAIL, WAIVED):
            for rule in _CHECK_RULES.get(gate.check, []):
                out += rule(ctx, gate)
    out += _general(ctx)
    seen: set[str] = set()
    uniq = []
    for f in out:
        key = f.name + repr(sorted(f.changes.items(), key=lambda kv: kv[0]))
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq


# --- area: the design does not fit ------------------------------------------

def _core_scale(ctx: Context, goal_pct: float) -> Optional[float]:
    """How many times larger the core has to be for ``goal_pct`` utilization. Macros keep
    their size, so with them this is not simply the ratio of the two percentages."""
    util, core, ev = ctx.util_pct, ctx.core_um2, ctx.evidence
    if not util:
        return None
    if not core or ev.placement_movable_um2 is None:
        return util / goal_pct
    return (100 * ev.placement_movable_um2 / goal_pct + (ev.placement_fixed_um2 or 0)) / core


def _need_area_fixes(ctx: Context) -> list[Fix]:
    """More room, by whatever means this target allows."""
    util, core = ctx.util_pct, ctx.core_um2
    t = ctx.target
    out: list[Fix] = []

    if t.key == tg.TINYTAPEOUT:
        advice = None
        if util and core and t.tile_table:
            movable = ctx.evidence.placement_movable_um2
            advice = tg.suggest_tiles(
                util / 100 * core if movable is None else movable, t.tile_table,
                tg.core_margins(ctx.metrics), t.tiles,
                fixed_um2=0 if movable is None else ctx.evidence.placement_fixed_um2 or 0)
        if advice and advice.tiles:
            out.append(Fix(
                "tt_more_tiles", f"Use tiles: \"{advice.tiles}\" in info.yaml"
                + (f" (now {t.tiles})" if t.tiles else "") + ".",
                f"The cells need {util:.0f} % of {_free_space(ctx, 'the current tile')}. "
                f"On {advice.tiles} "
                f"they would fill about {advice.projected_util_pct:.0f} %.",
                INFO_YAML, {"tiles": advice.tiles}, MEASURED,
                LL + "scripts/openroad/floorplan.tcl",
                caution="More tiles cost more, and not every shuttle offers every size. "
                "The estimate counts cell area only, so routing may still need more."))
        elif advice:
            out.append(Fix(
                "tt_too_big", "Make the design smaller.",
                f"No Tiny Tapeout tile is big enough: even {advice.largest} would be "
                f"{advice.largest_util_pct:.0f} % full.", RTL, evidence=INFERRED))
        else:
            out.append(Fix("tt_more_tiles", "Use a larger tiles: value in info.yaml.",
                           "The tile size is fixed by the shuttle, so more tiles is the "
                           "only way to get more area.", INFO_YAML, evidence=INFERRED))
    elif t.key == tg.WAFER_SPACE:
        out.append(Fix(
            "ws_larger_slot", "Use a larger slot, or make the design smaller.",
            "The slot fixes the die and core area, so no setting in "
            "librelane/config.yaml can make more room.", INSPECT, evidence=DOCUMENTED,
            source="https://github.com/wafer-space/gf180mcu-project-template",
            caution="A larger slot is a purchase, not just an edit."))
    elif t.fixed_die:
        changes = {}
        die = ctx.cfg("DIE_AREA")
        if (util and isinstance(die, (list, tuple)) and len(die) == 4
                and not ctx.cfg("CORE_AREA") and not ctx.cfg("FP_DEF_TEMPLATE")):
            try:
                x0, y0, x1, y1 = (float(v) for v in die)
                k = max(1.05, _core_scale(ctx, tg.COMFORTABLE_UTIL_PCT) or 0)
                changes = {"DIE_AREA": [x0, y0, x1, float(math.ceil(y0 + (y1 - y0) * k))]}
            except (TypeError, ValueError):
                changes = {}
        out.append(Fix(
            "larger_die", "Give the design a larger DIE_AREA.",
            "FP_SIZING is absolute, so the die is exactly DIE_AREA and FP_CORE_UTIL is "
            "ignored." + (f" The cells need {util:.0f} % of {_free_space(ctx, 'it')}." if util else ""),
            CONFIG, changes, MEASURED, LL + "scripts/openroad/floorplan.tcl",
            caution="Check that the new outline still suits the place this block goes."))
    else:
        cur = ctx.num("FP_CORE_UTIL", 50)
        if util and util > TARGET_UTIL_PCT:
            new = math.floor(cur / (_core_scale(ctx, TARGET_UTIL_PCT) or 1))
        else:
            new = int(cur) - 10
        new = max(MIN_CORE_UTIL, min(int(cur) - 5, new))
        if new < cur:
            out.append(Fix(
                "lower_core_util", f"Lower FP_CORE_UTIL from {cur:g} to {new}.",
                "The die is sized from FP_CORE_UTIL, so a lower value makes it larger."
                + (f" Placement saw {util:.0f} % utilization." if util else ""),
                CONFIG, {"FP_CORE_UTIL": new}, MEASURED,
                LL + "scripts/openroad/floorplan.tcl", auto=True,
                validated_pdks=("sky130",)))

    synth = _area_synthesis_fix(ctx)
    if synth:
        # A free setting that may be enough comes before one that costs tiles.
        enough = util is not None and util * (1 - AREA0_SAVING) <= TARGET_UTIL_PCT
        out.insert(0, synth) if enough else out.append(synth)
    return out


def _free_space(ctx: Context, whole: str) -> str:
    fixed, core = ctx.evidence.placement_fixed_um2, ctx.core_um2
    macros = bool(fixed and core and fixed > 0.15 * core)  # tap cells take a few percent
    return "the space that the macros leave free" if macros else whole


def _area_synthesis_fix(ctx: Context) -> Optional[Fix]:
    strategy = str(ctx.cfg("SYNTH_STRATEGY", ""))
    if not strategy.startswith("DELAY"):
        return None
    util = ctx.util_pct
    short = util is not None and util * (1 - AREA0_SAVING) > 100
    return Fix(
        "synth_for_area", "Set SYNTH_STRATEGY to \"AREA 0\".",
        f"This run synthesised for speed ({strategy}), which uses more area. On our "
        f"sky130 test design AREA 0 needed {AREA0_SAVING:.0%} less."
        + (" That alone will not be enough here." if short else ""),
        CONFIG, {"SYNTH_STRATEGY": "AREA 0"}, MEASURED,
        LL + "steps/pyosys.py", auto=True, validated_pdks=("sky130",),
        caution="Setup timing may get worse. LibreLane 3.1 made DELAY 4 the default; "
        "3.0 used AREA 0.")


def _density_fix(ctx: Context, why: str, evidence: str = OBSERVED) -> list[Fix]:
    """Spread the cells, but only if the target density can act."""
    util = ctx.util_pct
    target = ctx.cfg("PL_TARGET_DENSITY_PCT")
    if not is_number(target) or util is None or ctx.evidence.density_raised:
        return []
    floor = math.ceil(util) + 2
    new = max(floor, int(target) - 10)
    if new > target - 3:
        return []
    return [Fix(
        "lower_density", f"Lower PL_TARGET_DENSITY_PCT from {target:g} to {new}.",
        why + f" The cells fill {util:.0f} % of the core, so there is room to spread "
        "them.", CONFIG, {"PL_TARGET_DENSITY_PCT": new}, evidence, auto=True,
        caution=f"Values below about {floor} do nothing: the placer raises them again.")]


@for_code("GPL-0301")
def _over_100(ctx: Context, err: ToolError) -> list[Fix]:
    return _need_area_fixes(ctx)


@for_code("DPL-0036")
def _detailed_placement(ctx: Context, err: ToolError) -> list[Fix]:
    out: list[Fix] = []
    if "PostGRT" not in (ctx.step_id or ""):
        out += _density_fix(ctx, "Cells inserted after placement found no legal spot.")
    return out + _need_area_fixes(ctx)


@for_code("GPL-0305")
def _diverged(ctx: Context, err: ToolError) -> list[Fix]:
    if "diverged" not in err.message:
        return []  # the code has a second, unrelated meaning
    return _density_fix(ctx, "Global placement diverged, which a lower density has "
                        "cured before.") or _need_area_fixes(ctx)


@for_code("GPL-0120")
def _macro_too_big(ctx: Context, err: ToolError) -> list[Fix]:
    where = {tg.TINYTAPEOUT: "Pick a tiles: value in info.yaml that is wider and taller "
             "than the macro.", tg.WAFER_SPACE: "Use a larger slot or a smaller macro."
             }.get(ctx.target.key, "Enlarge the die or use a smaller macro.")
    return [Fix("macro_larger_than_core", where, "A macro does not fit inside the core.",
                INFO_YAML if ctx.target.key == tg.TINYTAPEOUT else INSPECT,
                evidence=OBSERVED)]


# --- routing ----------------------------------------------------------------

@for_code("GRT-0116")
def _congestion(ctx: Context, err: ToolError) -> list[Fix]:
    out = _density_fix(ctx, "The global router ran out of tracks.")
    util = ctx.util_pct
    if util is None or util >= ROOMY_UTIL_PCT:
        return out + _need_area_fixes(ctx)
    # Plenty of empty core: wires are the problem, and a bigger tile may not exist.
    out.append(Fix(
        "less_wiring", "Look for wide multiplexers, register files and buses in the RTL.",
        f"The cells fill only {util:.0f} % of the core, so the design is short of wiring "
        "tracks, not of area. The table at the end of the step's log shows which metal "
        "layer overflows.", RTL))
    synth = _area_synthesis_fix(ctx)
    return out + ([synth] if synth else [])


@for_code("DRT-0218")
def _guide_not_connected(ctx: Context, err: ToolError) -> list[Fix]:
    fixes = _density_fix(ctx, "The detailed router could not connect a net. This has "
                         "behaved like local congestion.", INFERRED)
    for f in fixes:
        f.auto = False
        f.caution += " The link to congestion rests on a few runs only."
    return fixes


@for_code("GRT-0010")
def _instance_not_placed(ctx: Context, err: ToolError) -> list[Fix]:
    if tg.tile_family(str(ctx.cfg("PDK", ""))) != "ihp-sg13cmos5l":
        return []
    cur = [str(c) for c in ctx.cfg("EXTRA_EXCLUDED_CELLS", [])]
    pattern = "sg13cmos5l_IOPad*"
    if pattern in cur:
        return []
    return [Fix(
        "exclude_pad_cells", f"Add \"{pattern}\" to EXTRA_EXCLUDED_CELLS.",
        "On this PDK, synthesis can pick an I/O pad cell as a buffer. Pads are never "
        "placed inside a tile, so routing then stops.",
        CONFIG, {"EXTRA_EXCLUDED_CELLS": cur + [pattern]}, OBSERVED, auto=True)]


@for_code("GRT-0183")
def _router_bug(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix("nudge_router", "Change PL_TARGET_DENSITY_PCT by 1 and run again.",
                "This is a fault inside the router, not in your design. A slightly "
                "different placement usually avoids it.", RETRY, evidence=OBSERVED)]


@for_code("DRT-0073", "DRT-1231")
def _pin_access(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix("macro_pin_access", "Move the macro onto the routing grid, or check the "
                "pin shapes in its LEF.",
                "The router cannot reach a macro pin.", INSPECT)]


@for_code("GRT-0209")
def _pin_outside(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix("pin_outside_die", "Make the pin placement (or DEF template) match the "
                "die size.", "A pin lies outside the die.", INSPECT)]


# --- floorplan, power grid, macros ------------------------------------------

@for_code("ORD-2013")
def _no_lef(ctx: Context, err: ToolError) -> list[Fix]:
    m = re.search(r"instance (\S+) LEF master (\S+) not found", err.message)
    name = m.group(2) if m else "the macro"
    return [Fix(
        "declare_macro", f"Declare {name} under MACROS with its lef and gds files.",
        f"The netlist uses {name}"
        + (f" (instance {m.group(1)})" if m else "")
        + ", but no LEF describes it, so there is nothing to place.", INSPECT,
        evidence=DOCUMENTED, source=LL + "config/flow.py",
        caution="If it is meant to be ordinary logic, its source file is missing instead.")]


@for_code("PDN-0233")
def _pdn_not_connected(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix(
        "macro_pins_meet_no_strap", "Give the macro's power pins a strap they can connect to.",
        "The power grid generator found nothing to join to the macro's supply. Compare the "
        "layer of the power pins in its LEF with PDN_VERTICAL_LAYER and "
        "PDN_HORIZONTAL_LAYER: straps on the pins' own layer cannot be joined with vias. A "
        "PDN_CFG script can add what is missing.", INSPECT)]


@for_code("PDN-0179")
def _pdn_channel(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix(
        "macro_power", "Move the macro so that power straps cross it, or widen the gap "
        "beside it.", "The power grid could not be completed around a macro.", INSPECT,
        evidence=OBSERVED)]


@for_code("PDN-0190")
def _pdn_rows(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix("macro_covers_rows", "Leave some standard-cell rows free of macros.",
                "The power grid generator found no usable rows, which happens when a "
                "macro covers the whole tile.", INSPECT)]


@for_code("PDN-0217")
def _pdn_grid(ctx: Context, err: ToolError) -> list[Fix]:
    return [Fix("pdn_cfg_grid", "Fix the grid name in your PDN_CFG script.",
                "The script adds to a power grid that it never defines.", INSPECT)]


# --- timing -----------------------------------------------------------------

def _period_needed(ctx: Context, slack: float) -> Optional[float]:
    period = ctx.num("CLOCK_PERIOD", 0)
    if period <= 0:
        return None
    need = (period - slack) * 1.05
    return math.ceil(round(need * 10, 6)) / 10


@for_check("Checker.SetupViolations")
def _setup(ctx: Context, gate: GateResult) -> list[Fix]:
    if not gate.corners and gate.note:
        return []  # a wildcard problem, not a timing one
    slack = gate.worst_slack_ns
    if slack is None or slack >= 0:
        return []
    out: list[Fix] = []
    period = ctx.num("CLOCK_PERIOD", 0)
    need = _period_needed(ctx, slack)
    declared = 1e9 / ctx.clock_hz if ctx.clock_hz else None
    if declared and period and declared > period * 1.01 and need and declared >= need:
        out.append(Fix(
            "clock_matches_info", f"Set CLOCK_PERIOD to {declared:.2f}.",
            f"info.yaml says the clock is {ctx.clock_hz / 1e6:g} MHz, which is "
            f"{declared:.2f} ns, but the design was hardened for {period:g} ns.",
            CONFIG, {"CLOCK_PERIOD": round(declared, 2)}, OBSERVED, auto=False))
        return out
    if slack >= -SMALL_SETUP_SLACK_NS and not ctx.cfg("RUN_POST_GRT_RESIZER_TIMING"):
        out.append(Fix(
            "setup_repair_after_routing", "Set RUN_POST_GRT_RESIZER_TIMING to true.",
            f"The miss is small ({-slack:.3f} ns). One more timing repair after global "
            "routing may close it without a slower clock; on our test tile it gained "
            "0.01 ns.",
            CONFIG, {"RUN_POST_GRT_RESIZER_TIMING": True}, MEASURED,
            LL + "flows/classic.py", auto=True, validated_pdks=("sky130",),
            caution="LibreLane marks this step experimental: it can run long or crash."))
    if need:
        also = " Change clock_hz in info.yaml to match." \
            if ctx.target.key == tg.TINYTAPEOUT else ""
        out.append(Fix(
            "relax_clock", f"Raise CLOCK_PERIOD from {period:g} to about {need:g}, "
            "or shorten the failing path.",
            f"The slowest path misses by {-slack:.2f} ns. The new value is an estimate "
            f"with 5 % to spare ({1000 / need:.1f} MHz).{also}",
            CONFIG, {"CLOCK_PERIOD": need}, OBSERVED,
            caution="This changes what the chip does, so it is your decision. It only "
            "works if a custom SDC file reads CLOCK_PERIOD."))
    return out


@for_check("Checker.HoldViolations")
def _hold(ctx: Context, gate: GateResult) -> list[Fix]:
    if not gate.corners and gate.note:
        return []
    slack = gate.worst_slack_ns or 0.0
    margin = ctx.num("PL_RESIZER_HOLD_SLACK_MARGIN", HOLD_MARGIN_NS)
    new = round(margin + max(0.05, -slack + 0.05), 2)
    # An author who went below the default had a reason: more margin adds buffers, and
    # one public design no longer fitted at the default.
    lowered = margin < HOLD_MARGIN_NS
    out: list[Fix] = []
    if new <= 1.0 and ctx.cfg("RUN_POST_CTS_RESIZER_TIMING", True):
        out.append(Fix(
            "raise_hold_margin",
            f"Raise PL_RESIZER_HOLD_SLACK_MARGIN from {margin:g} to {new:g}.",
            f"Hold misses by {-slack:.3f} ns. A larger margin makes the resizer add "
            "more delay after clock tree synthesis.",
            CONFIG, {"PL_RESIZER_HOLD_SLACK_MARGIN": new}, DOCUMENTED,
            LL + "steps/openroad.py", auto=not lowered,
            caution="Each hold buffer takes area; a nearly full design may stop fitting."))
    if not ctx.cfg("RUN_POST_GRT_RESIZER_TIMING"):
        out.insert(0 if lowered else len(out), Fix(
            "hold_repair_after_routing", "Set RUN_POST_GRT_RESIZER_TIMING to true.",
            f"Hold misses by {-slack:.3f} ns. This repairs hold again with routing-aware "
            "delays.",
            CONFIG, {"RUN_POST_GRT_RESIZER_TIMING": True}, OBSERVED,
            LL + "flows/classic.py",
            caution="LibreLane marks this step experimental: it can run long or crash."))
    return out


@for_check("Checker.SetupViolations", "Checker.HoldViolations",
           "Checker.MaxSlewViolations", "Checker.MaxCapViolations")
def _bad_wildcard(ctx: Context, gate: GateResult) -> list[Fix]:
    if gate.corners or "matches no corner" not in gate.note:
        return []
    return [Fix("fix_corner_wildcard", f"Correct {gate.control} so it names a real "
                "corner.", "LibreLane stops when a corner pattern matches nothing, "
                "because the check would cover nothing. Corners in this run: "
                + (", ".join(sorted(by_corner(ctx.metrics, gate.metric))) or "none") + ".",
                INSPECT, evidence=DOCUMENTED, source=LL + "steps/checker.py")]


# --- signoff checks ---------------------------------------------------------

@for_check("Checker.TrDRC")
def _routing_drc(ctx: Context, gate: GateResult) -> list[Fix]:
    # At the end of a run "utilization" counts fill cells, so only the placer's own
    # number says whether spreading can help.
    if ctx.evidence.placement_util_pct is None:
        if ctx.target.fixed_die:
            return [Fix("routing_room", "Give the router more room.",
                        "The detailed router left errors, which usually means the area "
                        "is too crowded.", INSPECT)]
        return _lower_util_step(ctx)
    return _density_fix(ctx, "The detailed router left errors, which usually means "
                        "crowding.") or _need_area_fixes(ctx)


def _lower_util_step(ctx: Context) -> list[Fix]:
    cur = ctx.num("FP_CORE_UTIL", 50)
    new = max(MIN_CORE_UTIL, int(cur) - 5)
    if new >= cur:
        return []
    return [Fix("lower_core_util", f"Lower FP_CORE_UTIL from {cur:g} to {new}.",
                "The detailed router left errors, which usually means crowding. A lower "
                "value makes the die larger.", CONFIG, {"FP_CORE_UTIL": new}, MEASURED,
                LL + "scripts/openroad/floorplan.tcl", auto=True,
                validated_pdks=("sky130",))]


@for_check("Checker.DisconnectedPins")
def _disconnected(ctx: Context, gate: GateResult) -> list[Fix]:
    return [Fix(
        "unused_inputs", "Check that the logic behind these pins survived synthesis.",
        "Inputs end up unconnected when nothing uses them. If nearly every input is "
        "listed, the whole design was optimised away, often because an output is "
        "constant or a clock or reset is not wired.", RTL, evidence=OBSERVED)]


@for_check("Checker.LVS")
def _lvs(ctx: Context, gate: GateResult) -> list[Fix]:
    lvs = ctx.evidence.lvs
    if lvs and lvs.bad_nets and lvs.layout_nets != lvs.netlist_nets:
        extra = (lvs.layout_nets or 0) - (lvs.netlist_nets or 0)
        nets = ", ".join(lvs.bad_nets[:5]) + (", ..." if len(lvs.bad_nets) > 5 else "")
        count = f"{abs(extra)} net{'s' if abs(extra) > 1 else ''}"
        why = (f"The layout has {count} more than the netlist, so a connection is open."
               if extra > 0 else
               f"The layout has {count} fewer than the netlist, so wires touch that should "
               "not.")
        return [Fix(
            "open_in_layout" if extra > 0 else "short_in_layout",
            f"Look at {nets} in the layout: "
            + ("it is in pieces." if extra > 0 else "it is joined to another net."),
            why + " Pins that Netgen lists as mismatched often only follow from this. If the "
            "net belongs to a macro, compare the macro's pins and power connections first.",
            INSPECT)]
    if lvs and lvs.cells:
        cells = "; ".join(f"{c}: {a} in the layout, {b} in the netlist"
                          for c, (a, b) in list(lvs.cells.items())[:5])
        return [Fix(
            "cells_differ", "Find out why the layout and the netlist hold different cells.",
            cells + ". The layout comes from the GDS files and the netlist from the flow, so "
            "for a macro check that its GDS, LEF and netlist are the same version.", INSPECT)]
    return [Fix(
        "read_lvs_report", "Read the end of the Netgen LVS report first.",
        "It names the nets that differ. Mismatched pins can mean that two nets are swapped, "
        "but often follow from one bad net elsewhere. Missing power nets usually mean "
        "unconnected macro power pins.", INSPECT)]


@for_check("Checker.IllegalOverlap", "Checker.XOR")
def _overlap(ctx: Context, gate: GateResult) -> list[Fix]:
    macros = ctx.cfg("MACROS")
    return [Fix(
        "check_macro_layout", "Check the macro positions and their GDS files."
        if macros else "Open the layout at the reported location.",
        "Overlaps and layout differences nearly always involve a macro or a custom GDS."
        if macros else "This design has no macros, so the cause is not obvious from "
        "the config.", INSPECT)]


@for_check("Checker.MaxSlewViolations", "Checker.MaxCapViolations")
def _slew_cap(ctx: Context, gate: GateResult) -> list[Fix]:
    if not gate.corners:
        return []
    var = "DESIGN_REPAIR_MAX_SLEW_PCT" if "Slew" in gate.check \
        else "DESIGN_REPAIR_MAX_CAP_PCT"
    cur = ctx.num(var, 20)
    if cur >= 50:
        return []
    return [Fix("raise_repair_margin", f"Raise {var} from {cur:g} to {cur + 10:g}.",
                "The repair step then aims further inside the limit, which leaves room "
                "for what routing adds.", CONFIG, {var: cur + 10}, DOCUMENTED,
                LL + "steps/openroad.py", caution="It adds buffers, which take area.")]


@for_check("Checker.YosysSynthChecks", "Checker.LintErrors",
           "Checker.LintTimingConstructs", "Checker.YosysUnmappedCells")
def _rtl_problem(ctx: Context, gate: GateResult) -> list[Fix]:
    what = {
        "Checker.YosysSynthChecks": (
            "fix_yosys_check", "Fix the RTL that Yosys names.",
            "Yosys found nets with several drivers, no driver, or a combinational loop."),
        "Checker.LintErrors": (
            "fix_lint", "Fix the RTL errors that Verilator lists.",
            "A MODMISSING error usually means a source file is not in the source list."),
        "Checker.LintTimingConstructs": (
            "remove_delays", "Remove #delays and event waits from the RTL, or put them "
            "inside an `ifdef.", "Synthesis ignores timing constructs, so the chip would "
            "not behave like the simulation."),
        "Checker.YosysUnmappedCells": (
            "unmapped_cells", "Find the latch or unusual flip-flop in the RTL.",
            "The standard-cell library has no cell for something in the design, often a "
            "latch or a flip-flop with both set and reset."),
    }[gate.check]
    return [Fix(what[0], what[1], what[2], RTL, evidence=OBSERVED)]


# --- rules about the step rather than a code --------------------------------

_OPTIONAL_STEPS = {
    "OpenROAD.ResizerTimingPostGRT": "RUN_POST_GRT_RESIZER_TIMING",
    "OpenROAD.RepairDesignPostGRT": "RUN_POST_GRT_DESIGN_REPAIR",
}


@for_step
def _optional_step(ctx: Context) -> list[Fix]:
    var = _OPTIONAL_STEPS.get(ctx.step_id or "")
    if var is None:
        return []
    out = []
    if var == "RUN_POST_GRT_DESIGN_REPAIR" and "DPL-0036" in ctx.evidence.codes():
        cur = ctx.num("GRT_DESIGN_REPAIR_MAX_SLEW_PCT", 10)
        if cur > 25:
            out.append(Fix(
                "smaller_slew_margin",
                f"Lower GRT_DESIGN_REPAIR_MAX_SLEW_PCT from {cur:g} to 25.",
                "A large margin makes this step insert more buffers than fit.",
                CONFIG, {"GRT_DESIGN_REPAIR_MAX_SLEW_PCT": 25}, OBSERVED))
    out.append(Fix(
        "disable_experimental_step", f"Set {var} back to false.",
        "The flow stopped inside an optional step that LibreLane marks experimental and "
        "leaves off by default.", CONFIG, {var: False}, DOCUMENTED,
        LL + "flows/classic.py", auto=True,
        caution="Whatever you turned it on for may show up again."))
    return out


@for_step
def _def_template(ctx: Context) -> list[Fix]:
    if ctx.step_id != "Odb.ApplyDEFTemplate":
        return []
    text = " ".join(ctx.evidence.error_log.other)
    if "not found in template" not in text:
        return []
    pins = sorted(set(re.findall(r"(\S+\[\d+\]|\b\w+) not found in template", text)))
    analog = any(p.startswith("ua[") for p in pins)
    return [Fix(
        "ports_match_template", "Make the top-level ports match the tile."
        + (" Remove the ua port." if analog else ""),
        "The top module has ports that the tile does not: " + ", ".join(pins[:8]) + "."
        + (" The digital flow has no analog pins, whatever analog_pins says. A design that "
           "needs them is drawn on Tiny Tapeout's analog template and submitted as a GDS "
           "file." if analog else ""),
        RTL, evidence=DOCUMENTED, source=LL + "steps/odb.py")]


@for_step
def _elaboration(ctx: Context) -> list[Fix]:
    if ctx.step_id not in ("Yosys.JsonHeader", "Yosys.Synthesis", "Verilator.Lint",
                           "Yosys.VHDLSynthesis"):
        return []
    if not ctx.evidence.errors:
        return []
    return [Fix("fix_rtl_error", "Fix the RTL error shown above.",
                "The tool could not read the design. Layout never started, so no config "
                "change will help.", RTL, evidence=OBSERVED)]


@for_step
def _silent_repair(ctx: Context) -> list[Fix]:
    """repair_design died without a message; seen with runaway buffering."""
    if ctx.step_id != "OpenROAD.RepairDesignPostGPL" or ctx.evidence.errors:
        return []
    cur = ctx.num("DESIGN_REPAIR_MAX_SLEW_PCT", 20)
    if cur <= 20:
        return []
    return [Fix(
        "smaller_repair_margin", f"Lower DESIGN_REPAIR_MAX_SLEW_PCT from {cur:g} to 20.",
        "The step ended without an error message. A large slew margin asks for many "
        "buffers, which costs time and memory.",
        CONFIG, {"DESIGN_REPAIR_MAX_SLEW_PCT": 20}, OBSERVED)]


# --- things that are wrong whatever the checks say --------------------------

def _general(ctx: Context) -> list[Fix]:
    out: list[Fix] = []
    if ctx.aborted:
        return out
    n = ctx.metrics.get("design__instance__count")
    if is_number(n) and 0 <= n < SUSPICIOUS_INSTANCE_COUNT:
        out.append(Fix(
            "near_zero_cells", "Find out why the design is empty.",
            f"Only {int(n)} cells are left. Synthesis removes logic that drives nothing, "
            "so an output is probably unconnected.", RTL, evidence=OBSERVED))
    ant = ctx.metrics.get("route__antenna_violation__count")
    if is_number(ant) and ant > 0:
        changes = {}
        for var in ("GRT_ANTENNA_REPAIR_ITERS", "DRT_ANTENNA_REPAIR_ITERS"):
            if ctx.num(var, 3) < 10:
                changes[var] = 10
        for var in ("GRT_ANTENNA_REPAIR_MARGIN", "DRT_ANTENNA_REPAIR_MARGIN"):
            if ctx.num(var, 10) < 20:
                changes[var] = 20
        if changes:
            out.append(Fix(
                "antenna_repair_effort", "Let the antenna repair try harder.",
                f"{int(ant)} nets still collect too much charge during manufacturing. "
                "More repair passes and a wider margin are the first thing to try.",
                CONFIG, changes, DOCUMENTED, LL + "steps/openroad.py", auto=True))
        elif not ctx.cfg("RUN_HEURISTIC_DIODE_INSERTION"):
            out.append(Fix(
                "antenna_heuristic_diodes", "Set RUN_HEURISTIC_DIODE_INSERTION to true.",
                "Repair alone did not clear the antenna violations. This adds diodes "
                "near long nets before routing.",
                CONFIG, {"RUN_HEURISTIC_DIODE_INSERTION": True}, DOCUMENTED,
                LL + "steps/odb.py", auto=True,
                caution="LibreLane warns of overlaps when GPL_CELL_PADDING is 0."
                if ctx.num("GPL_CELL_PADDING", 0) == 0 else ""))
    return out
