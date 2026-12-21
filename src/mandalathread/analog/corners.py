"""Corner / Monte-Carlo fan-out for the analog flow (A-track A1, D-011).

Across-corner signoff is the analog analogue of taking the worst PVT corner in the digital
flow: a design is "clean" only if it meets spec in **every** corner (and Monte-Carlo sample).
This module fans a single parameter set across corners, then collapses the per-corner results
into one **direction-aware worst-case** :class:`AnalogResult` — for each metric it keeps the
value with the smallest pass-margin, so evaluating the spec on the merged result yields the
all-corner verdict.

Crucially, that merged result is itself an :class:`AnalogResult`, so it drops straight into
:func:`mandalathread.analog.loop.size_analog`: wrapping the per-corner runner with
:func:`make_corner_run_fn` makes the sizing loop drive the *worst* corner to spec, no loop
changes needed. Monte-Carlo is the same fan-out with sample labels instead of corner names.
"""

from __future__ import annotations

from typing import Any, Callable

from .models import AnalogMeasurement, AnalogProvenance, AnalogResult, Direction, MetricSpec

# (params, corner_label) -> a typed result for that corner / MC sample.
PerCornerFn = Callable[[dict[str, Any], str], AnalogResult]


def _margin(spec: MetricSpec, value: float) -> float:
    """Signed pass-margin: >= 0 passes, more negative is worse. Direction-aware."""
    inf = float("inf")
    if spec.direction is Direction.MIN:
        return value - spec.limit if spec.limit is not None else inf
    if spec.direction is Direction.MAX:
        return spec.limit - value if spec.limit is not None else inf
    lo = value - spec.lo if spec.lo is not None else inf
    hi = spec.hi - value if spec.hi is not None else inf
    return min(lo, hi)


def run_corners(
    per_corner: PerCornerFn, params: dict[str, Any], corners: list[str]
) -> list[AnalogResult]:
    """Simulate one parameter set across every corner / MC sample."""
    return [per_corner(params, c) for c in corners]


def worst_case_result(results: list[AnalogResult]) -> AnalogResult:
    """Collapse per-corner results into one direction-aware worst-case result.

    For each spec metric, keep the corner value with the smallest :func:`_margin`; if any
    corner is missing that metric, omit it so the spec marks it failed (can't confirm a
    corner we didn't measure). The merged result's ``checks`` therefore equal
    :func:`worst_case` (the AND of per-corner checks). Non-spec measurements are carried
    from the first result for context only.
    """
    if not results:
        raise ValueError("worst_case_result needs at least one result")
    base = results[0]
    spec = base.spec
    merged: dict[str, AnalogMeasurement] = {}

    if spec is not None:
        for key, ms in spec.metrics.items():
            vals = [r.measurements.get(key) for r in results]
            if any(m is None for m in vals):
                continue  # unmeasured in some corner -> fails across corners
            worst = min(vals, key=lambda m: _margin(ms, m.value))
            merged[key] = AnalogMeasurement(key, worst.value, worst.unit or ms.unit)
        # carry non-spec measurements from the nominal (first) corner for context
        for key, m in base.measurements.items():
            if key not in spec.metrics and key not in merged:
                merged[key] = m

    prov = AnalogProvenance(
        pdk=base.provenance.pdk,
        simulator=base.provenance.simulator,
        corner="worst-case",
        analysis=base.provenance.analysis,
        netlist=base.provenance.netlist,
        config_snapshot=dict(base.provenance.config_snapshot),
    )
    return AnalogResult(measurements=merged, spec=spec, provenance=prov)


def make_corner_run_fn(
    per_corner: PerCornerFn, corners: list[str]
) -> Callable[[dict[str, Any]], AnalogResult]:
    """Wrap a per-corner runner into a loop ``run_fn`` that signs off on the worst corner.

    Drop the result into :func:`mandalathread.analog.loop.size_analog` and the sizing loop will
    drive whichever corner is worst until the whole set meets spec — corner/MC-aware sizing
    with no changes to the loop itself.
    """

    def run_fn(params: dict[str, Any]) -> AnalogResult:
        results = run_corners(per_corner, params, corners)
        merged = worst_case_result(results)
        # ensure the sizing recipes see the params that produced this set
        merged.provenance.config_snapshot = dict(params)
        return merged

    return run_fn
