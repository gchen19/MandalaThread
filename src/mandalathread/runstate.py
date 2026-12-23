"""What state is a LibreLane run directory in, and which steps are to blame?

This is the one place that decides *passed / failed checks / aborted / never
started*. Everything else (``diagnose``, ``classify``, ``report``, the iterate
loop, the OpenROAD handoff) asks here instead of guessing from file presence.

The facts it relies on, read from LibreLane 3.0.4 and unchanged in 3.0.19 and
3.1.0rc2:

* ``steps/step.py`` ``Step.start`` writes ``state_in.json`` before a step runs
  and ``state_out.json`` only when ``run()`` returns. **A checker that defers its
  error raises, so it has no ``state_out.json`` either**, although the flow
  carries on. A missing ``state_out.json`` alone therefore does not mean abort.
* ``flows/sequential.py`` saves ``final/`` after the last step, *then* raises the
  deferred errors, and logs ``Flow complete.`` only when there were none. So
  ``final/metrics.json`` means "ran to the end", not "passed".
* Step directories are ``<ordinal>-<slug>``; composite steps nest further step
  directories inside their own.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

PASSED = "passed"  # the flow completed and raised nothing
FAILED_CHECKS = "failed_checks"  # ran to the end; one or more checks failed
ABORTED = "aborted"  # a step stopped the flow
NOT_STARTED = "not_started"  # the directory exists but no step ever ran
NOT_A_RUN = "not_a_run"  # nothing here looks like a run

_STEP_DIR = re.compile(r"^(\d+)-")


def is_step_name(name: str) -> bool:
    return bool(_STEP_DIR.match(name))


def load_json(path: Path) -> dict[str, Any]:
    """A JSON object from ``path``, or ``{}`` if missing, broken or not a dict."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass(frozen=True)
class StepDir:
    """One numbered step directory of a run."""

    path: Path
    ordinal: int

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def started(self) -> bool:
        return (self.path / "state_in.json").exists()

    @property
    def finished(self) -> bool:
        return (self.path / "state_out.json").exists()

    @property
    def step_id(self) -> Optional[str]:
        """The LibreLane step id (``OpenROAD.CTS``), from the step's config."""
        meta = load_json(self.path / "config.json").get("meta")
        return meta.get("step") if isinstance(meta, dict) else None

    @property
    def is_checker(self) -> bool:
        return "-checker-" in self.name


@dataclass
class RunState:
    run_dir: Path
    status: str
    steps: list[StepDir] = field(default_factory=list)
    #: the step that stopped the flow (aborted runs only)
    aborted_step: Optional[StepDir] = None
    #: checkers that failed but let the flow carry on
    deferred_steps: list[StepDir] = field(default_factory=list)
    resolved: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return self.status in (FAILED_CHECKS, ABORTED, NOT_STARTED)

    @property
    def pdk(self) -> Optional[str]:
        return self.resolved.get("PDK")

    @property
    def librelane_version(self) -> Optional[str]:
        meta = self.resolved.get("meta")
        return meta.get("librelane_version") if isinstance(meta, dict) else None

    @property
    def last_finished_step(self) -> Optional[StepDir]:
        done = [s for s in self.steps if s.finished]
        return done[-1] if done else None

    @property
    def has_final(self) -> bool:
        """Whether ``final/`` holds the results of this run. In a run that was resumed and
        then stopped, it is left over from the time before."""
        return (self.status != ABORTED
                and (self.run_dir / "final" / "metrics.json").exists())

    def metrics(self) -> dict[str, Any]:
        """The most complete metrics there are: ``final/`` or, for a run that
        stopped early, the state the last finished step handed on."""
        final = load_json(self.run_dir / "final" / "metrics.json") if self.has_final else {}
        if final:
            return final
        for step in reversed(self.steps):
            if step.finished:
                m = load_json(step.path / "state_out.json").get("metrics")
                if isinstance(m, dict) and m:
                    return m
        return {}

    def views(self) -> dict[str, Any]:
        """Design views (``odb``, ``sdc``, ``nl``, ``def``, ``spef`` ...) as of the
        last finished step. Works for failed runs, which have no ``final/``."""
        step = self.last_finished_step
        if step is None:
            return {}
        state = load_json(step.path / "state_out.json")
        return {k: v for k, v in state.items() if k != "metrics" and v}


def step_dirs(run_dir: Path) -> list[StepDir]:
    """The numbered step directories, in execution order."""
    out = []
    try:
        entries = list(Path(run_dir).iterdir())
    except OSError:
        return []
    for p in entries:
        m = _STEP_DIR.match(p.name)
        if m and p.is_dir():
            out.append(StepDir(p, int(m.group(1))))
    return sorted(out, key=lambda s: (s.ordinal, s.name))


def flow_completed(run_dir: Path) -> Optional[bool]:
    """True if the last invocation logged ``Flow complete.``; None without a log.

    ``flow.log`` is appended to when a run is resumed, so an old success line only
    counts if no step was started after it.
    """
    try:
        text = (Path(run_dir) / "flow.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    done = text.rfind("Flow complete.")
    if done < 0:
        # An empty or truncated log is no evidence either way.
        return False if text.strip() else None
    return "Running '" not in text[done:]


def looks_like_run(path: Path) -> bool:
    path = Path(path)
    return path.is_dir() and (
        (path / "resolved.json").exists()
        or (path / "final" / "metrics.json").exists()
        or bool(step_dirs(path))
    )


def find_runs(base: str | Path) -> list[Path]:
    """Run directories at or below ``base``, oldest first.

    ``base`` may be a run directory, a ``runs`` directory, a design directory, or
    a project root. Names are not restricted: LibreLane defaults to ``RUN_<date>``
    but Tiny Tapeout uses ``runs/wokwi``.
    """
    base = Path(base)
    if looks_like_run(base):
        return [base]
    found: dict[Path, None] = {}
    for holder in (base, base / "runs", base / "librelane" / "runs"):
        if holder.is_dir():
            for p in holder.iterdir():
                # one that died before its first step is a run too, and may be the newest
                if p.is_dir() and inspect_run(p).status != NOT_A_RUN:
                    found[p] = None
    return sorted(found, key=lambda p: (run_mtime(p), p.name))


def run_mtime(run_dir: Path) -> float:
    """When the run last did something. Directory mtimes change when a report is
    written into an old run, so prefer LibreLane's own files."""
    for name in ("flow.log", "resolved.json"):
        try:
            return (run_dir / name).stat().st_mtime
        except OSError:
            continue
    try:
        return run_dir.stat().st_mtime
    except OSError:
        return 0.0


def inspect_run(run_dir: str | Path) -> RunState:
    """Classify a run directory. Never raises on partial or damaged input."""
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        return RunState(run_dir, NOT_A_RUN)
    steps = step_dirs(run_dir)
    resolved = load_json(run_dir / "resolved.json")
    has_final = (run_dir / "final" / "metrics.json").exists()

    if not steps and not has_final:
        # Tiny Tapeout creates runs/wokwi before it starts LibreLane, so an empty
        # directory there means "died before the first step", not "wrong path".
        # A folder of sign-off files copied out of a run has a resolved.json too, but
        # no log: it says nothing about how the run went.
        inside = list(run_dir.iterdir())
        empty = not inside
        started = (run_dir / "flow.log").exists() or (
            resolved and not any(p.is_dir() for p in inside))
        status = NOT_STARTED if started or (empty and run_dir.parent.name == "runs") \
            else NOT_A_RUN
        return RunState(run_dir, status, resolved=resolved)

    # A resumed run keeps the directory of the step that stopped it before and numbers
    # the new ones after it. Only the last attempt at a step counts.
    last = {_STEP_DIR.sub("", s.name): s for s in steps}
    unfinished = [s for s in steps if s.started and not s.finished
                  and last[_STEP_DIR.sub("", s.name)] is s]
    state = RunState(run_dir, PASSED, steps=steps, resolved=resolved)

    # Only a checker can fail and let the flow go on. After any other unfinished step
    # LibreLane saved nothing, so final/ is older than that step.
    if has_final and (not unfinished or unfinished[-1].is_checker or flow_completed(run_dir)):
        completed = flow_completed(run_dir)
        if completed:
            return state
        state.deferred_steps = unfinished
        if unfinished or completed is False:
            state.status = FAILED_CHECKS
        return state

    # No final/ of its own: the last unfinished step stopped the flow. Earlier unfinished
    # checkers had already deferred their errors by then.
    state.status = ABORTED
    if unfinished:
        state.aborted_step = unfinished[-1]
        state.deferred_steps = [s for s in unfinished[:-1] if s.is_checker]
    elif steps:
        # Every step finished but final/ was never saved (killed, or a partial copy).
        state.aborted_step = None
    return state
