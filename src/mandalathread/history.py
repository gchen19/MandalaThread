"""Persistent run history (roadmap P1c).

Append one JSON record per flow run under the design dir
(``.mandalathread/history.jsonl``) so the loop can diff across runs and explain
trends without re-running. Append-only and greppable — no DB dependency — and it
lives outside ``runs/`` so it survives run-dir cleanup.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from . import ingest
from .models import RunMetrics
from .patterns import signoff_verdict

if TYPE_CHECKING:  # avoid a runtime import cycle (iterate imports nothing here)
    from .iterate import IterateResult, Iteration

HISTORY_REL = ".mandalathread/history.jsonl"
DECISIONS_REL = ".mandalathread/decisions.jsonl"


# ---------------------------------------------------------------------------
# Loop self-observability (observability arc O-8): a persisted decision log.
#
# The iterate loop's *trajectory* (``Iteration`` list) already records what it
# did; a ``Decision`` is the auditable, serialisable distillation of *why* —
# the chosen recipe, the rationale, the alternatives it weighed, a coarse
# confidence, and the regression-guard outcome. This is what makes the judgment
# layer trustworthy to a human reviewer (and is what ``mandalathread why`` prints).
# ---------------------------------------------------------------------------
# Decisions that are *not* a config-mutating fix — used to set confidence and to
# detect the guard-revert case (the falsifiability twin in the O-8 gate).
_REVERT_DECISION = "revert"
_TERMINAL_DECISIONS = {
    "accepted", "escalate", "flow_error", "budget_exhausted",
    "verify_failed", "lint_failed", "lec_failed", _REVERT_DECISION,
}


@dataclass
class Decision:
    """One iteration's auditable decision record (observability arc O-8).

    Distilled from an :class:`~mandalathread.iterate.Iteration` so it can be
    persisted and replayed without the live loop:

    * ``recipe`` — the chosen action (recipe name, or ``accepted`` / ``escalate``
      / ``revert`` / a gate-failure tag).
    * ``rationale`` — the human-readable why, carried verbatim from the loop.
    * ``alternatives`` — config changes considered/applied for this step.
    * ``confidence`` — coarse self-assessment: ``high`` for an auto recipe that
      applied a concrete change, ``medium`` for a judgment-layer proposal,
      ``low`` for an escalation/gate-failure with no confident fix.
    * ``guard_result`` — the regression-guard outcome. For a normal step this is
      ``"ok"``; for the **revert** case it NAMES the regressed metric(s) (e.g.
      ``"reverted: WNS +0.120 → -0.050 ns"``) — a decision log that omits this
      fails the O-8 falsifiability twin.
    """

    index: int
    recipe: str
    rationale: str = ""
    alternatives: dict[str, Any] = field(default_factory=dict)
    confidence: str = "low"
    guard_result: str = "ok"
    outcome: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _confidence_for(it: "Iteration") -> str:
    d = it.decision
    if d in ("accepted",):
        return "high"
    if d == "judgment":
        return "medium"
    if d in _TERMINAL_DECISIONS:
        return "low"
    # A pattern-known auto recipe that actually changed the config.
    return "high" if it.config_changes else "low"


def _guard_result_for(it: "Iteration") -> str:
    """The regression-guard outcome for an iteration.

    The loop encodes a guard *revert* as a ``revert`` decision whose rationale
    names the regressed metric(s) ("'<fix>' regressed <metrics>; reverted..."),
    so we surface that verbatim. Every other iteration passed the guard ("ok").
    """
    if it.decision == _REVERT_DECISION:
        # The loop's rationale already names the regressed metric — keep it whole
        # so the decision log carries the named regression (the O-8 twin).
        return f"reverted ({it.rationale})" if it.rationale else "reverted"
    return "ok"


def decision_from_iteration(it: "Iteration") -> Decision:
    """Distill an :class:`~mandalathread.iterate.Iteration` into a :class:`Decision`."""
    return Decision(
        index=it.index,
        recipe=it.decision,
        rationale=it.rationale,
        alternatives=dict(it.config_changes),
        confidence=_confidence_for(it),
        guard_result=_guard_result_for(it),
        outcome=it.outcome.value,
    )


def decisions(result: "IterateResult") -> list[Decision]:
    """The full per-iteration decision trail for an iterate-loop result (O-8)."""
    return [decision_from_iteration(it) for it in result.iterations]


def append_decisions(
    design_dir: str | Path, result: "IterateResult", *, run_id: Optional[str] = None
) -> Path:
    """Persist an iterate run's decision trail to ``.mandalathread/decisions.jsonl``.

    One JSON record per call (the whole trail for one ``iterate``), append-only
    and greppable like the run history — so ``mandalathread why`` can reproduce the
    trail of any past run without re-running the loop.
    """
    path = Path(design_dir) / DECISIONS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "run_id": run_id,
        "final_outcome": result.final_outcome.value,
        "converged": result.converged,
        "decisions": [d.to_dict() for d in decisions(result)],
    }
    with path.open("a") as f:
        f.write(json.dumps(record) + "\n")
    return path


def load_decisions(design_dir: str | Path) -> list[dict[str, Any]]:
    """Load all persisted decision-trail records for a design (newest last)."""
    path = Path(design_dir) / DECISIONS_REL
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text().splitlines() if ln.strip()]


def history_path(design_dir: str | Path) -> Path:
    return Path(design_dir) / HISTORY_REL


def config_hash(config: dict[str, Any]) -> str:
    """Stable short hash of a config dict (order-independent)."""
    blob = json.dumps(config, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def metric_summary(m: Optional[RunMetrics]) -> Optional[dict[str, Any]]:
    if m is None:
        return None
    return {
        "wns_ns": m.timing.wns_ns,
        "tns_ns": m.timing.tns_ns,
        "drc": m.signoff.drc_violation_count,
        "lvs_pass": m.signoff.lvs_pass,
        "antenna": m.routing.antenna_violations,
        "instances": m.area.instance_count,
        "die_area_um2": m.area.die_area_um2,
        "utilization_pct": m.area.utilization_pct,
        "power_w": m.power.total_w,
        "signoff_clean": signoff_verdict(m) == "clean",
    }


def append_run(
    design_dir: str | Path,
    *,
    run_dir: Optional[str | Path] = None,
    config: Optional[dict[str, Any]] = None,
    metrics: Optional[RunMetrics] = None,
    success: bool = True,
    flow_error: Optional[str] = None,
    report_path: Optional[str | Path] = None,
) -> Path:
    """Append one run record to the design's history; return the history path."""
    path = history_path(design_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "run_id": Path(run_dir).name if run_dir else None,
        "success": success,
        "flow_error": flow_error,
        "config_hash": config_hash(config) if config is not None else None,
        "report_path": str(report_path) if report_path else None,
        "metrics": metric_summary(metrics),
    }
    with path.open("a") as f:
        f.write(json.dumps(record) + "\n")
    return path


def load_history(design_dir: str | Path) -> list[dict[str, Any]]:
    path = history_path(design_dir)
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text().splitlines() if ln.strip()]


# --- cross-run diff --------------------------------------------------------
# (metric key, label, which direction is "better" — for callers to colour deltas)
_DIFF_FIELDS = [
    ("wns_ns", "WNS (ns)", "higher"),
    ("tns_ns", "TNS (ns)", "higher"),
    ("drc", "DRC violations", "lower"),
    ("antenna", "antenna violations", "lower"),
    ("utilization_pct", "utilisation %", None),
    ("instances", "instances", None),
    ("die_area_um2", "die area µm²", "lower"),
    ("power_w", "power W", "lower"),
]


def diff_runs(run_a: str | Path, run_b: str | Path) -> dict[str, Any]:
    """Ingest two run dirs and return a typed metric delta (run_a → run_b)."""
    sa = metric_summary(ingest.ingest_run(Path(run_a))) or {}
    sb = metric_summary(ingest.ingest_run(Path(run_b))) or {}
    rows = []
    for key, label, better in _DIFF_FIELDS:
        a, b = sa.get(key), sb.get(key)
        delta = b - a if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
        rows.append(
            {"metric": label, "before": a, "after": b, "delta": delta, "better": better}
        )
    return {"run_a": Path(run_a).name, "run_b": Path(run_b).name, "rows": rows}
