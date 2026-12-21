"""Pareto optimization for the analog flow (A-track A1, D-011).

Mirror of :mod:`mandalathread.optimize` for SPICE. The sizing loop *closes* a spec; this goes
further: sweep device-parameter variations, keep only spec-clean points, and report the
**Pareto frontier** of non-dominated configs (plus the best clean config per objective).

Objectives are measurement keys + a direction (e.g. ``("ugbw", "max")``, ``("power_w",
"min")``), so a design's own metrics drive the trade-off — the classic analog tension, UGBW
vs phase margin via the Miller cap, falls straight out as a frontier. Like the digital
optimizer it takes an injected ``run_fn`` (a plain or corner-wrapped :func:`size_analog`
runner), so it's testable headlessly and reuses the typed :class:`AnalogResult`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from .models import AnalogResult

AnalogRunFn = Callable[[dict[str, Any]], AnalogResult]
# (measurement key, direction) — what "better" means per objective.
AnalogObjective = tuple[str, str]


@dataclass
class AnalogPoint:
    params: dict[str, Any]
    metrics: dict[str, float] = field(default_factory=dict)
    clean: bool = False


@dataclass
class AnalogOptimizeResult:
    points: list[AnalogPoint]
    frontier: list[AnalogPoint]
    best: dict[str, AnalogPoint] = field(default_factory=dict)  # objective key -> best
    objectives: list[AnalogObjective] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectives": self.objectives,
            "points": [asdict(p) for p in self.points],
            "frontier": [asdict(p) for p in self.frontier],
            "best": {k: asdict(p) for k, p in self.best.items()},
        }


def sweep_params(
    base_params: dict[str, Any], sweeps: dict[str, list[Any]]
) -> list[dict[str, Any]]:
    """Per-axis candidate params: the base plus the base with each swept knob set to each
    value (one knob changed at a time). Deduplicated, base first."""
    candidates = [dict(base_params)]
    for knob, values in sweeps.items():
        for value in values:
            cfg = dict(base_params)
            cfg[knob] = value
            candidates.append(cfg)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for cfg in candidates:
        key = json.dumps(cfg, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            out.append(cfg)
    return out


def _evaluate(run_fn: AnalogRunFn, params: dict[str, Any]) -> AnalogPoint:
    result = run_fn(params)
    metrics = {k: m.value for k, m in result.measurements.items()}
    return AnalogPoint(params=params, metrics=metrics, clean=result.clean is True)


def _val(p: AnalogPoint, key: str) -> Optional[float]:
    return p.metrics.get(key)


def dominates(a: AnalogPoint, b: AnalogPoint, objectives: list[AnalogObjective]) -> bool:
    """True if ``a`` is no worse than ``b`` on every objective and strictly better on at
    least one (a value present where the other is missing counts as better)."""
    strictly_better = False
    for key, direction in objectives:
        va, vb = _val(a, key), _val(b, key)
        if va is None and vb is None:
            continue
        if va is None:
            return False
        if vb is None:
            strictly_better = True
            continue
        if va == vb:
            continue
        better = va < vb if direction == "min" else va > vb
        if not better:
            return False
        strictly_better = True
    return strictly_better


def pareto_front(
    points: list[AnalogPoint], objectives: list[AnalogObjective]
) -> list[AnalogPoint]:
    """Non-dominated spec-clean points."""
    clean = [p for p in points if p.clean]
    return [
        p
        for p in clean
        if not any(dominates(q, p, objectives) for q in clean if q is not p)
    ]


def optimize_analog(
    run_fn: AnalogRunFn,
    base_params: dict[str, Any],
    sweeps: dict[str, list[Any]],
    *,
    objectives: list[AnalogObjective],
) -> AnalogOptimizeResult:
    """Sweep ``sweeps`` over ``base_params``, simulate each candidate, and return the Pareto
    frontier of spec-clean results plus the best clean config per objective."""
    points = [_evaluate(run_fn, cfg) for cfg in sweep_params(base_params, sweeps)]
    front = pareto_front(points, objectives)
    best: dict[str, AnalogPoint] = {}
    for key, direction in objectives:
        candidates = [p for p in points if p.clean and _val(p, key) is not None]
        if candidates:
            chooser = min if direction == "min" else max
            best[key] = chooser(candidates, key=lambda p: _val(p, key))
    return AnalogOptimizeResult(points, front, best, list(objectives))
