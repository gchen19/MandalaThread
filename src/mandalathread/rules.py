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
* **Question the author's own settings first.** A margin, an adjustment or an SDC file
  that is far from the usual explains a failure better than "too big" or "too slow", and
  while one is in play no other fix is applied automatically.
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

from . import settings as st
from . import targets as tg
from .doubts import macro_power
from .edits import read_source
from .evidence import Evidence, ToolError
from .gates import (
    FAIL,
    HOLD_CHECK,
    NOT_REPORTED,
    SETUP_CHECK,
    WAIVED,
    GateResult,
    by_corner,
    evaluate,
    is_number,
)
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
#: below this a few routing errors are not crowding. Public Tiny Tapeout runs with some
#: left were fuller; ours at 2 % had an obstruction over the macro's pins.
SPARSE_UTIL_PCT = 30.0
#: a config that changed more than this is better read than listed
MAX_QUESTIONS = 3
#: a clock change that gains less than this per ns is no fix
MIN_CLOCK_GAIN = 0.1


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
    def questions_setting(self) -> bool:
        """Whether this puts a value of the author's in doubt."""
        return self.name.startswith("check_setting_")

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
            v = float(self.cfg(key, default))
        except (TypeError, ValueError, OverflowError):
            return default
        return v if math.isfinite(v) else default

    def changed(self, *topics: str) -> list[st.Changed]:
        """The author's settings that can do harm to ``topics`` and that act in this run."""
        found = st.changed(self.resolved, self.target, *topics)
        if not {st.SETUP, st.HOLD, st.SLEW} & set(topics):
            return found
        sdc = st.constraints(self.resolved, self.target.repo_root,
                             "PNR" if self.aborted else "SIGNOFF")
        return [c for c in found if st.reaches_timing(c.key, sdc)]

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
    ignored = _die_area_ignored(ctx)
    if ignored:
        out.insert(0, ignored)
    if any(f.questions_setting for f in out):
        # The value may be deliberate, and then again it may be the whole problem. Either
        # way it is the author's turn, not the loop's.
        for f in out:
            f.auto = False
    seen: set[str] = set()
    uniq = []
    for f in out:
        key = f.name + repr(sorted(f.changes.items(), key=lambda kv: kv[0]))
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq


# --- the author's own settings ----------------------------------------------

def _question(ctx: Context, c: st.Changed, why: str = "") -> Fix:
    """Put one setting in doubt. It is a CONFIG fix where there is a usual value to go
    back to, and otherwise something to look at."""
    tried = c.setting.tried and str(ctx.cfg("PDK", "")).startswith("sky130")
    where = "Your config" if ctx.target.config_path() else "This run"
    common = dict(evidence=MEASURED if tried else INFERRED,
                  validated_pdks=("sky130",) if tried else (),
                  caution="If you chose this value on purpose, the design has to change instead.")
    why = f"{where} sets it to {st.show(c.value)}. {c.setting.effect}" + (f" {why}" if why else "")
    if c.usual is None:
        return Fix(f"check_setting_{c.key.lower()}", f"Check {c.key}, or remove it.", why,
                   INSPECT, **common)
    return Fix(f"check_setting_{c.key.lower()}",
               f"Set {c.key} back to {st.show(c.usual)}.", why, CONFIG, {c.key: c.usual}, **common)


def _questions(ctx: Context, *topics: str, why: str = "") -> list[Fix]:
    return [_question(ctx, c, why) for c in ctx.changed(*topics)
            if c.setting.suspect][:MAX_QUESTIONS]


def _small_core(ctx: Context) -> tuple[Optional[st.CoreLoss], list[Fix]]:
    """The author's margins or CORE_AREA made the core much smaller than the die allows."""
    loss = st.usual_core(ctx.resolved, ctx.metrics, ctx.target)
    if loss is None:
        return None, []
    usual = {k: st.usual_value(st.BY_KEY[k], ctx.resolved, ctx.target)[1] for k in loss.keys}
    keys = ", ".join(loss.keys[:-1]) + " and " + loss.keys[-1] if loss.keys[1:] else loss.keys[0]
    by_area = loss.keys == ["CORE_AREA"]
    title = "Remove CORE_AREA, or make it match the die." if by_area else (
        f"Set {keys} back to {', '.join(st.show(v) for v in usual.values())}.")
    util = _util_in(ctx, loss.usual_um2)
    w, h = loss.now_size
    return loss, [Fix(
        "check_setting_core", title,
        f"{keys} leave{'s' if len(loss.keys) == 1 else ''} a core of {w:.0f} x {h:.0f} µm, "
        f"{100 * loss.now_um2 / loss.usual_um2:.0f} % of what this die has with the usual "
        "margins." + (f" With those the cells would fill {util:.0f} %." if util else "")
        + ("" if by_area else " Margins count cell rows and cell widths, not µm."),
        INSPECT if by_area else CONFIG, {} if by_area else usual, MEASURED,
        LL + "scripts/openroad/floorplan.tcl", validated_pdks=("sky130",))]


def _util_in(ctx: Context, core_um2: float) -> Optional[float]:
    """Utilization if the core had this size."""
    util, core, ev = ctx.util_pct, ctx.core_um2, ctx.evidence
    if not core and is_number(ctx.metrics.get("design__instance__area")):
        return 100 * ctx.metrics["design__instance__area"] / core_um2
    if not util or not core:
        return None
    if ev.placement_movable_um2 is None:
        return util * core / core_um2
    free = core_um2 - (ev.placement_fixed_um2 or 0)
    return 100 * ev.placement_movable_um2 / free if free > 0 else None


def _die_area_ignored(ctx: Context) -> Optional[Fix]:
    """DIE_AREA without FP_SIZING: absolute does nothing, and LibreLane does not say so."""
    named = st.config_keys(ctx.target.config_path())
    if ctx.target.fixed_die or not ctx.cfg("DIE_AREA") or not (named and "DIE_AREA" in named):
        return None
    if not ctx.aborted and not any(g.status in (FAIL, WAIVED) for g in ctx.gates):
        return None
    if ctx.step_id and ctx.step_id.startswith(("Verilator.", "Yosys.", "Checker.Lint",
                                               "Checker.Yosys", "Checker.Netlist")):
        return None  # stopped before there was a die
    size = _die_size(ctx)
    return Fix(
        "check_setting_fp_sizing", "Set FP_SIZING to \"absolute\", or remove DIE_AREA.",
        "The config sets DIE_AREA, but FP_SIZING is relative, so LibreLane ignored DIE_AREA "
        f"and sized the die from FP_CORE_UTIL ({ctx.num('FP_CORE_UTIL', 50):g} %)"
        + (f": it is {size[0]:.0f} x {size[1]:.0f} µm" if size else "") + ". This may not be "
        "what stopped the run, but the layout is not the one you asked for.",
        CONFIG, {"FP_SIZING": "absolute"}, MEASURED, LL + "scripts/openroad/floorplan.tcl",
        validated_pdks=("sky130",))


def _die_size(ctx: Context) -> Optional[tuple[float, float]]:
    try:
        x0, y0, x1, y1 = (float(v) for v in str(ctx.metrics["design__die__bbox"]).split())
    except (KeyError, ValueError):
        return None
    return x1 - x0, y1 - y0


# --- area: the design does not fit ------------------------------------------

def _core_scale(ctx: Context, goal_pct: float, util: Optional[float], core: Optional[float]
                ) -> Optional[float]:
    """How many times larger the core has to be for ``goal_pct`` utilization. Macros keep
    their size, so with them this is not simply the ratio of the two percentages."""
    ev = ctx.evidence
    if not util:
        return None
    if not core or ev.placement_movable_um2 is None:
        return util / goal_pct
    return (100 * ev.placement_movable_um2 / goal_pct + (ev.placement_fixed_um2 or 0)) / core


def _need_area_fixes(ctx: Context) -> list[Fix]:
    """More room, by whatever means this target allows."""
    util, core = ctx.util_pct, ctx.core_um2
    t = ctx.target
    margins = tg.core_margins(ctx.metrics)
    loss, out = _small_core(ctx)
    if loss:
        # What follows is about the core that the die has room for, not the one it got.
        util, core, margins = _util_in(ctx, loss.usual_um2), loss.usual_um2, loss.margins
        if util is None or util <= TARGET_UTIL_PCT:
            return out

    if t.key == tg.TINYTAPEOUT:
        advice = None
        if util and core and t.tile_table:
            movable = ctx.evidence.placement_movable_um2
            advice = tg.suggest_tiles(
                util / 100 * core if movable is None else movable, t.tile_table,
                margins, t.tiles,
                fixed_um2=0 if movable is None else ctx.evidence.placement_fixed_um2 or 0)
        if advice and advice.tiles:
            out.append(Fix(
                "tt_more_tiles", f"Use tiles: \"{advice.tiles}\" in info.yaml"
                + (f" (now {t.tiles})" if t.tiles else "") + ".",
                f"The cells need {util:.0f} % of {_free_space(ctx, 'the current tile')}"
                + (" even with the usual margins" if loss else "") + ". "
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
                k = max(1.05, _core_scale(ctx, tg.COMFORTABLE_UTIL_PCT, util, core) or 0)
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
            new = math.floor(cur / (_core_scale(ctx, TARGET_UTIL_PCT, util, core) or 1))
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
        out.insert(len(out) and out[0].questions_setting, synth) if enough else out.append(synth)
    return out


def _free_space(ctx: Context, whole: str) -> str:
    fixed, core = ctx.evidence.placement_fixed_um2, ctx.core_um2
    # Tap cells take a few percent. A keep-out region counts as fixed too, but is no macro.
    macros = bool(fixed and core and fixed > 0.15 * core and not ctx.cfg("FP_OBSTRUCTIONS"))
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
    area = _need_area_fixes(ctx)
    keep_out = [_question(ctx, c) for c in ctx.changed(st.PLACE) if c.key == "FP_OBSTRUCTIONS"]
    return keep_out + _questions(ctx, st.SPREAD) + area


def _repair_topics(step: str) -> tuple[str, ...]:
    """What asks for buffers in timing repair, as far as the flow has come."""
    after_routing = "ResizerTimingPostGRT" in step
    return ((st.REPAIR,) if "PostCTS" in step or "PostGRT" in step else ()) + (
        (st.ROUTED_REPAIR,) if after_routing else ()) + (
        (st.HOLD,) if "ResizerTiming" in step else ())


@for_code("DPL-0036")
def _detailed_placement(ctx: Context, err: ToolError) -> list[Fix]:
    step = ctx.step_id or ""
    # Timing repair adds buffers, so what asks for them counts too.
    out = _questions(ctx, st.PLACE, *_repair_topics(step),
                     *((st.DIODES,) if step == "Odb.HeuristicDiodeInsertion" else ()))
    util = ctx.util_pct
    if out and (util is None or util < tg.COMFORTABLE_UTIL_PCT):
        return out + _small_core(ctx)[1]
    if "PostGRT" not in step:
        out += _density_fix(ctx, "Cells inserted after placement found no legal spot.")
    return out + _need_area_fixes(ctx)


#: the routing layers of each PDK family, lowest to highest
_LAYERS = {"sky130": "met1 to met5", "gf180mcu": "Metal1 to Metal5",
           "ihp-sg13g2": "Metal1 to Metal5, TopMetal1 and TopMetal2",
           "ihp-sg13cmos5l": "Metal1 to Metal4 and TopMetal1"}


@for_code("GRT-0005")
def _no_such_layer(ctx: Context, err: ToolError) -> list[Fix]:
    m = re.match(r"Layer (\S+) not found", err.message)
    keys = [k for k, v in ctx.resolved.items() if m and v == m[1] and "LAYER" in k]
    if not keys:
        return []
    pdk = ctx.cfg("PDK", "this PDK")
    layers = _LAYERS.get(tg.tile_family(pdk) or "")
    return [Fix("layer_of_another_pdk", f"Set {' and '.join(keys[:3])} to a layer of {pdk}, or "
                f"remove {'them' if keys[1:] else 'it'}.",
                f"{pdk} has no layer {m[1]}." + (f" Its layers are {layers}." if layers else "")
                + " Without the setting, the PDK's own value is used.", INSPECT,
                evidence=MEASURED, validated_pdks=("ihp-sg13g2",))]


@for_code("GRT-0028")
def _pins_outside(ctx: Context, err: ToolError) -> list[Fix]:
    outside = ctx.evidence.pins_outside
    if not outside:
        return []
    inst = max(outside, key=lambda k: outside[k])
    macros = ctx.cfg("MACROS")
    at = next((i[inst].get("location") for m in (macros.values() if isinstance(macros, dict) else ())
               if isinstance(m, dict) and isinstance(i := m.get("instances"), dict)
               and isinstance(i.get(inst), dict)), None)
    die = ctx.cfg("DIE_AREA")
    return [Fix("macro_outside_die", f"Move {inst} so that all of it lies inside the die.",
                f"{outside[inst]} pin{'s' if outside[inst] > 1 else ''} of {inst} "
                f"{'lie' if outside[inst] > 1 else 'lies'} outside."
                + (f" Its location under MACROS is {st.show(at)}, which is the lower left corner of "
                   "the macro." if at else "")
                + (f" DIE_AREA is {st.show(die)}." if die else ""), INSPECT)]


@for_code("RSZ-0090")
def _slope_too_strict(ctx: Context, err: ToolError) -> list[Fix]:
    m = re.search(r"SDC is ([\d.]+) ?ns\. Best achievable transition time is ([\d.]+) ?ns", err.message)
    ours = ctx.num("MAX_TRANSITION_CONSTRAINT", 0)
    why = (f"Something asks for signals that rise or fall within {m[1]} ns, and the fastest buffer "
           f"needs {m[2]} ns. " if m else "")
    if m and 0 < ours <= 1.5 * float(m[1]):
        return [Fix("raise_max_transition", "Raise MAX_TRANSITION_CONSTRAINT, or remove it.", why.strip(),
                    INSPECT)]
    macros = ctx.cfg("MACROS")
    names = ", ".join(list(macros)[:3]) if isinstance(macros, dict) and macros else ""
    if not names:
        return [Fix("max_transition_source", "Look for set_max_transition in your SDC file.", why.strip(),
                    INSPECT)]
    return [Fix("macro_lib_max_transition", f"Look for max_transition in the lib file of {names}.",
                why + f"MAX_TRANSITION_CONSTRAINT is {ours:g} ns, so the limit is not from there. A copy "
                "of the lib file with a limit that a buffer can meet, named under MACROS, got our "
                "SRAM design past this step.", INSPECT, evidence=MEASURED, validated_pdks=("sky130",),
                caution="Take the new limit from the macro's data sheet. A number that only silences "
                "the error hides a slow signal.")]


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
    hint = next((x for x in ctx.evidence.tail if "GRT-0704" in x), "")
    m = re.search(r"layer adjustment from (\d+)% to (\d+)%", hint)
    ours = _small_core(ctx)[1] + _questions(
        ctx, st.ROUTE, st.GLOBAL_ROUTE,
        why=f"The router itself suggests lowering a layer's adjustment from {m.group(1)} % to "
        f"{m.group(2)} %." if m else "")
    util = ctx.util_pct
    if ours and (util is None or util < tg.COMFORTABLE_UTIL_PCT):
        return ours
    out = ours + _density_fix(ctx, "The global router ran out of tracks.")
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


def _power_settings(ctx: Context, *skip: str) -> list[Fix]:
    ours = [c for c in ctx.changed(st.POWER) if c.key not in skip]
    return _small_core(ctx)[1] + [_question(ctx, c) for c in ours][:MAX_QUESTIONS]


@for_code("PDN-0185")
def _pdn_no_room(ctx: Context, err: ToolError) -> list[Fix]:
    m = re.search(r"Insufficient width \(([\d.]+) um\).* on layer (\S+) in", err.message)
    n = re.search(r"total strap width ([\d.]+) um and offset ([\d.]+) um", err.message)
    flat = bool(m) and m.group(2) == ctx.cfg("PDN_HORIZONTAL_LAYER")
    var, side = ("PDN_HOFFSET", "high") if flat else ("PDN_VOFFSET", "wide")
    fits = float(m.group(1)) - float(n.group(1)) if m and n else 0.0
    why = (f"The core is only {float(m.group(1)):g} µm {side}. The first straps on {m.group(2)} "
           f"start at {float(n.group(2)):g} µm and are {float(n.group(1)):g} µm wide together, "
           "so they do not fit." if m and n else "The core is too small for the power straps.")
    ours = _power_settings(ctx, "PDN_MULTILAYER")  # without it there are fewer straps, not more
    if any(f.name == "check_setting_core" for f in ours):
        return ours  # the straps would fit, and then the cells would not
    return ours + [Fix(
        "core_too_small_for_straps", "Make the core larger"
        + (f", or lower {var} to less than {fits:.1f}." if fits > 0.1 else "."), why, INSPECT,
        source=LL + "scripts/openroad/pdn.tcl")]


@for_code("PDN-0233")
def _pdn_not_connected(ctx: Context, err: ToolError) -> list[Fix]:
    missed = st.missed_macro(ctx.resolved, ctx.metrics, ctx.target.repo_root)
    if missed and ctx.cfg("PDN_MULTILAYER", True):
        at = ", ".join(f"{y:.0f}" for y in missed.straps[:6])
        return _power_settings(ctx) + [Fix(
            "straps_miss_macro", "Lower PDN_HPITCH and PDN_HOFFSET so that a pair of "
            f"horizontal straps crosses {missed.instance}.",
            f"{missed.instance} lies between y = {missed.bottom:.0f} and {missed.top:.0f} µm. "
            f"With PDN_HPITCH {ctx.num('PDN_HPITCH', 0):g} and PDN_HOFFSET "
            f"{ctx.num('PDN_HOFFSET', 0):g} the straps on {ctx.cfg('PDN_HORIZONTAL_LAYER')} lie "
            f"at y = {at} µm, so no pair of power and ground crosses it.", INSPECT,
            evidence=MEASURED, source=LL + "scripts/openroad/common/pdn_cfg.tcl",
            validated_pdks=("sky130",),
            caution=f"A pitch below {(missed.top - missed.bottom) / 2:.0f} always gives a pair.")]
    return _power_settings(ctx) + [Fix(
        "macro_pins_meet_no_strap", "Give the macro's power pins a strap they can connect to.",
        "The power grid generator found nothing to join to the macro's supply. Compare the "
        "layer of the power pins in its LEF with PDN_VERTICAL_LAYER and "
        "PDN_HORIZONTAL_LAYER: straps on the pins' own layer cannot be joined with vias. A "
        "PDN_CFG script can add what is missing.", INSPECT)]


@for_code("PDN-0179")
def _pdn_channel(ctx: Context, err: ToolError) -> list[Fix]:
    return _power_settings(ctx) + [Fix(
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

def _period_needed(period: float, slack: float, gain: float = 1.0) -> Optional[float]:
    """The period that would do. ``gain`` is what the slack gains per ns of it."""
    if period <= 0 or gain < MIN_CLOCK_GAIN:
        return None
    need = (period - slack / gain) * 1.05
    if not need < 1e9:  # damaged input
        return None
    return math.ceil(round(need * 10, 6)) / 10


def _clock_gain(ctx: Context, sdc: Optional[st.Constraints], period: float) -> float:
    """How much slack the worst path gains per ns of clock period. The input and output
    delays are a share of the period, so a path from or to a pin gains less than 1, and
    with IO_DELAY_CONSTRAINT above 50 a path from pin to pin *loses*."""
    path = ctx.evidence.setup_path
    if path is None or period <= 0 or sdc is None or not sdc.delays_follow:
        return 1.0
    return 1.0 - path.external_ns / period


def _ns_lost(ctx: Context, c: st.Changed, kind: str) -> Optional[float]:
    """How much slack a changed timing setting costs the worst path. None: can't tell."""
    if not is_number(c.value) or not is_number(c.usual):
        return None
    more, period = c.value - c.usual, ctx.num("CLOCK_PERIOD", 0)
    path = ctx.evidence.setup_path
    if c.key == "CLOCK_UNCERTAINTY_CONSTRAINT":
        return more
    if kind != st.SETUP or path is None:
        return None  # the delays of a hold path have nothing to do with the period
    if c.key == "IO_DELAY_CONSTRAINT":
        return period * more / 100 * (path.from_input + path.to_output)
    if c.key == "TIME_DERATING_CONSTRAINT":  # a failing path fills what the chip has
        return max(0.0, period - path.external_ns) * more / 100
    return None


def _timing_settings(ctx: Context, kind: str, slack: float) -> list[Fix]:
    """Settings and SDC files that explain at least half of the miss."""
    out: list[Fix] = []
    miss = max(-slack, 0.001)
    path = ctx.evidence.setup_path
    gap = st.stricter_signoff(ctx.resolved, ctx.target.repo_root, kind,
                              path.clock if path and kind == st.SETUP else None)
    if gap and gap.ns >= miss / 2:
        out.append(Fix(
            "check_setting_sdc", f"Make {gap.file} ask for the same timing in place and route "
            "and at signoff.",
            "; ".join(gap.what) + f". That costs {gap.ns:.2f} ns of slack that no step tried to "
            f"win back, and {kind} misses by {-slack:.2f} ns.", INSPECT, evidence=MEASURED,
            source=LL + "steps/openroad.py", validated_pdks=("sky130",),
            caution="If the numbers in the file are the right ones, set PNR_SDC_FILE to it as "
            "well, so that place and route works towards them."))
    for c in ctx.changed(kind):
        if c.setting.worse == st.OFF:
            out.append(_question(ctx, c))
            continue
        lost = _ns_lost(ctx, c, kind)
        if lost is None and c.key == "TIME_DERATING_CONSTRAINT" and c.value >= 25:
            out.append(_question(ctx, c))  # not a margin any more, whatever it costs here
            continue
        if lost is not None and lost >= miss / 2:
            out.append(_question(ctx, c, f"That costs the worst path {lost:.2f} ns, and {kind} "
                                 f"misses by {-slack:.2f} ns."))
    return out


@for_code("RSZ-0060")
def _too_many_buffers(ctx: Context, err: ToolError) -> list[Fix]:
    """Timing repair gave up. Its last table shows for which kind of check."""
    tail = "\n".join(ctx.evidence.tail)
    hold = tail.rfind("RSZ-0046") > tail.rfind("RSZ-0094") or "hold buffers" in tail
    kind = st.HOLD if hold else st.SETUP
    routed = "PostGRT" in (ctx.step_id or "")
    var = f"{'GRT' if routed else 'PL'}_RESIZER_{kind.upper()}_MAX_BUFFER_PCT"
    out = _questions(ctx, kind, *((st.ROUTED_REPAIR,) if routed else ()))
    sdc = st.constraints(ctx.resolved, ctx.target.repo_root, "PNR")
    if hold and sdc is not None and sdc.setup_multicycle:
        out.insert(0, Fix(
            "multicycle_without_hold", f"Add the matching -hold line in {sdc.name}.",
            f"\"{sdc.setup_multicycle}\" moves the hold check by whole clock periods too, unless "
            "a second set_multicycle_path with -hold, one less than the setup number, moves it "
            "back.", INSPECT, evidence=MEASURED, validated_pdks=("sky130",)))
    m = re.search(r"Found (\d+) endpoints with hold violations", tail)
    wns = [float(x) for x in re.findall(r"\|\s+(-\d+\.\d+) \|\s+-?\d+\.\d+ \|", tail)]
    count = f"{m.group(1)} registers" if m and hold else "The design"
    by = f" It was {-wns[0]:.2f} ns short at first and {-wns[-1]:.2f} ns at the end." if wns else ""
    out.append(Fix(
        "repair_ran_out_of_buffers", f"Find out why so many {kind} buffers are needed.",
        f"{count} missed {kind} after {'global routing' if routed else 'clock tree synthesis'}, "
        f"and repair stopped at its limit ({var}).{by} "
        + ("A miss that large does not come from short wires. Look for a multicycle path "
           "without its -hold line, a large clock uncertainty, a second clock, or logic in the "
           "clock path." if hold else
           "Buffers cannot shorten a path that is simply too long for the clock."),
        INSPECT))
    return out


@for_check("Checker.SetupViolations")
def _setup(ctx: Context, gate: GateResult) -> list[Fix]:
    if not gate.corners and gate.note:
        return []  # a wildcard problem, not a timing one
    slack = gate.worst_slack_ns
    if slack is None or slack >= 0:
        return []
    period = ctx.num("CLOCK_PERIOD", 0)
    sdc = st.constraints(ctx.resolved, ctx.target.repo_root, "SIGNOFF")
    path = ctx.evidence.setup_path
    fixed = sdc is not None and sdc.custom and not sdc.follows_config and bool(sdc.clocks)
    if sdc and sdc.custom and sdc.clocks > 1:
        # Which clock fails decides which number to change.
        own = sdc.periods.get(path.clock) if path else None
        fixed = fixed or own is not None
        period = own or 0.0
    elif fixed and sdc:
        period = sdc.period or 0.0
    gain = _clock_gain(ctx, sdc, period)
    out = _timing_settings(ctx, st.SETUP, slack)
    need = _period_needed(period, slack, gain)
    declared = 1e9 / ctx.clock_hz if ctx.clock_hz else None
    if declared and period and declared > period * 1.01 and need and declared >= need \
            and not fixed:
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
    where = sdc.name if sdc and sdc.custom else "the timing constraints"
    if path and path.clock and path.from_clock and path.clock != path.from_clock:
        out.append(Fix(
            "path_between_clocks", f"Check the path from {path.from_clock} to {path.clock} in the "
            "RTL first.",
            f"It starts at {path.start} and ends at {path.end}. If the two clocks are unrelated, no "
            "period makes it safe: it needs a synchronizer in the RTL, and after that "
            f"set_clock_groups -asynchronous in {where}. If they are related, it misses by "
            f"{-slack:.2f} ns.", INSPECT))
    elif path and sdc and sdc.custom and 0 < 2 * period < path.external_ns \
            and not any(f.questions_setting for f in out):
        out.append(Fix(
            "io_delays_exceed_period", f"Correct the input and output delays in {sdc.name}.",
            f"They take {path.external_ns:g} ns of a {period:g} ns period on the path from "
            f"{path.start} to {path.end}, so no logic can meet it. SDC files for these PDKs count in "
            "ns, not ps.", INSPECT))
    elif sdc and (fixed or not period and sdc.clocks > 1):
        now = f" from {period:g}" if period else ""
        which = "the clock period" if sdc.clocks < 2 else (
            f"the period of {path.clock}" if period and path else
            "the period of the failing path's clock")
        out.append(Fix(
            "relax_sdc_clock", f"Raise {which} in {sdc.name}{now}"
            + (f" to about {need:g}" if need else "") + ", or shorten the failing path.",
            f"The slowest path misses by {-slack:.2f} ns. {sdc.name} sets the clock period "
            "itself, so changing CLOCK_PERIOD would not help.", INSPECT, evidence=DOCUMENTED,
            source=LL + "scripts/base.sdc",
            caution="This changes what the chip does, so it is your decision."))
    elif not need and gain < MIN_CLOCK_GAIN and path:
        if not any(f.questions_setting for f in out):
            acts = st.reaches_timing("IO_DELAY_CONSTRAINT", sdc)
            what = "IO_DELAY_CONSTRAINT" if acts or sdc is None else (
                f"the input and output delays in {sdc.name}")
            out.append(Fix(
                "io_delays_fill_period", f"Lower {what}, or put a register in the path.",
                f"The path from {path.start} to {path.end} loses {path.external_ns:g} ns of the "
                f"{period:g} ns period to delays outside the chip. They grow with the period, so "
                "a slower clock does not help.", INSPECT, evidence=DOCUMENTED,
                source=LL + "scripts/base.sdc"))
    elif need:
        also = " Change clock_hz in info.yaml to match." \
            if ctx.target.key == tg.TINYTAPEOUT else ""
        out.append(Fix(
            "relax_clock", f"Raise CLOCK_PERIOD from {period:g} to about {need:g}, "
            "or shorten the failing path.",
            f"The slowest path misses by {-slack:.2f} ns. The new value is an estimate "
            f"with 5 % to spare ({1000 / need:.1f} MHz)."
            + (f" The path uses a pin, and the delay reserved outside the chip grows with the "
               f"period, so each ns gains only {gain:.1f} ns." if gain < 1 else "") + also,
            CONFIG, {"CLOCK_PERIOD": need}, OBSERVED,
            caution="This changes what the chip does, so it is your decision."
            + (" It only works if a custom SDC file reads CLOCK_PERIOD."
               if sdc is None else "")))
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
    ours = _timing_settings(ctx, st.HOLD, slack)
    out: list[Fix] = []
    if ctx.evidence.clock_gate:
        gate_cell, start = ctx.evidence.clock_gate
        return ours + [Fix(
            "clock_gate_in_logic", f"Look at what gates the clock at {gate_cell}.",
            f"The worst hold path goes from {start} to a clock gate made of ordinary logic, and the "
            f"enable can change while the clock is high ({-slack:.2f} ns too early). That cuts the "
            "clock short. Use the data enable of the registers instead, or a clock gating cell of "
            "the library. More hold buffers do not help.", RTL)]
    if -slack > 1 and not ours:
        return [Fix("hold_miss_from_clock", "Look at the clocks of the worst hold path in min.rpt of "
                    "the signoff timing step.",
                    f"Hold misses by {-slack:.2f} ns, and short wires do not cost that much. Look for a "
                    "multicycle path without its -hold line, a large clock uncertainty, a second "
                    "clock, or logic in the clock path.", INSPECT)]
    if new <= 1.0 and ctx.cfg("RUN_POST_CTS_RESIZER_TIMING", True):
        out.append(Fix(
            "raise_hold_margin",
            f"Raise PL_RESIZER_HOLD_SLACK_MARGIN from {margin:g} to {new:g}.",
            f"Hold misses by {-slack:.3f} ns. A larger margin asks the resizer for more delay "
            "after clock tree synthesis.",
            CONFIG, {"PL_RESIZER_HOLD_SLACK_MARGIN": new}, DOCUMENTED,
            LL + "steps/openroad.py", auto=not lowered,
            caution="Each hold buffer takes area; a nearly full design may stop fitting."))
    # It works towards the same constraints, so it cannot make up for one that is in doubt.
    if not ctx.cfg("RUN_POST_GRT_RESIZER_TIMING") and not ours:
        out.insert(0 if lowered else len(out), Fix(
            "hold_repair_after_routing", "Set RUN_POST_GRT_RESIZER_TIMING to true.",
            f"Hold misses by {-slack:.3f} ns. This repairs hold again with routing-aware "
            "delays.",
            CONFIG, {"RUN_POST_GRT_RESIZER_TIMING": True}, OBSERVED,
            LL + "flows/classic.py",
            caution="LibreLane marks this step experimental: it can run long or crash."))
    return ours + out


@for_check("Checker.SetupViolations", "Checker.HoldViolations",
           "Checker.MaxSlewViolations", "Checker.MaxCapViolations")
def _bad_wildcard(ctx: Context, gate: GateResult) -> list[Fix]:
    if gate.corners or "matches no corner" not in gate.note:
        return []
    return [Fix("fix_corner_wildcard", f"Correct {gate.note.split()[0]} so it names a real "
                "corner.", "LibreLane stops when a corner pattern matches nothing, "
                "because the check would cover nothing. Corners in this run: "
                + (", ".join(sorted(by_corner(ctx.metrics, gate.metric))) or "none") + ".",
                INSPECT, evidence=DOCUMENTED, source=LL + "steps/checker.py")]


# --- signoff checks ---------------------------------------------------------

@for_check("Checker.TrDRC")
def _routing_drc(ctx: Context, gate: GateResult) -> list[Fix]:
    ours = _small_core(ctx)[1] + _questions(ctx, st.ROUTE, st.DETAILED_ROUTE)
    left, util = ctx.evidence.route, ctx.evidence.placement_util_pct
    if left and left.on_obstruction * 2 >= left.total:
        blocked = [f for f in ours if f.name in (
            "check_setting_routing_obstructions", "check_setting_grt_macro_extension",
            "check_setting_drt_opt_iters")]
        return blocked + [Fix(
            "wires_hit_obstruction", "Look at what blocks the wires at "
            f"{left.example or 'the first error'}.",
            f"{left.on_obstruction} of the {left.total} routing errors are wires that touch an "
            f"obstruction on {', '.join(k for k, _ in left.layers.most_common(2))}. That is a "
            "blocked area from a macro's LEF or from the config, not crowding.", INSPECT)]
    if ours and (util is None or util < tg.COMFORTABLE_UTIL_PCT):
        return ours
    if left and util is not None and util < SPARSE_UTIL_PCT:
        return [Fix(
            "routing_errors_in_place", f"Look at the layout at {left.example or 'the errors'}.",
            f"The cells fill only {util:.0f} % of the core, so this is not crowding. The router "
            f"left {left.text}. Errors in one spot usually mean a pin it cannot reach.",
            INSPECT)]
    # At the end of a run "utilization" counts fill cells, so only the placer's own
    # number says whether spreading can help.
    if ctx.evidence.placement_util_pct is None:
        if ctx.target.fixed_die:
            return [Fix("routing_room", "Give the router more room.",
                        "The detailed router left errors, which usually means the area "
                        "is too crowded.", INSPECT)]
        return _lower_util_step(ctx)
    return ours + (_density_fix(ctx, "The detailed router left errors, which usually means "
                                "crowding.") or _need_area_fixes(ctx))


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
    out: list[Fix] = []
    macros = ctx.cfg("MACROS")
    placed = {str(i): str(name) for name, m in macros.items() if isinstance(m, dict)
              for i in (m.get("instances") or {})} if isinstance(macros, dict) else {}
    design = str(ctx.cfg("DESIGN_NAME", ""))
    own = [p for p in ctx.evidence.open_pins if p.instance in ("", design)]
    for p in ctx.evidence.open_pins:
        if p in own:
            continue
        what = f"the macro {placed[p.instance]}" if p.instance in placed else "an instance"
        if p.power:
            out.append(Fix(
                "connect_macro_power", f"Connect the power pins of {p.instance}: "
                f"{', '.join(p.power[:4])}.",
                f"No supply net reaches them. {p.instance} is {what}. A power pin is connected by "
                f"name to {ctx.cfg('VDD_PIN', 'the power pin')} and "
                f"{ctx.cfg('GND_PIN', 'the ground pin')} of the cells, so a macro whose pins have "
                "other names needs an entry in PDN_MACRO_CONNECTIONS. If the names should be "
                "the same, compare its LEF with its netlist.", INSPECT,
                evidence=DOCUMENTED, source=LL + "config/flow.py"))
        if p.signal:
            out.append(Fix(
                "connect_macro_pins", f"Connect {', '.join(p.signal[:4])}"
                + (" and the others" if len(p.signal) > 4 else "") + f" of {p.instance} in the RTL.",
                f"{p.instance} is {what}, and nothing drives these pins. Look at the place where "
                "the RTL instantiates it.", RTL))
    if out and not own:
        return out
    named = ", ".join(x for p in own for x in p.signal[:6])
    return out + [Fix(
        "unused_inputs", "Check that the logic behind these pins survived synthesis.",
        (f"Unconnected: {named}. " if named else "")
        + "Inputs end up unconnected when nothing uses them. If nearly every input is "
        "listed, the whole design was optimised away, often because an output is "
        "constant or a clock or reset is not wired.", RTL, evidence=OBSERVED)]


@for_check("Checker.LVS", "Checker.MagicDRC", "Checker.KLayoutDRC",
           "Checker.PowerGridViolations", "Checker.KLayoutDensity")
def _step_turned_off(ctx: Context, gate: GateResult) -> list[Fix]:
    """A layout check that fails because the config left a step out."""
    return [_question(ctx, c) for c in ctx.changed(st.LAYOUT) if c.setting.worse == st.OFF]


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
            + ("something is not connected." if extra > 0 else "it is joined to another net."),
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
    ours = _questions(ctx, st.SLEW)
    if cur >= 50:
        return ours
    return ours + [Fix("raise_repair_margin", f"Raise {var} from {cur:g} to {cur + 10:g}.",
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
    found = ctx.evidence.findings.get(gate.check, [])
    if not found:
        return [Fix(what[0], what[1], what[2], RTL, evidence=OBSERVED)]
    name, title, why = what
    first = found[0]
    at = f" at {first.where}" if first.where else ""
    more = f" (and {len(found) - 1} more)" if len(found) > 1 else ""
    if gate.check == "Checker.LintErrors":
        special = _missing_module(first) or _hidden_define(ctx, found) or _missing_top(ctx, first)
        if special:
            return [special]
        title = f"Fix the RTL error{at}{more}."
        why = f"Verilator says: {first.message}"
    elif gate.check == "Checker.LintTimingConstructs":
        title = f"Remove the delay or event wait{at}{more}, or put it inside an `ifdef."
    elif gate.check == "Checker.YosysUnmappedCells":
        title = f"Remove the {first.message}{at}{more}."
        why = ("A signal that keeps its value in some branch of a combinational block needs a "
               "latch, and the standard-cell library has none to map it to. Assign it in every "
               "branch.")
    elif "loop" in first.message:
        title = f"Break the combinational loop{at}{more}."
        why = f"Yosys found a {first.message} A signal depends on itself without a register."
    elif "more than one driver" in first.message:
        title = f"Drive {first.message.split(' has more')[0]} from one place only{more}."
        why = ("Two always blocks, assignments or module outputs drive it, so they fight in "
               "hardware.")
    elif "nothing drives" in first.message:
        title = f"Drive {first.message.split(' is used')[0]}{more}."
        why = "It is used, but no assignment or output sets it, so its value is undefined."
    else:
        why = f"Yosys says: {first.message}"
    return [Fix(name, title, why, RTL, evidence=OBSERVED)]


def _missing_top(ctx: Context, e: ToolError) -> Optional[Fix]:
    m = re.search(r"Specified --top-module '([^']+)' was not found", e.message)
    if not m:
        return None
    files = ctx.cfg("VERILOG_FILES")
    names = [str(f).rsplit("/", 1)[-1] for f in files] if isinstance(files, list) else []
    twice = st.set_twice(ctx.target.config_path())
    return Fix(
        "top_not_found", f"Add the file that defines {m.group(1)} to VERILOG_FILES, or correct "
        "DESIGN_NAME.",
        f"No file that this run read defines the module {m.group(1)}."
        + (f" It read {', '.join(names[:5])}{' and more' if names[5:] else ''}." if names else "")
        + (" The config sets VERILOG_FILES twice, and only the last one counts."
           if "VERILOG_FILES" in twice else ""), CONFIG, evidence=DOCUMENTED,
        source=LL + "steps/verilator.py")


def _missing_module(e: ToolError) -> Optional[Fix]:
    m = re.match(r"MODMISSING: .*module: '([^']+)'", e.message)
    if not m:
        return None
    return Fix(
        "add_missing_source", f"Add the file that defines {m.group(1)} to the source list.",
        f"{e.where or 'The RTL'} uses the module {m.group(1)}, and no source file of this run "
        "defines it. Either its file is missing from the list, or the module has another name "
        "there.", RTL, evidence=OBSERVED)


def _defines(v: Any) -> set[str]:
    return {str(x).split("=", 1)[0].strip() for x in v} if isinstance(v, (list, tuple)) else set()


def _hidden_define(ctx: Context, found: list[ToolError]) -> Optional[Fix]:
    """LINTER_DEFINES replaces VERILOG_DEFINES for the linter; it does not add to it."""
    lint, synth = ctx.cfg("LINTER_DEFINES"), ctx.cfg("VERILOG_DEFINES")
    if not lint or not synth:
        return None
    missing = [m.group(1) for e in found
               for m in [re.search(r"directive not defined: '`(\w+)'", e.message)] if m]
    hidden = [x for x in dict.fromkeys(missing) if x in _defines(synth) - _defines(lint)]
    if not hidden:
        return None
    return Fix(
        "check_setting_linter_defines", f"Add {', '.join(hidden)} to LINTER_DEFINES, or remove "
        "LINTER_DEFINES.",
        f"VERILOG_DEFINES sets {', '.join(hidden)}, but the linter does not see it: when "
        "LINTER_DEFINES is set, the linter uses that instead of VERILOG_DEFINES.", CONFIG,
        {"LINTER_DEFINES": [*synth, *(x for x in lint if x not in synth)]}, DOCUMENTED,
        LL + "steps/verilator.py")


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
def _missing_view(ctx: Context) -> list[Fix]:
    """The step stopped before its tool ran. LibreLane does that when an input is missing,
    and the usual reason is that the step which makes it was turned off."""
    if ctx.evidence.log_path or ctx.evidence.errors or "Checker" in (ctx.step_id or "Checker"):
        return []
    return [_question(ctx, c, f"{ctx.step_id} stopped before its tool ran, which happens when "
                      "something it reads was never made.")
            for c in ctx.changed(st.VIEWS) if c.setting.worse == st.OFF]


@for_step
def _elaboration(ctx: Context) -> list[Fix]:
    if ctx.step_id not in ("Yosys.JsonHeader", "Yosys.Synthesis", "Verilator.Lint",
                           "Yosys.VHDLSynthesis"):
        return []
    if not ctx.evidence.errors:
        return []
    said = " ".join(e.message for e in ctx.evidence.errors)
    if "cannot be legalized" in said:
        if "async set and reset" in said:
            return [Fix("flip_flop_with_set_and_reset", "Give each register one asynchronous "
                        "control, a set or a reset, but not both.",
                        "Yosys found no flip-flop with both in the cell library. Loading a signal under an "
                        "asynchronous reset needs both too.", RTL)]
        return [Fix("no_cell_for_register", "Find out why the library has no flip-flop for this "
                    "register.",
                    "Yosys read the design, but found no cell for one kind of register. Either the "
                    "config excludes the cells (EXTRA_EXCLUDED_CELLS), or the library does not have "
                    "that kind.", INSPECT)]
    return [Fix("fix_rtl_error", "Fix the RTL error shown above.",
                "The tool could not read the design. Layout never started, so no config "
                "change will help.", RTL, evidence=OBSERVED)]


@for_step
def _constraints_file(ctx: Context) -> list[Fix]:
    e = next((e for e in ctx.evidence.errors if e.where and ".sdc:" in e.where), None)
    if e is None or not (ctx.step_id or "").startswith("OpenROAD."):
        return []
    file, _, line = e.where.rpartition(":")
    empty = "empty ports/pins/nets" in e.message
    return [Fix("fix_sdc_line", f"Correct line {line} of {file}.", f"The timing tool says: {e.message}."
                + (" Synthesis renames registers and most nets, so the name in the RTL is not in the "
                   "netlist. Ports keep their names." if empty else ""), INSPECT)]


@for_step
def _no_threads(ctx: Context) -> list[Fix]:
    if not any("unable to allocate necessary resources for OMP" in e.message
               for e in ctx.evidence.errors):
        return []
    key = "OPENROAD_THREADS" if "OPENROAD_THREADS" in ctx.resolved else "DRT_THREADS"  # since 3.1
    return [Fix("machine_limit", f"Give the job more memory or threads, or lower {key}.",
                "The tool could not start its threads. That is a limit of the machine, the container "
                "or the shell (ulimit), and not of the design.", INSPECT)]


@for_step
def _no_macro_instance(ctx: Context) -> list[Fix]:
    name = next((m[1] for e in ctx.evidence.errors
                 if (m := re.match(r"No macro instance (\S+) found", e.message))), None)
    if name is None:
        return []
    macros = ctx.cfg("MACROS")
    macro = next((k for k, m in macros.items() if isinstance(m, dict)
                  and isinstance(m.get("instances"), dict) and name in m["instances"]), None) \
        if isinstance(macros, dict) else None
    real = [x for x in ctx.evidence.macro_instances.get(str(macro), []) if x != name]
    if real:
        return [Fix("macro_instance_name", f"Write {real[0]} instead of {name} under MACROS.",
                    f"The netlist has no instance {name}. Its instances of {macro} are called "
                    f"{', '.join(real)}.", INSPECT)]
    return [Fix("macro_instance_missing", f"Check the instance name {name} under MACROS.",
                "The netlist has no instance of that name. It has to be the full name in the RTL, with "
                "the instances around it, and synthesis must not have removed it.", INSPECT)]


def _lines(path: Optional[Path]) -> list[str]:
    try:
        return [x.strip() for x in read_source(path).splitlines()] if path else []
    except (OSError, UnicodeDecodeError):
        return []


@for_step
def _too_many_pins(ctx: Context) -> list[Fix]:
    m = next((m for e in ctx.evidence.errors if (m := re.match(
        r"The (\S+) side of the floorplan doesn't have enough slots.*?(\d+) pins/(\d+) slots",
        e.message))), None)
    if m is None:
        return []
    path = st.find_file(ctx.cfg("IO_PIN_ORDER_CFG"), ctx.target.repo_root)
    apart = next((x for x in _lines(path) if re.match(r"@\s*min_distance\s*=", x)), None)
    if apart:
        return [Fix("pin_distance", f"Remove {apart} from {path.name}, or make it smaller.",
                    f"It sets how far apart the pins are at least, in µm. That leaves side {m[1]} room for "
                    f"{m[3]} pins, and the file puts {m[2]} there.", INSPECT, evidence=DOCUMENTED,
                    source=LL + "scripts/odbpy/io_place.py")]
    return [Fix("move_pins", f"Move at least {int(m[2]) - int(m[3])} pins from side {m[1]} to another "
                f"side in {path.name if path else 'the pin order file'}, or make that side longer.",
                f"Side {m[1]} has room for {m[3]} pins and the file puts {m[2]} there.", INSPECT)]


@for_step
def _pin_order(ctx: Context) -> list[Fix]:
    missing = [m[1] for e in ctx.evidence.errors
               if (m := re.match(r"(\S+) not found in config but found in design", e.message))]
    if not missing:
        return []
    path = st.find_file(ctx.cfg("IO_PIN_ORDER_CFG"), ctx.target.repo_root)
    name = path.name if path else "the pin order file"
    lines = set(_lines(path))
    pin = next((p for p in missing if "[" in p and p in lines), None)
    if pin:
        right = pin.replace("[", "\\[").replace("]", "\\]")
        return [Fix("escape_pin_brackets", f"Write {right} instead of {pin} in {name}, and so on for "
                    "every bus.", "Each line is a regular expression. There [0] stands for the character "
                    f"0, so {pin} does not match the pin of that name.", INSPECT, evidence=DOCUMENTED,
                    source=LL + "scripts/odbpy/io_place.py")]
    return [Fix("add_missing_pins", f"Add {missing[0]}"
                + (f" and {ctx.evidence.error_count - 1} more pins" if missing[1:] else "")
                + f" to {name}.", "Every pin of the design has to match a line of this file.", INSPECT,
                evidence=DOCUMENTED, source=LL + "scripts/odbpy/io_place.py")]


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

def _untimed(ctx: Context) -> list[Fix]:
    """Say why signoff timing looked at nothing, where the files show it."""
    ev, root = ctx.evidence, ctx.target.repo_root
    gate = next((g for g in ctx.gates if g.check in (SETUP_CHECK, HOLD_CHECK)
                 and g.status == NOT_REPORTED and g.note), None)
    if gate is None or ctx.cfg("RUN_MCSTA", True) is False:
        return []
    sdc = st.constraints(ctx.resolved, root, "SIGNOFF")
    port = ctx.cfg("CLOCK_PORT")
    port = port[0] if isinstance(port, list) and port else port
    if ev.coverage.unclocked:
        if ev.latches and ev.coverage.unclocked <= 4 * len(ev.latches) and not ev.clock_nets:
            first = ev.latches[0]
            return [Fix("latch_not_timed", f"Remove the {first.message}"
                        + (f" at {first.where}" if first.where else "")
                        + (f" (and {len(ev.latches) - 1} more)" if ev.latches[1:] else "") + ".",
                        "Synthesis made a latch, because a signal keeps its value in some branch "
                        "of a combinational block. No clock drives it, so its timing is not "
                        "checked. Assign the signal in every branch.", RTL)]
        regs = ctx.metrics.get("design__instance__count__class:sequential_cell")
        every = is_number(regs) and ev.coverage.unclocked >= 0.9 * regs
        nets = f"The registers are clocked by {', '.join(ev.clock_nets)}. " if ev.clock_nets else ""
        if sdc is not None and sdc.custom:
            title = f"Define the missing clock in {sdc.name}."
        elif not port:
            title = "Set CLOCK_PORT to the clock input of the design."
        elif every:
            title = "Set CLOCK_PORT to the port that clocks the registers."
        else:
            title = "Clock these registers with the main clock, or define their clock in an SDC file."
        defined = "" if (sdc is not None and sdc.custom) else (
            f"The constraints define a clock on {port!r} only. " if port else
            "CLOCK_PORT is not set, so the constraints define no clock in the design. ")
        return [Fix("clock_the_registers", title,
                    f"{nets}{defined}\"0 violations\" says nothing about them.", CONFIG if not port else INSPECT, evidence=MEASURED,
                    source=LL + "scripts/base.sdc", validated_pdks=("sky130",))]
    if ev.untimed_macros:
        name = next(iter(ev.untimed_macros.values()))
        return [Fix("macro_without_timing", f"Give {name} a lib file for every corner under MACROS.",
                    "Without one the timing tool treats the macro as an empty box. A netlist (nl) "
                    "together with parasitics (spef) for every corner also works.", INSPECT, evidence=MEASURED,
                    source=LL + "common/toolbox.py", validated_pdks=("sky130",))]
    if ctx.resolved.get("STA_CORNERS") and "analysed" in gate.note:
        return [Fix("check_setting_sta_corners", "Remove STA_CORNERS from the config, or add the "
                    "fast and slow corners.",
                    "Timing repair uses the same corners as the check, so it did not look at the "
                    "others either.", INSPECT, evidence=DOCUMENTED,
                    source=LL + "config/flow.py")]
    if ev.ideal_clocks and "ideal clock" in gate.note:
        where = sdc.name if sdc is not None and sdc.custom else "the signoff SDC file"
        return [Fix("propagate_clocks", f"Add \"set_propagated_clock [all_clocks]\" to {where}.",
                    "LibreLane adds this line itself, but not if the file has the word "
                    "set_propagated_clock anywhere, even in a comment.", INSPECT,
                    evidence=MEASURED, source=LL + "scripts/openroad/common/io.tcl",
                    validated_pdks=("sky130",))]
    if ev.no_register_ends and sdc is not None and sdc.case_analysis:
        return [Fix("case_analysis_blocks_paths", f"Check \"{sdc.case_analysis}\" in {sdc.name}.",
                    "It fixes a signal at one value, and the timing tool then drops every path "
                    "that this value blocks. A reset has to be fixed at its inactive level.",
                    INSPECT, evidence=MEASURED, validated_pdks=("sky130",))]
    why = f"This run left out what matters most: {gate.note}." if ev.no_register_ends else (
        f"This run timed nothing: {gate.note}.")
    if sdc is not None and sdc.false_from_clock:
        return [Fix("false_path_too_wide", f"Narrow the false path in {sdc.name}.",
                    f"{why} \"{sdc.false_from_clock}\" excludes every path that starts at a "
                    "register.", INSPECT, evidence=MEASURED, validated_pdks=("sky130",))]
    return [Fix("no_timed_paths", "Check the clock and the exceptions in "
                + (sdc.name if sdc is not None and sdc.custom else "the timing constraints") + ".",
                why, INSPECT)]


def _macro_supply(ctx: Context) -> list[Fix]:
    w = macro_power(ctx.resolved)
    if w is None:
        return []
    return [Fix(
        "macro_supply_mixed_up", f'Write "{w.right}" in PDN_MACRO_CONNECTIONS.' if w.right
        else "Correct the order of the fields in PDN_MACRO_CONNECTIONS.",
        f'With "{w.entry}", {w.instance} {w.says}. The order is: instance, power net, ground net, '
        "power pin, ground pin.", INSPECT, evidence=DOCUMENTED,
        source=LL + "scripts/openroad/common/set_global_connections.tcl")]


def _general(ctx: Context) -> list[Fix]:
    out = _macro_supply(ctx)
    if ctx.aborted:
        return out
    out += _untimed(ctx)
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
                f"{ant:.0f} nets still collect too much charge during manufacturing. "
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
