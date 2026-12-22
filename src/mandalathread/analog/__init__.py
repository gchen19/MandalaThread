"""Experimental helpers for analog design: sizing against a specification with ngspice,
corner runs, Netgen LVS and S-parameter figures.

They assist a designer. Nothing here draws analog layout (docs/decisions.md, D-011 and
D-019), and the digital flow does not depend on it.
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
