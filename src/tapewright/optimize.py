"""PPA optimization (roadmap P3a).

Signoff *closure* (the iterate loop) gets a design to clean. Optimization goes
further: sweep parameter variations to improve PPA — area, timing slack, power —
keep only the runs that stay clean, and report the **Pareto frontier** of the
non-dominated clean configs (plus the single best config per objective).

Like the iterate loop it takes an injected ``run_fn`` (``LibreLaneRunner.run``),
so it's testable headlessly, reads the same typed metrics, and pairs with the P1c
run history. See ORFS-agent (arXiv:2506.08332) for the parameter-tuning prior art
(spec §1).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from .flow import RunResult
from .models import OutcomeClass
from .patterns import classify

RunFn = Callable[[dict[str, Any]], RunResult]

# (PPAPoint attribute, direction) — what "better" means per objective.
Objective = tuple[str, str]
DEFAULT_OBJECTIVES: list[Objective] = [
    ("area_um2", "min"),
    ("wns_ns", "max"),
    ("power_w", "min"),
]


@dataclass
class PPAPoint:
    config: dict[str, Any]
    area_um2: Optional[float] = None
    wns_ns: Optional[float] = None
    power_w: Optional[float] = None
    util_pct: Optional[float] = None
    instances: Optional[int] = None
    clean: bool = False


@dataclass
class OptimizeResult:
    points: list[PPAPoint]
    frontier: list[PPAPoint]
    best: dict[str, PPAPoint] = field(default_factory=dict)  # objective key -> best point
    objectives: list[Objective] = field(default_factory=lambda: list(DEFAULT_OBJECTIVES))

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectives": self.objectives,
            "points": [asdict(p) for p in self.points],
            "frontier": [asdict(p) for p in self.frontier],
            "best": {k: asdict(p) for k, p in self.best.items()},
        }


def sweep_configs(
    base_config: dict[str, Any], sweeps: dict[str, list[Any]]
) -> list[dict[str, Any]]:
    """Per-axis candidate configs: the base plus the base with each swept knob set
    to each value (one knob changed at a time). Deduplicated, base first."""
    configs = [dict(base_config)]
    for knob, values in sweeps.items():
        for value in values:
            cfg = dict(base_config)
            cfg[knob] = value
            configs.append(cfg)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for cfg in configs:
        key = json.dumps(cfg, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            out.append(cfg)
    return out


def _evaluate(run_fn: RunFn, config: dict[str, Any]) -> PPAPoint:
    result = run_fn(config)
    m = result.metrics
    clean = bool(result.success and m is not None and classify(m) is OutcomeClass.CLEAN)
    return PPAPoint(
        config=config,
        area_um2=m.area.die_area_um2 if m else None,
        wns_ns=m.timing.wns_ns if m else None,
        power_w=m.power.total_w if m else None,
        util_pct=m.area.utilization_pct if m else None,
        instances=m.area.instance_count if m else None,
        clean=clean,
    )


def dominates(a: PPAPoint, b: PPAPoint, objectives: list[Objective]) -> bool:
    """True if ``a`` is no worse than ``b`` on every objective and strictly better
    on at least one (a value present where the other is missing counts as better)."""
    strictly_better = False
    for key, direction in objectives:
        va, vb = getattr(a, key), getattr(b, key)
        if va is None and vb is None:
            continue
        if va is None:  # a missing this metric, b has it -> a not no-worse
            return False
        if vb is None:  # a has it, b doesn't -> a better here
            strictly_better = True
            continue
        if va == vb:
            continue
        better = va < vb if direction == "min" else va > vb
        if not better:
            return False  # a strictly worse on this objective
        strictly_better = True
    return strictly_better


def pareto_front(
    points: list[PPAPoint], objectives: list[Objective] = DEFAULT_OBJECTIVES
) -> list[PPAPoint]:
    """Non-dominated clean points."""
    clean = [p for p in points if p.clean]
    return [
        p for p in clean
        if not any(dominates(q, p, objectives) for q in clean if q is not p)
    ]


def optimize(
    run_fn: RunFn,
    base_config: dict[str, Any],
    sweeps: dict[str, list[Any]],
    *,
    objectives: list[Objective] = DEFAULT_OBJECTIVES,
) -> OptimizeResult:
    """Sweep ``sweeps`` over ``base_config``, run each candidate, and return the
    Pareto frontier of clean results plus the best clean config per objective."""
    points = [_evaluate(run_fn, cfg) for cfg in sweep_configs(base_config, sweeps)]
    front = pareto_front(points, objectives)
    best: dict[str, PPAPoint] = {}
    for key, direction in objectives:
        candidates = [p for p in points if p.clean and getattr(p, key) is not None]
        if candidates:
            chooser = min if direction == "min" else max
            best[key] = chooser(candidates, key=lambda p: getattr(p, key))
    return OptimizeResult(points=points, frontier=front, best=best,
                          objectives=list(objectives))
