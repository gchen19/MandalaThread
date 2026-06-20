"""Typed model of a LibreLane run's metrics and signoff results (spec §4).

These are plain stdlib dataclasses so the core has no heavy dependencies and is
trivially serialisable. Every numeric field is ``Optional`` because not every
flow/step populates every metric — ``None`` means "not reported", which is
distinct from ``0``.

Population of these objects from the LibreLane structured surfaces (the
aggregated ``metrics.json`` / final ``State``) lives in :mod:`tapewright.ingest`,
keeping this module a pure data definition.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Optional


class OutcomeClass(str, Enum):
    """How a completed run should be routed by the iterate loop (spec §4)."""

    CLEAN = "clean"  # signoff clean + acceptance metrics met
    PATTERN_KNOWN = "pattern_known"  # a seeded fix-recipe matches
    NEEDS_JUDGMENT = "needs_judgment"  # ambiguous; escalate to the LLM
    FLOW_ERROR = "flow_error"  # the flow itself did not complete


class FlowErrorKind(str, Enum):
    """Why a flow *aborted* (no metrics produced) — distinct from a completed run
    with violations. Some kinds are recoverable by a config change + retry; the
    mapping lives in :mod:`tapewright.patterns` (``FLOW_ERROR_RECIPES``)."""

    PLACEMENT_OVERFLOW = "placement_overflow"  # cells exceed the core area (GPL/DPL abort)
    ROUTE_CONGESTION = "route_congestion"  # global/detailed routing couldn't converge
    OOM = "oom"  # out of memory / killed
    TOOL_CRASH = "tool_crash"  # segfault / unhandled exception in an engine
    UNKNOWN = "unknown"  # flow failed but the cause wasn't recognised


@dataclass
class FlowError:
    """A typed classification of a flow abort, parsed from the run's ``error.log``."""

    kind: FlowErrorKind = FlowErrorKind.UNKNOWN
    step: Optional[str] = None  # the step dir that aborted, best-effort
    detail: str = ""  # the matched error line (for the report/log)


@dataclass
class Timing:
    """Static-timing summary. Slacks in nanoseconds; negative == violation."""

    wns_ns: Optional[float] = None  # worst negative slack
    tns_ns: Optional[float] = None  # total negative slack
    setup_violations: Optional[int] = None
    hold_violations: Optional[int] = None
    clock_period_ns: Optional[float] = None
    clocks: list[str] = field(default_factory=list)

    @property
    def setup_met(self) -> Optional[bool]:
        if self.wns_ns is None:
            return None
        return self.wns_ns >= 0


@dataclass
class Area:
    die_area_um2: Optional[float] = None
    core_area_um2: Optional[float] = None
    cell_area_um2: Optional[float] = None
    utilization_pct: Optional[float] = None  # placement utilisation, 0-100
    instance_count: Optional[int] = None
    # Hard-macro accounting (order 09): a macro-bearing run reports how many
    # macros it places and their total area, so tile-fit can be honest about a
    # die dominated by a macro. Both None/0 for a standard-cell-only run.
    macro_count: Optional[int] = None
    macro_area_um2: Optional[float] = None


@dataclass
class Routing:
    wirelength_um: Optional[float] = None
    drc_violations: Optional[int] = None  # routing-stage DRC (not final signoff)
    antenna_violations: Optional[int] = None
    congestion_pct: Optional[float] = None  # overflow/congestion summary if available


@dataclass
class Violation:
    """A single signoff violation record (DRC rule hit, LVS mismatch, ...)."""

    kind: str  # "drc" | "lvs" | "antenna"
    rule: Optional[str] = None
    count: int = 1
    location: Optional[str] = None  # e.g. "(x, y)" or a cell/net name
    source: Optional[str] = None  # "magic" | "klayout" | "netgen"


@dataclass
class Signoff:
    drc_pass: Optional[bool] = None
    lvs_pass: Optional[bool] = None
    antenna_pass: Optional[bool] = None
    drc_violation_count: Optional[int] = None
    lvs_error_count: Optional[int] = None
    violations: list[Violation] = field(default_factory=list)

    @property
    def clean(self) -> Optional[bool]:
        """True only if every known check explicitly passed."""
        checks = [self.drc_pass, self.lvs_pass, self.antenna_pass]
        if any(c is None for c in checks):
            return None
        return all(checks)


@dataclass
class CdcFinding:
    """A clock-domain-crossing / reset-init lint finding (observability arc O-6).

    Two finding classes share this record, distinguished by ``kind``:

    * ``"cdc"`` — a signal launched in ``src_clock`` is captured in ``dst_clock``
      with ``synchronizer_present=False`` (no 2-FF synchronizer), the classic
      metastability bug. ``signal`` names the destination capture register.
    * ``"reset_init"`` — an X-propagation surface: ``signal`` is a state register
      with **no reset path**, so it powers up as X and any logic that reads it
      before it is deterministically written is reset-init-dependent. For this
      kind ``src_clock``/``dst_clock`` are the register's clock and
      ``synchronizer_present`` is ``None`` (not applicable).

    These are *structural* findings, derived from a captured yosys netlist (the
    generic-FF JSON, not techmapped) rather than scraped from free-text logs —
    same "structured surfaces over log-scraping" discipline as the rest of the
    model. Localization (the named signal + clocks) is part of the finding.
    """

    kind: str = "cdc"  # "cdc" | "reset_init"
    signal: str = ""  # the destination capture reg (cdc) / uninit reg (reset_init)
    src_clock: Optional[str] = None
    dst_clock: Optional[str] = None
    synchronizer_present: Optional[bool] = None  # None for reset_init findings
    detail: str = ""  # human-readable one-liner for the report/log


@dataclass
class Power:
    total_w: Optional[float] = None
    internal_w: Optional[float] = None
    switching_w: Optional[float] = None
    leakage_w: Optional[float] = None


@dataclass
class Provenance:
    pdk: Optional[str] = None
    flow: Optional[str] = None
    librelane_version: Optional[str] = None
    run_dir: Optional[str] = None
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    per_step_status: dict[str, str] = field(default_factory=dict)


@dataclass
class RunMetrics:
    """The full typed view of one run, assembled from the structured surfaces."""

    timing: Timing = field(default_factory=Timing)
    area: Area = field(default_factory=Area)
    routing: Routing = field(default_factory=Routing)
    signoff: Signoff = field(default_factory=Signoff)
    power: Power = field(default_factory=Power)
    provenance: Provenance = field(default_factory=Provenance)
    # CDC / reset-domain / X-prop lint findings (observability arc O-6). Empty
    # for a single-clock, fully-reset design; populated by a structural pass over
    # a captured yosys netlist (:mod:`tapewright.cdc`).
    cdc: list[CdcFinding] = field(default_factory=list)
    # The raw aggregated metrics dict, kept verbatim for traceability and for
    # any key we do not yet model.
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def signoff_clean(self) -> Optional[bool]:
        return self.signoff.clean
