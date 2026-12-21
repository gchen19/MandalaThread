"""The analog sizing loop (A-track A1, D-011) — the analog analogue of ``iterate``.

    run sim  ->  ingest typed AnalogResult + evaluate the spec (clean?)
             ->  if clean: accept
             ->  if a sizing recipe matches: apply its conservative param proposal, re-sim
             ->  guard: did the move regress a previously-passing metric? revert + escalate
             ->  stop on clean spec, escalate, or budget

Like :func:`mandalathread.iterate.iterate`, it is decoupled from execution: it takes a
``run_fn`` mapping a device-parameter dict to a typed :class:`AnalogResult` (in production
a closure over :class:`mandalathread.analog.flow.SpiceRunner` that templates the params into a
netlist; in tests a deterministic stub). Every move — recipe chosen, param diff, the
unproven-tuning caveat — is recorded so the trajectory is auditable.

**Posture (D-011/D-003):** invoking ``size_analog`` is an explicit, human-initiated sizing
*search*; its output is an **advisory proposal**, never an auto-trusted silicon close. A
human owns the final analog sign-off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .models import AnalogResult
from .sizing import match_recipes, recipe_caveat

# params dict -> simulated typed result (the analog RunFn).
AnalogRunFn = Callable[[dict[str, Any]], AnalogResult]
# context dict -> an optional {param: value} proposal (the analog judge).
AnalogJudgeFn = Callable[[dict[str, Any]], Optional[dict[str, Any]]]


@dataclass
class SizingStep:
    index: int
    measurements: dict[str, float]
    checks: dict[str, bool]
    clean: bool
    decision: str  # recipe name | "accepted" | "escalate" | "revert" | "judgment" | "budget_exhausted"
    params: dict[str, Any] = field(default_factory=dict)  # params used for THIS sim
    param_changes: dict[str, Any] = field(default_factory=dict)  # change applied after
    rationale: str = ""
    caveats: list[str] = field(default_factory=list)


@dataclass
class SizingRun:
    steps: list[SizingStep]
    converged: bool
    final_result: Optional[AnalogResult] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "converged": self.converged,
            "steps": [vars(s) for s in self.steps],
            "final": self.final_result.to_dict() if self.final_result else None,
        }


def spec_regressions(prev: AnalogResult, curr: AnalogResult) -> list[str]:
    """Metrics that passed in ``prev`` but fail in ``curr`` — the analog regression guard.

    The analog analogue of :func:`mandalathread.guard.check_regression`: a sizing move that
    fixes one target must not silently break another that was already met.
    """
    cc = curr.checks
    return [k for k, ok in prev.checks.items() if ok and not cc.get(k, False)]


def _measurement_values(result: AnalogResult) -> dict[str, float]:
    return {k: m.value for k, m in result.measurements.items()}


def _apply(params: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Merge a proposal onto params, dropping no-op (None) entries."""
    merged = dict(params)
    for k, v in changes.items():
        if v is not None:
            merged[k] = v
    return merged


def size_analog(
    run_fn: AnalogRunFn,
    base_params: dict[str, Any],
    budget: int = 8,
    judge: Optional[AnalogJudgeFn] = None,
) -> SizingRun:
    """Drive device params toward a spec, re-simulating each move (advisory output).

    Applies a matching sizing recipe's conservative proposal, re-sims, and repeats until
    the spec is met across the analysis, a move regresses a previously-passing metric
    (revert + escalate), no recipe matches (consult ``judge``, else escalate), or the
    budget is spent. Returns the full :class:`SizingRun` trajectory.
    """
    params = dict(base_params)
    steps: list[SizingStep] = []
    last_result: Optional[AnalogResult] = None
    pre_move_result: Optional[AnalogResult] = None
    pre_move_params: Optional[dict[str, Any]] = None
    pre_move_decision = ""

    for i in range(budget):
        result = run_fn(params)
        last_result = result
        pdk = result.provenance.pdk
        vals = _measurement_values(result)
        checks = result.checks
        clean = result.clean is True

        # Regression guard: did the last applied move break a metric that was passing?
        if pre_move_result is not None:
            regressed = spec_regressions(pre_move_result, result)
            if regressed:
                steps.append(
                    SizingStep(
                        i, vals, checks, clean, "revert", params=params,
                        param_changes=pre_move_params or {},
                        rationale=f"'{pre_move_decision}' regressed {', '.join(regressed)}; "
                        f"reverted to the prior params and escalated for human review.",
                    )
                )
                return SizingRun(steps, False, result)

        if clean:
            steps.append(
                SizingStep(i, vals, checks, True, "accepted", params=params,
                           rationale="spec met across the analysis.")
            )
            return SizingRun(steps, True, result)

        recipes = match_recipes(result)
        auto = [r for r in recipes if r.auto]
        chosen = None
        decision_tag = ""
        if auto:
            chosen, decision_tag = auto[0], auto[0].name
        elif judge is not None:
            ctx = {
                "failures": result.failures,
                "measurements": vals,
                "checks": checks,
                "params": params,
                "pdk": pdk,
            }
            proposal = judge(ctx)
            if proposal:
                new_params = _apply(params, proposal)
                if new_params != params:
                    steps.append(
                        SizingStep(
                            i, vals, checks, False, "judgment", params=params,
                            param_changes=proposal,
                            rationale="judgment layer proposed "
                            + ", ".join(f"{k}={v}" for k, v in proposal.items()),
                        )
                    )
                    pre_move_result, pre_move_params, pre_move_decision = (
                        result, proposal, "judgment")
                    params = new_params
                    continue
        elif recipes:
            # Non-auto recipe under an explicit sizing search: apply its proposal but
            # flag it advisory (D-011 — a human signs off the result).
            chosen, decision_tag = recipes[0], f"{recipes[0].name} (advisory)"

        if chosen is None:
            steps.append(
                SizingStep(i, vals, checks, False, "escalate", params=params,
                           rationale="no sizing recipe matched the spec miss "
                           f"({', '.join(result.failures) or 'unknown'}); escalate.")
            )
            return SizingRun(steps, False, result)

        changes = chosen.propose(result)
        new_params = _apply(params, changes)
        caveat = recipe_caveat(chosen, pdk)
        caveats = [caveat] if caveat else []
        if new_params == params:
            # Proposal is a no-op (e.g. unknown current value) -> don't spin; escalate.
            steps.append(
                SizingStep(i, vals, checks, False, "escalate", params=params,
                           param_changes=changes, caveats=caveats,
                           rationale=f"{chosen.name} proposed no actionable change; escalate.")
            )
            return SizingRun(steps, False, result)

        steps.append(
            SizingStep(i, vals, checks, False, decision_tag, params=params,
                       param_changes=changes, caveats=caveats,
                       rationale=chosen.rationale)
        )
        pre_move_result, pre_move_params, pre_move_decision = result, changes, chosen.name
        params = new_params

    if steps:
        steps[-1].decision = "budget_exhausted"
    return SizingRun(steps, False, last_result)
