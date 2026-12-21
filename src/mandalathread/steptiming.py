"""Per-step runtime / peak-memory ingestion (observability arc O-8).

LibreLane writes a ``<step-dir>/<step>.process_stats.json`` next to every step it
runs — a *structured* surface (no log-scraping) carrying that step's wall-clock
``time.runtime`` and ``peak_resources.memory_rss``. The aggregated
``final/metrics.json`` does **not** carry per-step timing, so this is the only
honest source for "which step was pathologically slow" — often the first symptom
of a bad config that no PPA metric reveals.

This module parses those files into plain ``{step: seconds}`` /
``{step: MiB}`` maps for :class:`~mandalathread.models.Provenance`; the slowest-step
ranking lives on the model so the report card and ``mandalathread why`` share it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

# ``HH:MM:SS.mmm`` (LibreLane's process_stats ``time.runtime`` format).
_RUNTIME_RE = re.compile(r"^(\d+):(\d{2}):(\d{2}(?:\.\d+)?)$")
# ``200MiB`` / ``1.5GiB`` / ``512KiB`` etc. (``peak_resources.memory_rss``).
_MEM_RE = re.compile(r"^([\d.]+)\s*([KMGT]?i?B)$", re.IGNORECASE)
_MEM_UNIT_MIB = {
    "b": 1.0 / (1024 * 1024),
    "kib": 1.0 / 1024,
    "kb": 1.0 / 1024,
    "mib": 1.0,
    "mb": 1.0,
    "gib": 1024.0,
    "gb": 1024.0,
    "tib": 1024.0 * 1024,
    "tb": 1024.0 * 1024,
}


def parse_runtime(value: str) -> Optional[float]:
    """``"00:01:06.441"`` → seconds (float). None on an unparseable value."""
    if not isinstance(value, str):
        return None
    m = _RUNTIME_RE.match(value.strip())
    if m is None:
        return None
    h, mins, secs = m.groups()
    return int(h) * 3600 + int(mins) * 60 + float(secs)


def parse_memory_mib(value: str) -> Optional[float]:
    """``"537MiB"`` → MiB (float). None on an unparseable value."""
    if not isinstance(value, str):
        return None
    m = _MEM_RE.match(value.strip())
    if m is None:
        return None
    amount, unit = m.groups()
    factor = _MEM_UNIT_MIB.get(unit.lower())
    if factor is None:
        return None
    return round(float(amount) * factor, 3)


def _step_name(step_dir: Path) -> str:
    """The step's directory name (e.g. ``35-openroad-cts``) is the stable label."""
    return step_dir.name


def parse_process_stats(path: str | Path) -> tuple[Optional[float], Optional[float]]:
    """Parse one ``*.process_stats.json`` → (runtime_seconds, peak_mem_mib)."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return (None, None)
    runtime = parse_runtime((data.get("time") or {}).get("runtime", ""))
    peak = parse_memory_mib((data.get("peak_resources") or {}).get("memory_rss", ""))
    return (runtime, peak)


def step_timings_from_run(
    run_dir: str | Path,
) -> tuple[dict[str, float], dict[str, float]]:
    """Walk a run dir's step subdirs → ({step: runtime_s}, {step: peak_mem_mib}).

    Each numbered step dir (``NN-<engine>-<step>``) may hold one
    ``<step>.process_stats.json``. A step with no stats file (or an unparseable
    one) is simply absent from the maps — ``None`` would be indistinguishable from
    a real zero, and "absent" is the honest state. Maps are ordered by step number
    so the trail reads in flow order.
    """
    run_dir = Path(run_dir)
    runtimes: dict[str, float] = {}
    peaks: dict[str, float] = {}
    if not run_dir.is_dir():
        return (runtimes, peaks)
    step_dirs = sorted(
        p for p in run_dir.iterdir() if p.is_dir() and p.name[:2].isdigit()
    )
    for step_dir in step_dirs:
        stats = sorted(step_dir.glob("*.process_stats.json"))
        if not stats:
            continue
        runtime, peak = parse_process_stats(stats[0])
        name = _step_name(step_dir)
        if runtime is not None:
            runtimes[name] = round(runtime, 3)
        if peak is not None:
            peaks[name] = peak
    return (runtimes, peaks)


def slowest_steps(
    runtimes: dict[str, float], top_n: int = 5
) -> list[tuple[str, float]]:
    """The ``top_n`` (step, runtime_s) pairs, slowest first."""
    return sorted(runtimes.items(), key=lambda kv: kv[1], reverse=True)[:top_n]


def peak_mem_steps(
    peaks: dict[str, float], top_n: int = 5
) -> list[tuple[str, float]]:
    """The ``top_n`` (step, peak_mib) pairs, hungriest first."""
    return sorted(peaks.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
