"""Analog / mixed-signal assist track (A-track, D-011 — Accepted 2026-06-21).

The opt-in analog extension: orchestrate open SPICE simulation (ngspice/Xyce) with the
same *structured-data + closed-loop + judgment* discipline MandalaThread applies to the
digital LibreLane flow. This package is the **A1 scaffold** — the analog analogue of the
digital `models`/`ingest`/`flow`/`patterns` quartet:

  * :mod:`mandalathread.analog.models` — typed analog spec/result models.
  * :mod:`mandalathread.analog.ingest` — ngspice ``meas``/raw output -> typed result
    (promotes the A0 spike's parser, ``spikes/analog-a0/parse_measure.py``).
  * :mod:`mandalathread.analog.flow`   — a headless SPICE runner -> typed result.
  * :mod:`mandalathread.analog.sizing` — sizing-recipe structure + the per-PDK honesty hook.

Boundaries (D-011): assist-only — MandalaThread never auto-lays-out or auto-closes analog.
Layout automation (A4) and RF/EM (A5) stay sandboxed research, out of this package.
"""

from .corners import make_corner_run_fn, run_corners, worst_case_result
from .loop import SizingRun, SizingStep, size_analog, spec_regressions
from .lvs import LvsResult, NetgenLvsRunner, parse_netgen
from .optimize import (
    AnalogOptimizeResult,
    AnalogPoint,
    optimize_analog,
    pareto_front,
    sweep_params,
)
from .models import (
    AnalogMeasurement,
    AnalogProvenance,
    AnalogResult,
    AnalogSpec,
    Direction,
    MetricSpec,
)
from .rf import (
    EmRunner,
    Network,
    RFResult,
    inductor_metrics,
    ingest_touchstone,
    parse_touchstone,
    two_port_metrics,
)

__all__ = [
    "AnalogMeasurement",
    "AnalogProvenance",
    "AnalogResult",
    "AnalogSpec",
    "Direction",
    "MetricSpec",
    "SizingRun",
    "SizingStep",
    "size_analog",
    "spec_regressions",
    "make_corner_run_fn",
    "run_corners",
    "worst_case_result",
    "AnalogOptimizeResult",
    "AnalogPoint",
    "optimize_analog",
    "pareto_front",
    "sweep_params",
    "LvsResult",
    "NetgenLvsRunner",
    "parse_netgen",
    "EmRunner",
    "Network",
    "RFResult",
    "inductor_metrics",
    "ingest_touchstone",
    "parse_touchstone",
    "two_port_metrics",
]
