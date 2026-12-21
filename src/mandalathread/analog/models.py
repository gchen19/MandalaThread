"""Typed analog models (A-track A1, D-011).

The analog analogue of :mod:`mandalathread.models`: a typed view of one SPICE run, plus a
typed *spec* (the targets a design must meet). The analog signoff oracle is "every spec
target met" — the analog analogue of :attr:`Signoff.clean`. Metrics are the ones an analog
sizing loop cares about (gain / UGBW / phase-margin / noise / offset / PSRR / THD / power);
nothing here is PDK-specific (that lives in the netlist + the per-recipe ``validated_pdks``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class Direction(str, Enum):
    """Which way a spec target is satisfied."""

    MIN = "min"  # measured >= limit  (gain, UGBW, phase margin, PSRR …)
    MAX = "max"  # measured <= limit  (power, offset, THD, input-referred noise …)
    RANGE = "range"  # lo <= measured <= hi


@dataclass(frozen=True)
class AnalogMeasurement:
    """One scalar extracted from a SPICE analysis (e.g. a ``.measure`` result)."""

    name: str
    value: float
    unit: str = ""


@dataclass(frozen=True)
class MetricSpec:
    """One target in an analog spec — defines what "clean" means for a metric."""

    name: str
    direction: Direction
    limit: Optional[float] = None  # MIN/MAX bound
    lo: Optional[float] = None  # RANGE lower
    hi: Optional[float] = None  # RANGE upper
    unit: str = ""

    def satisfied_by(self, value: float) -> bool:
        if self.direction is Direction.MIN:
            return self.limit is not None and value >= self.limit
        if self.direction is Direction.MAX:
            return self.limit is not None and value <= self.limit
        return (self.lo is None or value >= self.lo) and (
            self.hi is None or value <= self.hi
        )


@dataclass
class AnalogSpec:
    """A named set of metric targets (e.g. a Miller-OTA spec)."""

    name: str
    metrics: dict[str, MetricSpec] = field(default_factory=dict)

    def evaluate(self, measurements: dict[str, AnalogMeasurement]) -> dict[str, bool]:
        """Per-metric pass/fail; a metric with no measurement fails (can't confirm)."""
        checks: dict[str, bool] = {}
        for key, spec in self.metrics.items():
            m = measurements.get(key)
            checks[key] = bool(m is not None and spec.satisfied_by(m.value))
        return checks


@dataclass
class AnalogProvenance:
    """Where an analog result came from — the analog analogue of :class:`Provenance`."""

    pdk: Optional[str] = None
    simulator: Optional[str] = None  # e.g. "ngspice-45"
    corner: Optional[str] = None  # e.g. "tt", "ss", "ff", "tt_mc[3]"
    analysis: Optional[str] = None  # "ac" | "tran" | "dc" | "noise"
    netlist: Optional[str] = None
    # Device sizes / params that produced this result (the sizing-loop knobs).
    config_snapshot: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnalogResult:
    """Typed view of one analog run — the analog analogue of :class:`RunMetrics`."""

    measurements: dict[str, AnalogMeasurement] = field(default_factory=dict)
    spec: Optional[AnalogSpec] = None
    provenance: AnalogProvenance = field(default_factory=AnalogProvenance)
    raw: str = ""  # captured simulator stdout, kept verbatim for traceability

    @property
    def checks(self) -> dict[str, bool]:
        return self.spec.evaluate(self.measurements) if self.spec else {}

    @property
    def clean(self) -> Optional[bool]:
        """True iff every spec target is met. None when no spec is attached."""
        c = self.checks
        return all(c.values()) if c else None

    @property
    def failures(self) -> list[str]:
        """Metric keys that missed their target (empty when clean / no spec)."""
        return [k for k, ok in self.checks.items() if not ok]

    def to_dict(self) -> dict[str, Any]:
        return {
            "measurements": {
                k: {"value": m.value, "unit": m.unit}
                for k, m in self.measurements.items()
            },
            "spec": self.spec.name if self.spec else None,
            "provenance": {
                "pdk": self.provenance.pdk,
                "simulator": self.provenance.simulator,
                "corner": self.provenance.corner,
                "analysis": self.provenance.analysis,
                "netlist": self.provenance.netlist,
                "config_snapshot": self.provenance.config_snapshot,
            },
            "checks": self.checks,
            "clean": self.clean,
        }


def worst_case(results: list[AnalogResult]) -> dict[str, bool]:
    """Across-corner signoff: a metric passes only if it passes in **every** corner.

    The analog analogue of taking the worst PVT corner in the digital flow — corner /
    Monte-Carlo fan-out (A1) reduces to this AND over per-corner ``checks``.
    """
    agg: dict[str, bool] = {}
    for r in results:
        for k, ok in r.checks.items():
            agg[k] = ok if k not in agg else (agg[k] and ok)
    return agg
