"""Persistent run history (roadmap P1c).

Append one JSON record per flow run under the design dir
(``.tapewright/history.jsonl``) so the loop can diff across runs and explain
trends without re-running. Append-only and greppable — no DB dependency — and it
lives outside ``runs/`` so it survives run-dir cleanup.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from . import ingest
from .models import RunMetrics

HISTORY_REL = ".tapewright/history.jsonl"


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
        "signoff_clean": m.signoff.clean,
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
