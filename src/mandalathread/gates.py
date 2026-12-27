"""The one table of signoff gates: what LibreLane checks, and what failed.

``diagnose``, ``classify``, ``report`` and the regression guard all used to carry
their own idea of "clean" and disagreed. They now evaluate this table against a
run's metrics and *resolved* config, the way LibreLane does:

* a count above zero fails its checker, unless the ``ERROR_ON_*`` switch is off,
  in which case the violation is still there and is reported as **waived**;
* a timing check fails only at the corners its wildcards select
  (``*_VIOLATION_CORNERS``, falling back to ``TIMING_VIOLATION_CORNERS``); a
  violation at any other corner is a **warning**;
* a metric nobody reported is **not_reported**, never a pass. The same goes for a setup or
  hold count of zero when no path was timed, or hold was never looked at in a fast corner.

Checker names, metrics and switches are copied from LibreLane's
``steps/checker.py`` (identical in 3.0.4, 3.0.19 and 3.1.0rc2);
``tests/test_gates.py`` re-checks the table against a LibreLane checkout.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

FAIL = "fail"
PASS = "pass"
WARN = "warn"  # violated only where LibreLane does not enforce it
WAIVED = "waived"  # violated, but the config turned the error off
UNCHECKED = "unchecked"  # violated, and LibreLane has no check for it
NOT_REPORTED = "not_reported"


@dataclass(frozen=True)
class Gate:
    check: str  # LibreLane checker id
    metric: str
    label: str  # plain-language name
    #: ERROR_ON_* switch (count checks) or the corner-wildcard variable (timing)
    control: Optional[str]
    timing: bool = False
    default_on: bool = True  # value of the switch when the config does not say
    #: without a result for this gate a run cannot be called clean
    required: bool = False
    #: what checker.py calls the metric in "<n> <description> found."
    description: str = ""


GATES: tuple[Gate, ...] = (
    Gate("Checker.LintErrors", "design__lint_error__count", "lint errors",
         "ERROR_ON_LINTER_ERRORS", description="Lint errors"),
    Gate("Checker.LintTimingConstructs", "design__lint_timing_construct__count",
         "timing constructs in RTL", None, description="Lint Timing Errors"),
    Gate("Checker.LintWarnings", "design__lint_warning__count", "lint warnings",
         "ERROR_ON_LINTER_WARNINGS", default_on=False, description="Lint warnings"),
    Gate("Checker.YosysUnmappedCells", "design__instance_unmapped__count",
         "unmapped cells", "ERROR_ON_UNMAPPED_CELLS",
         description="Unmapped Yosys instances"),
    Gate("Checker.YosysSynthChecks", "synthesis__check_error__count",
         "Yosys check errors", "ERROR_ON_SYNTH_CHECKS",
         description="Yosys check errors"),
    Gate("Checker.PowerGridViolations", "design__power_grid_violation__count",
         "power grid violations", "ERROR_ON_PDN_VIOLATIONS",
         description="power grid violations (as reported by OpenROAD PSM- you may "
                     "ignore these if LVS passes)"),
    Gate("Checker.TrDRC", "route__drc_errors", "routing DRC errors",
         "ERROR_ON_TR_DRC", description="Routing DRC errors"),
    Gate("Checker.DisconnectedPins", "design__critical_disconnected_pin__count",
         "critical disconnected pins", "ERROR_ON_DISCONNECTED_PINS",
         description="critical disconnected pins"),
    Gate("Checker.WireLength", "route__wirelength__max", "over-long wires",
         "ERROR_ON_LONG_WIRE", description="Threshold-surpassing long wires"),
    Gate("Checker.XOR", "design__xor_difference__count", "Magic/KLayout XOR differences",
         "ERROR_ON_XOR_ERROR", description="XOR differences"),
    Gate("Checker.MagicDRC", "magic__drc_error__count", "Magic DRC errors",
         "ERROR_ON_MAGIC_DRC", description="Magic DRC errors"),
    Gate("Checker.KLayoutDRC", "klayout__drc_error__count", "KLayout DRC errors",
         "ERROR_ON_KLAYOUT_DRC", description="KLayout DRC errors"),
    Gate("Checker.KLayoutDensity", "klayout__density_error__count",
         "KLayout density errors", "ERROR_ON_KLAYOUT_DENSITY",
         description="KLayout density errors"),
    Gate("Checker.KLayoutAntenna", "klayout__antenna_error__count",
         "KLayout antenna errors", "ERROR_ON_KLAYOUT_ANTENNA",
         description="KLayout antenna errors"),
    Gate("Checker.IllegalOverlap", "magic__illegal_overlap__count", "illegal overlaps",
         "ERROR_ON_ILLEGAL_OVERLAPS", description="Magic Illegal Overlap errors"),
    Gate("Checker.LVS", "design__lvs_error__count", "LVS errors",
         "ERROR_ON_LVS_ERROR", required=True, description="LVS errors"),
    Gate("Checker.SetupViolations", "timing__setup_vio__count", "setup violations",
         "SETUP_VIOLATION_CORNERS", timing=True, required=True),
    Gate("Checker.HoldViolations", "timing__hold_vio__count", "hold violations",
         "HOLD_VIOLATION_CORNERS", timing=True, required=True),
    Gate("Checker.MaxSlewViolations", "design__max_slew_violation__count",
         "max slew violations", "MAX_SLEW_VIOLATION_CORNERS", timing=True),
    Gate("Checker.MaxCapViolations", "design__max_cap_violation__count",
         "max capacitance violations", "MAX_CAP_VIOLATION_CORNERS", timing=True),
)

GATE_BY_DESCRIPTION = {g.description: g for g in GATES if g.description}

#: at least one of these has to have run before a layout can be called DRC clean
DRC_CHECKS = ("Checker.MagicDRC", "Checker.KLayoutDRC")

#: used when resolved.json does not name the corners (checker.py corner_override;
#: slew and cap default to [""], which matches nothing)
_DEFAULT_CORNERS = {
    "HOLD_VIOLATION_CORNERS": ["*"],
    "MAX_SLEW_VIOLATION_CORNERS": [""],
    "MAX_CAP_VIOLATION_CORNERS": [""],
}


@dataclass
class GateResult:
    check: str
    label: str
    metric: str
    status: str
    value: Optional[float] = None
    #: violating corners LibreLane enforces / does not enforce
    corners: list[str] = field(default_factory=list)
    other_corners: list[str] = field(default_factory=list)
    worst_slack_ns: Optional[float] = None  # setup/hold, at the enforced corners
    control: Optional[str] = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], "")}

    @property
    def text(self) -> str:
        if not self.corners and "matches no corner" in self.note:
            return f"the check for {self.label} covers no corner"
        n = "" if self.value is None else f"{format_count(self.value)} "
        label = self.label
        if self.value == 1 and label.endswith("s"):
            label = label[:-1]
        out = f"{n}{label}"
        if self.worst_slack_ns is not None and self.status == FAIL:
            out += f", worst slack {self.worst_slack_ns:.3f} ns"
        if self.corners:
            out += f" at {', '.join(self.corners)}"
        return out


def format_count(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def is_number(v: Any) -> bool:
    # 1e18 is far above any real metric; JSON allows integers that no float can hold, and NaN
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and not (
        isinstance(v, int) and abs(v) > 10**18)


def no_path(v: Any) -> bool:
    """Whether a slack is OpenSTA's "there is no path": 1e39 (which LibreLane writes as a
    long integer) or infinity."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) >= 1e18


def untimed(metrics: dict[str, Any], kind: str) -> bool:
    """Whether no corner had a single path with a ``setup``/``hold`` check. The count of
    violations is then zero because there was nothing to count."""
    base = f"timing__{kind}__ws"
    slacks = [v for k, v in metrics.items() if k == base or k.startswith(f"{base}__corner:")]
    return bool(slacks) and all(no_path(v) for v in slacks)


#: how the corners in which hold fails first are called, by PDK family
_FAST = re.compile(r"(?:^|_)(?:ff|fast)_")
_KNOWN_CORNERS = ("sky130", "gf180mcu", "ihp-")


def corner_match(corner: str, wildcards: list[str]) -> bool:
    """LibreLane ``common/misc.py`` Filter: fnmatch, ``!`` prefixes exclude."""
    inc = [w for w in wildcards if w and not w.startswith("!")]
    exc = [w[1:] for w in wildcards if w.startswith("!")]
    return (any(fnmatch.fnmatch(corner, w) for w in inc)
            and not any(fnmatch.fnmatch(corner, w) for w in exc))


def enforced_wildcards(var: str, resolved: dict[str, Any]) -> list[str]:
    """The corner wildcards a timing checker enforces under this config."""
    wild = resolved.get(var) if var in resolved else _DEFAULT_CORNERS.get(var)
    if not wild:
        wild = resolved.get("TIMING_VIOLATION_CORNERS")
    if not wild:
        wild = ["*"]  # unknown config: enforce everywhere rather than hide a violation
    if isinstance(wild, str):
        return [wild]
    # anything but a list is damage: enforce everywhere rather than hide a violation
    return [str(w) for w in wild] if isinstance(wild, (list, tuple)) else ["*"]


def wildcard_setting(var: str, resolved: dict[str, Any]) -> str:
    """The setting that :func:`enforced_wildcards` takes the wildcards from."""
    wild = resolved.get(var) if var in resolved else _DEFAULT_CORNERS.get(var)
    return var if wild or not resolved.get("TIMING_VIOLATION_CORNERS") \
        else "TIMING_VIOLATION_CORNERS"


def _selects_any(wild: list[str]) -> bool:
    return any(w and not w.startswith("!") for w in wild)


def signoff_wildcards(var: str, resolved: dict[str, Any]) -> list[str]:
    """The corners at which setup or hold counts, whatever ``var`` says.

    That is what LibreLane enforces when ``var`` is left alone: every corner for hold,
    ``TIMING_VIOLATION_CORNERS`` for setup. A config can narrow ``var``, or switch the
    check off with ``[""]``; what it then skips here is waived, not met.
    """
    if var == "HOLD_VIOLATION_CORNERS":
        return ["*"]
    wild = enforced_wildcards(var, {k: v for k, v in resolved.items() if k != var})
    return wild if _selects_any(wild) else ["*"]


def counts_for_signoff(corner: str, var: str, resolved: dict[str, Any]) -> bool:
    return (corner_match(corner, enforced_wildcards(var, resolved))
            or corner_match(corner, signoff_wildcards(var, resolved)))


def by_corner(metrics: dict[str, Any], base: str) -> dict[str, float]:
    prefix = f"{base}__corner:"
    return {k[len(prefix):]: v for k, v in metrics.items()
            if k.startswith(prefix) and is_number(v)}


def worst_slack(metrics: dict[str, Any], kind: str,
                resolved: Optional[dict[str, Any]] = None) -> Optional[float]:
    """Worst ``setup``/``hold`` slack in ns over the corners that count.

    Falls back to the all-corner number when no per-corner slack was reported.
    """
    var = f"{kind.upper()}_VIOLATION_CORNERS"
    vals = [v for c, v in by_corner(metrics, f"timing__{kind}__ws").items()
            if counts_for_signoff(c, var, resolved or {}) and not no_path(v)]
    if vals:
        return min(vals)
    if untimed(metrics, kind):
        return None  # wns is 0 then, which looks like a path that just meets
    for key in (f"timing__{kind}__ws", f"timing__{kind}__wns"):
        v = metrics.get(key)
        if is_number(v) and not no_path(v):
            return v
    return None


def _count_gate(g: Gate, metrics: dict[str, Any], resolved: dict[str, Any]) -> GateResult:
    v = metrics.get(g.metric)
    r = GateResult(g.check, g.label, g.metric, NOT_REPORTED, control=g.control)
    if not is_number(v):
        return r
    r.value = v
    limit: float = 0
    if g.check == "Checker.WireLength":
        # The metric is a length, compared with a threshold that is usually unset.
        thr = resolved.get("WIRE_LENGTH_THRESHOLD")
        if not is_number(thr):
            r.status, r.note = PASS, "no wire length threshold configured"
            return r
        limit = thr
    if v <= limit:
        r.status = PASS
        return r
    on = resolved.get(g.control) if g.control else True
    r.status = FAIL if (g.default_on if on is None else bool(on)) else WAIVED
    if r.status == WAIVED and not g.default_on:
        r.status = WARN  # e.g. lint warnings: off unless asked for, not a waiver
    return r


def _timing_gate(g: Gate, metrics: dict[str, Any], resolved: dict[str, Any]) -> GateResult:
    r = GateResult(g.check, g.label, g.metric, NOT_REPORTED, control=g.control)
    corners = by_corner(metrics, g.metric)
    total = metrics.get(g.metric)
    if not corners and not is_number(total):
        return r
    if g.check in ("Checker.SetupViolations", "Checker.HoldViolations"):
        r.worst_slack_ns = worst_slack(
            metrics, "setup" if "Setup" in g.check else "hold", resolved)
    if not corners:  # only the total is known: no corner to excuse it
        r.value, r.status = total, FAIL if total > 0 else PASS
        if total > 0 and g.required and not _selects_any(
                enforced_wildcards(g.control or "", resolved)):
            r.status = WAIVED
        return r
    var = g.control or ""
    wild = enforced_wildcards(var, resolved)
    bad = {c: v for c, v in corners.items() if v > 0}
    r.corners = sorted(c for c in bad if corner_match(c, wild))
    enforced = bool(r.corners)
    if g.required and not enforced:  # slew and cap are off by default, on every design
        r.corners = sorted(c for c in bad if counts_for_signoff(c, var, resolved))
    r.other_corners = sorted(set(bad) - set(r.corners))
    r.value = max((bad[c] for c in r.corners), default=max(bad.values(), default=0))
    unmatched = [w for w in wild if w and not w.startswith("!")
                 and not any(fnmatch.fnmatch(c, w) for c in corners)]
    if unmatched:
        # LibreLane raises for this too: the check would silently cover nothing.
        r.status = FAIL
        r.note = (f"{wildcard_setting(var, resolved)} matches no corner of this run: "
                  + ", ".join(unmatched))
    elif r.corners:
        r.status = FAIL if enforced else WAIVED
    else:
        r.status = WARN if r.other_corners else PASS
    return r


def set_untimed(r: GateResult, note: str) -> None:
    """Take back a pass that rests on nothing. A violation that was found stays."""
    if r.status in (PASS, WARN):
        if r.status == PASS:
            r.value, r.worst_slack_ns = None, None
        r.status, r.note = NOT_REPORTED, note
    elif r.status == NOT_REPORTED and not r.note:
        r.note = note


def _no_registers(metrics: dict[str, Any]) -> bool:
    base = "design__instance__count__class:"
    return any(k.startswith(base) for k in metrics) and not any(
        metrics.get(base + c) for c in ("sequential_cell", "macro"))


def _doubt_timing(results: list[GateResult], metrics: dict[str, Any],
                  resolved: dict[str, Any]) -> None:
    for r in results:
        if r.check not in (SETUP_CHECK, HOLD_CHECK) or r.status not in (PASS, WARN):
            continue
        kind = "setup" if r.check == SETUP_CHECK else "hold"
        if untimed(metrics, kind):
            if _no_registers(metrics):
                continue  # constant outputs, say: there is no path, and nothing is wrong
            set_untimed(r, f"not one path has a {kind} check")
        elif r.check == HOLD_CHECK:
            corners = sorted(by_corner(metrics, r.metric))
            if corners and str(resolved.get("PDK") or "").startswith(_KNOWN_CORNERS) \
                    and not any(_FAST.search(c) for c in corners):
                set_untimed(r, f"only {', '.join(corners)} was analysed, and hold fails first "
                            "at a fast corner")


def evaluate(metrics: dict[str, Any], resolved: Optional[dict[str, Any]] = None
             ) -> list[GateResult]:
    """Evaluate every gate. Order follows the flow."""
    resolved = resolved or {}
    out = [(_timing_gate if g.timing else _count_gate)(g, metrics, resolved)
           for g in GATES]
    _doubt_timing(out, metrics, resolved)
    if resolved.get("RUN_MCSTA") is False:
        # The numbers left in the metrics are estimates from before routing.
        out = [GateResult(r.check, r.label, r.metric, NOT_REPORTED, control=r.control,
                          note="RUN_MCSTA is off, so timing was not analysed after routing")
               if g.timing else r for g, r in zip(GATES, out)]
    ant = metrics.get("route__antenna_violation__count")
    out.append(GateResult(ANTENNA, "antenna violations", "route__antenna_violation__count",
                          NOT_REPORTED if not is_number(ant) else
                          UNCHECKED if ant > 0 else PASS,
                          ant if is_number(ant) else None))
    # Two switches that shuttles turn off on purpose, because a second check covers
    # the same ground. Then it is worth a mention, not a violation.
    by = {r.check: r for r in out}
    for check, cover, why in (
        ("Checker.PowerGridViolations", "Checker.LVS", "LVS passed"),
        ("Checker.MagicDRC", "Checker.KLayoutDRC", "KLayout DRC passed"),
    ):
        if by[check].status == WAIVED and by[cover].status == PASS:
            by[check].status, by[check].note = WARN, f"not enforced; {why}"
    return out


SETUP_CHECK = "Checker.SetupViolations"
LVS_CHECK = "Checker.LVS"
HOLD_CHECK = "Checker.HoldViolations"
#: LibreLane repairs and counts antenna violations but never fails for them
ANTENNA = "antenna"
#: a run with one of these is not clean
BAD = (FAIL, WAIVED, UNCHECKED)

CLEAN = "clean"
VIOLATIONS = "violations"
INCOMPLETE = "incomplete"


def verdict(results: list[GateResult]) -> str:
    """``clean`` / ``violations`` / ``incomplete``.

    ``clean`` needs positive evidence: LVS, setup, hold and at least one DRC deck
    reported and nothing failed or waived. A waived signoff violation counts as a
    violation, because the silicon does not know about the waiver.
    """
    if any(r.status in BAD for r in results):
        return VIOLATIONS
    seen = {r.check for r in results if r.status != NOT_REPORTED}
    needed = {g.check for g in GATES if g.required}
    if not needed <= seen or not any(c in seen for c in DRC_CHECKS):
        return INCOMPLETE
    return CLEAN


def missing_evidence(results: list[GateResult]) -> list[str]:
    """Which results stand between this run and a verdict."""
    seen = {r.check for r in results if r.status != NOT_REPORTED}
    out = [g.label for g in GATES if g.required and g.check not in seen]
    if not any(c in seen for c in DRC_CHECKS):
        out.append("a DRC result (Magic or KLayout)")
    return out
