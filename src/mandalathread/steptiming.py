"""How long each step of a run took, and how much memory it used.

LibreLane writes the wall time of a step to ``runtime.txt`` in its directory, and the
statistics of each program the step started to ``*.process_stats.json``, one per corner
or sub-step in directories below it. ``final/metrics.json`` has none of this.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .runstate import step_dirs

# ``HH:MM:SS.mmm`` (LibreLane's process_stats ``time.runtime`` format).
_RUNTIME_RE = re.compile(r"^(\d+):(\d{2}):(\d{2}(?:\.\d+)?)$")
# ``200MiB`` / ``1.5GiB`` / ``512KiB`` etc. (``peak_resources.memory_rss``).
_MEM_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([KMGT]?i?B)$", re.IGNORECASE)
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


def parse_process_stats(path: str | Path) -> tuple[Optional[float], Optional[float]]:
    """Parse one ``*.process_stats.json`` → (runtime_seconds, peak_mem_mib)."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return (None, None)

    def value(section: str, key: str) -> str:
        part = data.get(section) if isinstance(data, dict) else None
        return part.get(key, "") if isinstance(part, dict) else ""

    return (parse_runtime(value("time", "runtime")),
            parse_memory_mib(value("peak_resources", "memory_rss")))


def step_timings_from_run(
    run_dir: str | Path,
) -> tuple[dict[str, float], dict[str, float]]:
    """({step: seconds}, {step: MiB}) of a run, in the order of the steps.

    The time is the wall time of the step. Without ``runtime.txt`` it is the sum over the
    programs of the step, or absent if there are several corners, because those run at the
    same time. The memory is that of the largest single program. A step without a readable
    figure is absent.
    """
    runtimes: dict[str, float] = {}
    peaks: dict[str, float] = {}
    for step in step_dirs(Path(run_dir)):
        own = [parse_process_stats(p) for p in step.path.glob("*.process_stats.json")]
        every = [parse_process_stats(p) for p in step.path.rglob("*.process_stats.json")]
        try:
            runtime = parse_runtime((step.path / "runtime.txt").read_text())
        except (OSError, UnicodeDecodeError):
            runtime = None
        if runtime is None and own and len(own) == len(every):
            times = [t for t, _ in own if t is not None]
            runtime = sum(times) if times else None
        if runtime is not None:
            runtimes[step.name] = round(runtime, 3)
        memory = [m for _, m in every if m is not None]
        if memory:
            peaks[step.name] = max(memory)
    return runtimes, peaks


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
