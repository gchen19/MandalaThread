"""The judgment layer (roadmap P2).

When the pattern table has no *auto* fix for a non-clean run, the loop escalates
to judgment — historically a dead stop. This turns that into a decision point: a
structured :class:`JudgmentContext` is handed to a ``JudgeFn`` that proposes a
bounded config change (or declines). In production the connected MCP agent (an
LLM) is the judge — it reads the context and proposes; :func:`heuristic_judge` is
a headless fallback for CI/tests that applies the highest-value non-auto candidate
recipe (e.g. relax the clock on a large setup gap).

The proposal is applied through the same guardrails as any recipe — the P1c
regression guard reverts it if it worsens a guarded metric, and the iteration
budget bounds how many times the judge can act — so a bad call can't run away.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from .models import RunMetrics
from .patterns import match_recipes


@dataclass
class Candidate:
    """A non-auto recipe the judge may choose to apply (or ignore)."""

    name: str
    proposes: dict[str, Any]
    rationale: str


@dataclass
class JudgmentContext:
    """Everything a judge needs to make a bounded config decision."""

    reason: str  # why the loop escalated
    metrics_summary: dict[str, Any]
    candidates: list[Candidate] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# A judge maps a context to a config-mutation dict, or None to decline (escalate).
JudgeFn = Callable[[JudgmentContext], Optional[dict[str, Any]]]


def build_context(
    reason: str,
    metrics: RunMetrics,
    summary: dict[str, Any],
    config: dict[str, Any],
    history: Optional[list[dict[str, Any]]] = None,
) -> JudgmentContext:
    """Assemble the judgment context for an escalating run."""
    candidates = [
        Candidate(r.name, r.propose(metrics), r.rationale)
        for r in match_recipes(metrics)
        if not r.auto
    ]
    return JudgmentContext(
        reason=reason,
        metrics_summary=summary,
        candidates=candidates,
        config=dict(config),
        history=list(history or []),
    )


def heuristic_judge(ctx: JudgmentContext) -> Optional[dict[str, Any]]:
    """Headless fallback judge: apply the first non-auto candidate that proposes a
    real change (e.g. ``setup_relax_clock`` on a large setup gap). Returns the
    config changes, or ``None`` to decline — e.g. ``near_zero_cells`` proposes
    nothing (a design bug, not a flow knob), so the loop escalates as before.
    """
    for cand in ctx.candidates:
        if cand.proposes:  # a non-empty proposal == an actionable knob
            return dict(cand.proposes)
    return None
