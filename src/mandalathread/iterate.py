"""The iterate loop (spec §4) — the harness's novel contribution.

    run flow  ->  ingest structured metrics + signoff
              ->  classify outcome (clean / pattern-known / needs-judgment)
              ->  if pattern-known: apply a fix recipe (mutate config), re-run
              ->  if judgment: stop and surface a structured summary to the LLM
              ->  stop on clean signoff, judgment, flow error, or iteration budget

The loop is deliberately decoupled from execution: it takes a ``run_fn`` that maps
a config dict to a :class:`~mandalathread.flow.RunResult`. In production that is
``LibreLaneRunner.run``; in tests it is a stub returning canned results. Every
decision (recipe chosen, config diff) is recorded in the returned history so the
agent/LLM can audit and resume.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .config import diff_config, mutate_config
from .flow import RunResult
from .guard import check_regression
from .judgment import JudgeFn, build_context
from .lec import LecResult
from .lintwarn import LintWarning, escalating_warnings
from .models import OutcomeClass, RunMetrics
from .patterns import classify, match_recipes, recipe_pdk_warning, signoff_verdict
from .rules import Fix
from .verify import TestResults

RunFn = Callable[[dict[str, Any]], RunResult]
VerifyFn = Callable[[], TestResults]  # P3b: () -> TestResults (the RTL gate)
LecFn = Callable[[], LecResult]  # O-7: () -> LecResult (RTL<->netlist equivalence)
LintFn = Callable[[], list[LintWarning]]  # O-1: () -> lint warnings (pre-harden gate)


@dataclass
class Iteration:
    index: int
    outcome: OutcomeClass
    decision: str  # recipe name, or "accepted"/"escalate"/"flow_error"/"budget_exhausted"
    metrics_summary: dict[str, Any] = field(default_factory=dict)
    config_changes: dict[str, Any] = field(default_factory=dict)
    config_diff: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""
    run_dir: Optional[str] = None  # this iteration's LibreLane run dir
    report_path: Optional[str] = None  # its per-run report card, if emitted


@dataclass
class IterateResult:
    iterations: list[Iteration]
    final_outcome: OutcomeClass
    converged: bool
    final_run: RunResult | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "final_outcome": self.final_outcome.value,
            "converged": self.converged,
            "iterations": [vars(it) | {"outcome": it.outcome.value} for it in self.iterations],
            "final_summary": self.final_run.summary() if self.final_run else None,
        }


def _summary(metrics: RunMetrics) -> dict[str, Any]:
    return {
        "wns_ns": metrics.timing.wns_ns,
        "setup_violations": metrics.timing.setup_violations,
        "drc": metrics.signoff.drc_violation_count,
        "lvs_pass": metrics.signoff.lvs_pass,
        "antenna": metrics.routing.antenna_violations,
        "instances": metrics.area.instance_count,
        "utilization_pct": metrics.area.utilization_pct,
        "signoff": signoff_verdict(metrics),
    }


def _fixes(result: RunResult) -> list[Fix]:
    """The fixes for a run: from its diagnosis if it failed, else from its metrics."""
    if result.diagnosis is not None and result.diagnosis.is_run:
        return result.diagnosis.fixes
    return match_recipes(result.metrics) if result.metrics is not None else []


def _changed(diff: dict[str, Any]) -> bool:
    return bool(diff["added"] or diff["removed"] or diff["changed"])


def _first_applicable(fixes: list[Fix], config: dict[str, Any]
                      ) -> Optional[tuple[Fix, dict[str, Any], dict[str, Any]]]:
    """The first automatic fix that changes this config, with the new config and the
    diff. A fix that is already in place has been tried, so the next one gets a turn."""
    for fix in fixes:
        if not (fix.auto and fix.config_changes):
            continue
        new_config = mutate_config(config, fix.config_changes)
        diff = diff_config(config, new_config)
        if _changed(diff):
            return fix, new_config, diff
    return None


def _describe(fixes: list[Fix]) -> str:
    return "; ".join(f"{f.name}: {f.title} {f.why}" for f in fixes)


def iterate(
    run_fn: RunFn,
    base_config: dict[str, Any],
    budget: int = 5,
    judge: Optional[JudgeFn] = None,
    verify_fn: Optional[VerifyFn] = None,
    lec_fn: Optional[LecFn] = None,
    lint_fn: Optional[LintFn] = None,
) -> IterateResult:
    """Run the closed loop until clean signoff, judgment, error, or budget.

    ``judge`` (P2): consulted when no *auto* recipe matches. If it proposes a
    config change the loop applies it (guarded like a recipe) and continues;
    otherwise — or with no judge — the loop escalates as before.

    ``verify_fn`` (P3b): an RTL verification gate run *once before hardening*
    (config mutations don't change the RTL). If the testbench fails, the loop
    surfaces the failures and escalates — no point hardening broken RTL.

    ``lec_fn`` (O-7): an *optional* logical-equivalence gate (RTL vs the
    synthesized netlist), **off by default** — pass it only for designs that opt
    in. Like ``verify_fn`` it runs *once before hardening* and, if the netlist is
    not equivalent to the RTL, surfaces the distinguishing counterexample and
    escalates rather than hardening logic that synthesis silently changed.

    ``lint_fn`` (O-1): a structured synth/lint gate run *once before hardening* —
    the cheapest gate (seconds, pure parsing). If it finds an *escalating* class
    (inferred latch / undriven / multiply-driven net), the loop surfaces the
    localized warnings and escalates rather than spending a ~3-min harden on RTL
    that is functionally wrong. Lower-signal warnings (truncation / implicit net)
    do not block.
    """
    config = dict(base_config)
    history: list[Iteration] = []
    last_run: RunResult | None = None
    # Regression guard (P1c): the run + config from just before the last applied
    # fix, so we can check the fix didn't make a guarded metric worse.
    pre_fix_metrics: RunMetrics | None = None
    pre_fix_config: dict[str, Any] | None = None
    pre_fix_decision = ""

    # Lint gate (O-1): the cheapest pre-harden gate — refuse to harden RTL with a
    # latch / undriven / multiply-driven net (functional bugs no physical metric
    # reveals). Runs first because it's seconds, not the verify gate's full sim.
    if lint_fn is not None:
        warnings = lint_fn()
        blocking = escalating_warnings(warnings)
        if blocking:
            located = "; ".join(f"{w.rule}@{w.location}" for w in blocking)
            history.append(
                Iteration(
                    0, OutcomeClass.NEEDS_JUDGMENT, "lint_failed",
                    metrics_summary={
                        "lint_warnings": len(warnings),
                        "lint_blocking": len(blocking),
                    },
                    rationale=f"structured lint flagged {len(blocking)} blocking "
                    f"warning(s) before hardening: {located}. These are functional "
                    f"RTL bugs no physical metric reveals — fix the RTL, don't spend "
                    f"a harden on it.",
                )
            )
            return IterateResult(history, OutcomeClass.NEEDS_JUDGMENT, False, None)

    # Verification gate (P3b): fail fast on broken RTL before any hardening.
    if verify_fn is not None:
        results = verify_fn()
        if not results.passed:
            failing = [c.name for c in results.cases if c.status in ("failed", "error")]
            n_bad = results.failures + results.errors
            history.append(
                Iteration(
                    0, OutcomeClass.NEEDS_JUDGMENT, "verify_failed",
                    metrics_summary={"tests_total": results.total, "tests_failed": n_bad},
                    rationale=f"verification failed before hardening: {n_bad}/{results.total} "
                    f"test(s) failed ({', '.join(failing) or 'see results.xml'}); fix the "
                    f"RTL/testbench, don't harden broken logic.",
                )
            )
            return IterateResult(history, OutcomeClass.NEEDS_JUDGMENT, False, None)

    # Equivalence gate (O-7, opt-in): RTL must match the synthesized netlist
    # before we spend a harden on it. A non-equivalent netlist (or an
    # inconclusive check) escalates with the distinguishing counterexample.
    if lec_fn is not None:
        lec = lec_fn()
        if lec.equivalent is not True:
            cex = "" if lec.counterexample is None else (
                " counterexample=" + ", ".join(
                    f"{k}={v}" for k, v in sorted(lec.counterexample.items())
                )
            )
            verdict = ("netlist NOT logically equivalent to RTL"
                       if lec.equivalent is False
                       else f"LEC inconclusive ({lec.error or 'no verdict'})")
            history.append(
                Iteration(
                    0, OutcomeClass.NEEDS_JUDGMENT, "lec_failed",
                    metrics_summary={
                        "lec_equivalent": lec.equivalent,
                        "lec_counterexample": lec.counterexample,
                    },
                    rationale=f"{verdict} before hardening;{cex} synthesis changed "
                    f"behaviour simulation may miss — fix the RTL/synth, don't "
                    f"harden a divergent netlist.",
                )
            )
            return IterateResult(history, OutcomeClass.NEEDS_JUDGMENT, False, None)

    for i in range(budget):
        result = run_fn(config)
        last_run = result
        rd = str(result.run_dir) if result.run_dir else None
        rp = str(result.report_path) if result.report_path else None

        if result.metrics is None:  # the flow stopped early (or never started)
            why = result.failure or "the flow produced no metrics"
            fixes = _fixes(result)
            step = _first_applicable(fixes, config)
            if step is None:
                history.append(
                    Iteration(i, OutcomeClass.FLOW_ERROR,
                              "escalate" if fixes else "flow_error",
                              rationale=why + (f" Not applied automatically: "
                                               f"{_describe(fixes)}" if fixes else ""),
                              run_dir=rd, report_path=rp)
                )
                return IterateResult(history, OutcomeClass.FLOW_ERROR, False, result)
            fix, new_config, diff = step
            history.append(
                Iteration(i, OutcomeClass.FLOW_ERROR, fix.name,
                          config_changes=fix.config_changes, config_diff=diff,
                          rationale=f"{why} {fix.title} {fix.why}",
                          run_dir=rd, report_path=rp)
            )
            config = new_config
            continue

        metrics = result.metrics
        summary = _summary(metrics)

        # Regression guard: did the last applied fix make a guarded metric worse?
        if pre_fix_metrics is not None:
            regressions = check_regression(pre_fix_metrics, metrics)
            if regressions:
                history.append(
                    Iteration(i, OutcomeClass.NEEDS_JUDGMENT, "revert", summary,
                              config_diff=diff_config(config, pre_fix_config),
                              rationale=f"'{pre_fix_decision}' regressed "
                              f"{', '.join(regressions)}; reverted to the prior config "
                              f"and escalated to judgment.",
                              run_dir=rd, report_path=rp)
                )
                return IterateResult(history, OutcomeClass.NEEDS_JUDGMENT, False, result)

        fixes = _fixes(result)
        outcome = classify(metrics)
        if outcome is OutcomeClass.CLEAN and not result.success:
            # LibreLane failed over something the metrics do not show.
            outcome = OutcomeClass.NEEDS_JUDGMENT

        if outcome is OutcomeClass.CLEAN:
            history.append(
                Iteration(i, outcome, "accepted", summary, run_dir=rd, report_path=rp)
            )
            return IterateResult(history, outcome, True, result)

        step = _first_applicable(fixes, config)
        if step is None:
            tried = [f.name for f in fixes if f.auto and f.config_changes]
            rationale = _describe(fixes) or result.failure \
                or "no known fix matches this run"
            if tried:
                rationale = f"already applied, but the issue persists: " \
                            f"{', '.join(tried)}. {rationale}"
            # P2: consult the judgment layer before giving up. If it proposes a
            # real config change, apply it (guarded like a recipe) and continue.
            if judge is not None:
                serialized = [
                    {"index": it.index, "decision": it.decision,
                     "outcome": it.outcome.value, "rationale": it.rationale}
                    for it in history
                ]
                ctx = build_context(rationale, metrics, summary, config, serialized)
                proposal = judge(ctx)
                if proposal:
                    new_config = mutate_config(config, proposal)
                    diff = diff_config(config, new_config)
                    if _changed(diff):
                        applied = ", ".join(f"{k}={v}" for k, v in proposal.items())
                        history.append(
                            Iteration(i, OutcomeClass.NEEDS_JUDGMENT, "judgment", summary,
                                      config_changes=proposal, config_diff=diff,
                                      rationale=f"judgment layer applied {applied} ({rationale})",
                                      run_dir=rd, report_path=rp)
                        )
                        pre_fix_metrics, pre_fix_config, pre_fix_decision = (
                            metrics, config, "judgment")
                        config = new_config
                        continue
            history.append(
                Iteration(i, OutcomeClass.NEEDS_JUDGMENT, "escalate", summary,
                          rationale=rationale, run_dir=rd, report_path=rp)
            )
            return IterateResult(history, OutcomeClass.NEEDS_JUDGMENT, False, result)

        # Pattern-known: apply it and re-run. A fix measured on another PDK is applied
        # all the same (its variables are flow-level), with the caveat on record.
        fix, new_config, diff = step
        rationale = f"{fix.title} {fix.why}"
        pdk_warn = recipe_pdk_warning(fix, metrics.provenance.pdk)
        if pdk_warn:
            rationale = f"{rationale} [{pdk_warn}]"
        history.append(
            Iteration(i, OutcomeClass.PATTERN_KNOWN, fix.name, summary,
                      config_changes=fix.config_changes, config_diff=diff,
                      rationale=rationale, run_dir=rd, report_path=rp)
        )
        # Snapshot for the next iteration's regression guard.
        pre_fix_metrics, pre_fix_config, pre_fix_decision = metrics, config, fix.name
        config = new_config

    # Budget exhausted without converging.
    if history:
        history[-1].decision = "budget_exhausted"
    final_outcome = history[-1].outcome if history else OutcomeClass.FLOW_ERROR
    return IterateResult(history, final_outcome, False, last_run)
