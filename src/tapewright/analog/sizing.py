"""Analog sizing recipes — structure + the per-PDK honesty hook (A-track A1, D-011).

The analog analogue of :mod:`tapewright.patterns`: a :class:`SizingRecipe` detects a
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

    Mirrors :func:`tapewright.patterns.recipe_pdk_warning`. With the default empty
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


# --- a worked example -------------------------------------------------------
# Not wired into a live loop yet; it shows the shape and is unit-tested.


def _gain_below_spec(r: AnalogResult) -> bool:
    """The result has a spec, it was evaluated, and the gain metric missed."""
    return "gain_db" in r.checks and r.checks["gain_db"] is False


def _boost_input_pair(r: AnalogResult) -> dict[str, Any]:
    """Conservative first move for low gain: widen the input pair ~1.5x (gm ↑).

    Reads the current width from the result's ``config_snapshot`` when present; emits a
    relative bump so it's netlist-agnostic. Intentionally small + repeatable (D-003).
    """
    w = r.provenance.config_snapshot.get("w_input")
    proposed = round(w * 1.5, 4) if isinstance(w, (int, float)) else None
    return {"w_input": proposed, "w_input_scale": 1.5}


GAIN_BOOST = SizingRecipe(
    name="boost_input_pair_gain",
    description="Low DC gain → widen the input differential pair to raise gm.",
    detects=_gain_below_spec,
    propose=_boost_input_pair,
    rationale="Gain ∝ gm·Rout; widening the input pair raises gm. Conservative 1.5x step.",
    params=["w_input"],
)

SIZING_RECIPES: list[SizingRecipe] = [GAIN_BOOST]


def match_recipes(result: AnalogResult) -> list[SizingRecipe]:
    """Every sizing recipe whose detector fires on this result."""
    return [r for r in SIZING_RECIPES if r.matches(result)]


def sizing_caveats(result: AnalogResult) -> list[str]:
    """Per-recipe caveats for every matching recipe, given the result's PDK."""
    pdk = result.provenance.pdk
    out = [recipe_caveat(r, pdk) for r in match_recipes(result)]
    return [c for c in out if c]
