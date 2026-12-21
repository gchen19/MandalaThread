"""Analog sizing recipes — structure + the per-PDK honesty hook (A-track A1, D-011).

The analog analogue of :mod:`mandalathread.patterns`: a :class:`SizingRecipe` detects a
spec miss in a typed :class:`AnalogResult` and *proposes* a conservative device-parameter
change (a starting point, never an auto-applied PPA trade — the D-003 posture). As with the
digital recipes' ``validated_pdks`` (D-010), a recipe records where its numeric tuning is
**proven**; analog tuning is process-dependent and **nothing is proven yet**, so the default
is the empty set and every proposal carries a caveat until a live close validates it.

This is the A1 scaffold: the recipe *type*, the caveat hook, and one worked example. The
closed sizing loop (apply -> re-sim -> re-evaluate across corners, with ``guard`` +
``judgment`` + a Pareto ``optimize``) builds on this — the next A1 increment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..pdk import resolve_family
from .models import AnalogResult

# Nothing is analog-validated yet (A1 is brand new); a live sized-close on a PDK adds it.
DEFAULT_ANALOG_VALIDATED_PDKS: tuple[str, ...] = ()


@dataclass
class SizingRecipe:
    """A detect→propose rule over a typed analog result (mirrors ``FixRecipe``)."""

    name: str
    description: str
    detects: Callable[[AnalogResult], bool]
    propose: Callable[[AnalogResult], dict[str, Any]]
    rationale: str
    params: list[str] = field(default_factory=list)  # device knobs it touches
    auto: bool = False  # analog defaults to NON-auto: propose, a human/judge decides
    validated_pdks: tuple[str, ...] = DEFAULT_ANALOG_VALIDATED_PDKS

    def matches(self, result: AnalogResult) -> bool:
        try:
            return bool(self.detects(result))
        except Exception:  # noqa: BLE001 — a detector must never crash the loop
            return False


def recipe_caveat(recipe: SizingRecipe, pdk: Optional[str]) -> Optional[str]:
    """A caveat when a recipe's tuning isn't proven on ``pdk`` (None if it is).

    Mirrors :func:`mandalathread.patterns.recipe_pdk_warning`. With the default empty
    ``validated_pdks``, this always fires — honest: analog sizing tuning is unproven
    everywhere until a live sized-close validates it on a given process.
    """
    family = resolve_family(pdk) if pdk else None
    if family is not None and family in recipe.validated_pdks:
        return None
    proven = ", ".join(recipe.validated_pdks) if recipe.validated_pdks else "no PDK yet"
    where = family or (pdk or "an unspecified PDK")
    return (
        f"{recipe.name}: sizing tuning validated on {proven}, not {where}; the proposed "
        "change is a starting point — re-simulate and verify on this process."
    )


# --- worked recipes ---------------------------------------------------------
# Each is keyed to a gain miss *and* a specific device knob, so only the recipe whose
# knob the design actually exposes fires (a MOS OTA has `w_input`; an HBT amp has `nx`).


def _knob(r: AnalogResult, name: str):
    """The current value of a device knob from the result's config snapshot, or None."""
    v = r.provenance.config_snapshot.get(name)
    return v if isinstance(v, (int, float)) else None


def _miss_with_knob(metric: str, knob: str) -> Callable[[AnalogResult], bool]:
    """Detector: `metric` missed its spec *and* this design exposes the `knob`."""

    def detects(r: AnalogResult) -> bool:
        return r.checks.get(metric) is False and _knob(r, knob) is not None

    return detects


def _gain_miss_with_knob(name: str) -> Callable[[AnalogResult], bool]:
    """A gain miss gated on the `name` knob (the common case)."""
    return _miss_with_knob("gain_db", name)


def _scale_knob(name: str, factor: float) -> Callable[[AnalogResult], dict[str, Any]]:
    """Proposer: bump `name` by `factor` (a conservative, repeatable relative step)."""

    def propose(r: AnalogResult) -> dict[str, Any]:
        v = _knob(r, name)
        return {name: round(v * factor, 12)} if v is not None else {}

    return propose


GAIN_BOOST = SizingRecipe(
    name="boost_input_pair_gain",
    description="Low DC gain → widen the input differential pair to raise gm.",
    detects=_gain_miss_with_knob("w_input"),
    propose=_scale_knob("w_input", 1.5),
    rationale="Gain ∝ gm·Rout; widening the input pair raises gm. Conservative 1.5x step.",
    params=["w_input"],
)

DEVICE_SIZE_BOOST = SizingRecipe(
    name="boost_device_size",
    description="Low gain → more device fingers (Nx) to raise the bias current and gm.",
    detects=_gain_miss_with_knob("nx"),
    propose=_scale_knob("nx", 1.5),
    rationale="Gain ∝ gm = Ic/Vt; more emitter fingers (Nx) raises Ic and gm. "
    "Conservative 1.5x step.",
    params=["nx"],
)

GAIN_LENGTH_BOOST = SizingRecipe(
    name="lengthen_for_gain",
    description="Low gain → longer channel length to raise output resistance / intrinsic gain.",
    detects=_gain_miss_with_knob("l_dev"),
    propose=_scale_knob("l_dev", 1.5),
    rationale="Intrinsic gain gm/gds rises with channel length (gds ∝ 1/L). "
    "Conservative 1.5x step.",
    params=["l_dev"],
)

PHASE_MARGIN_COMP = SizingRecipe(
    name="compensate_phase_margin",
    description="Low phase margin → increase the Miller compensation cap Cc.",
    detects=_miss_with_knob("phase_margin", "c_c"),
    propose=_scale_knob("c_c", 1.5),
    rationale="Miller compensation: a larger Cc pulls the dominant pole down and splits "
    "it from the second pole, raising phase margin (at the cost of UGBW). 1.5x step.",
    params=["c_c"],
)

SIZING_RECIPES: list[SizingRecipe] = [
    GAIN_BOOST,
    DEVICE_SIZE_BOOST,
    GAIN_LENGTH_BOOST,
    PHASE_MARGIN_COMP,
]


def match_recipes(result: AnalogResult) -> list[SizingRecipe]:
    """Every sizing recipe whose detector fires on this result."""
    return [r for r in SIZING_RECIPES if r.matches(result)]


def sizing_caveats(result: AnalogResult) -> list[str]:
    """Per-recipe caveats for every matching recipe, given the result's PDK."""
    pdk = result.provenance.pdk
    out = [recipe_caveat(r, pdk) for r in match_recipes(result)]
    return [c for c in out if c]
