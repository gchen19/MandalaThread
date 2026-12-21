"""Typed model of a LibreLane run's metrics and signoff results (spec §4).

These are plain stdlib dataclasses so the core has no heavy dependencies and is
trivially serialisable. Every numeric field is ``Optional`` because not every
flow/step populates every metric — ``None`` means "not reported", which is
distinct from ``0``.

Population of these objects from the LibreLane structured surfaces (the
aggregated ``metrics.json`` / final ``State``) lives in :mod:`mandalathread.ingest`,
keeping this module a pure data definition.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:  # avoid an import cycle; LintWarning lives in lintwarn.py
    from .lintwarn import LintWarning


class OutcomeClass(str, Enum):
    """How a completed run should be routed by the iterate loop (spec §4)."""

    CLEAN = "clean"  # signoff clean + acceptance metrics met
    PATTERN_KNOWN = "pattern_known"  # a seeded fix-recipe matches
    NEEDS_JUDGMENT = "needs_judgment"  # ambiguous; escalate to the LLM
    FLOW_ERROR = "flow_error"  # the flow itself did not complete


class FlowErrorKind(str, Enum):
    """Why a flow *aborted* (no metrics produced) — distinct from a completed run
    with violations. Some kinds are recoverable by a config change + retry; the
    mapping lives in :mod:`mandalathread.patterns` (``FLOW_ERROR_RECIPES``)."""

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
class TimingPath:
    """One static-timing path from OpenROAD ``report_checks`` (arc O-4).

    The WNS/TNS *scalars* on :class:`Timing` say *how bad* timing is; a
    ``TimingPath`` says *where*: the launching ``startpoint`` and capturing
    ``endpoint``, the path ``slack_ns`` (negative == setup violation), the coarse
    ``path_type`` (``reg2reg`` / ``reg2out`` / ``in2reg`` / ``in2out`` / ``other``,
    derived from the start/end pin kinds), and ``stages`` — the data-path cell
    *instances* in path order (clock-tree buffers excluded). ``stages`` is what a
    *path-aware* fix targets: the worst path's own cells, not the whole design.

    Parsed by :mod:`mandalathread.timing_paths` from the committed ``.rpt`` text;
    never re-runs STA.
    """

    startpoint: str
    endpoint: str
    slack_ns: float
    path_type: str = "other"
    violated: bool = False  # slack < 0 (setup violation)
    stages: list[str] = field(default_factory=list)  # data-path cell instances, in order


@dataclass
class Timing:
    """Static-timing summary. Slacks in nanoseconds; negative == violation."""

    wns_ns: Optional[float] = None  # worst negative slack
    tns_ns: Optional[float] = None  # total negative slack
    setup_violations: Optional[int] = None
    hold_violations: Optional[int] = None
    clock_period_ns: Optional[float] = None
    clocks: list[str] = field(default_factory=list)
    # The setup-violating paths from ``report_checks`` (arc O-4), worst-slack-first.
    # Empty when timing is met (a clean run) or when no STA report was ingested.
    # Appended at the END of the struct so sibling arcs editing Timing don't collide.
    failing_paths: list[TimingPath] = field(default_factory=list)

    @property
    def setup_met(self) -> Optional[bool]:
        if self.wns_ns is None:
            return None
        return self.wns_ns >= 0

    @property
    def worst_path(self) -> Optional[TimingPath]:
        """The single worst (lowest-slack) failing path, if any were ingested."""
        return self.failing_paths[0] if self.failing_paths else None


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
    # Spatial congestion view (observability arc O-5). Ranked routing hotspots
    # parsed from the OpenROAD GRT-0096 congestion report; empty when the report
    # is clean (zero overflow everywhere) or absent. See :class:`CongestionHotspot`
    # and :mod:`mandalathread.spatial`.
    hotspots: list["CongestionHotspot"] = field(default_factory=list)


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
    # Per-step wall-time / peak RSS (observability arc O-8), parsed from each
    # LibreLane step's ``*.process_stats.json`` (:mod:`mandalathread.steptiming`).
    # ``per_step_runtime`` maps step-dir name -> wall-clock seconds;
    # ``per_step_peak_mem`` maps step-dir name -> peak resident memory in MiB.
    # Both empty for a run ingested without step-stats (the aggregated
    # metrics.json does not carry them). Appended at the END of the struct so
    # sibling arcs editing Provenance don't collide.
    per_step_runtime: dict[str, float] = field(default_factory=dict)
    per_step_peak_mem: dict[str, float] = field(default_factory=dict)

    @property
    def slowest_steps(self) -> list[tuple[str, float]]:
        """(step, runtime_s) pairs, slowest first — the pathological-step view."""
        return sorted(
            self.per_step_runtime.items(), key=lambda kv: kv[1], reverse=True
        )

    @property
    def slowest_step(self) -> Optional[tuple[str, float]]:
        """The single slowest step, if any per-step timing was ingested."""
        s = self.slowest_steps
        return s[0] if s else None

    @property
    def total_runtime_s(self) -> Optional[float]:
        """Summed wall-time across the steps that reported it (None if none did)."""
        if not self.per_step_runtime:
            return None
        return round(sum(self.per_step_runtime.values()), 3)

    @property
    def peak_mem_steps(self) -> list[tuple[str, float]]:
        """(step, peak_mib) pairs, hungriest first."""
        return sorted(
            self.per_step_peak_mem.items(), key=lambda kv: kv[1], reverse=True
        )


@dataclass
class CosimResult:
    """Golden-model co-simulation result for a DSP design (observability Arc O-3).

    A DSP testbench can pass/fail on a coarse tolerance and still hide a 1-LSB
    rounding or a wrong-decimation bug. Co-simulation diffs the RTL output stream
    against a numpy golden model **sample-by-sample** and records *where* it first
    diverged — localization is the point, not a binary verdict.

    ``first_divergence`` is the index of the first sample that differs beyond
    ``tolerance`` (``None`` when the streams match). ``max_abs_error`` is the worst
    per-sample magnitude seen. A length mismatch (e.g. a wrong decimation factor
    emits the wrong number of samples) is itself a divergence at the first
    out-of-range index and is flagged in ``length_mismatch``.
    """

    matched: bool = False
    n_samples: int = 0  # samples compared (min of the two stream lengths)
    tolerance: int = 0  # allowed |rtl - model| per sample (0 == bit-exact)
    first_divergence: Optional[int] = None  # index of first diverging sample
    rtl_value: Optional[int] = None  # RTL value at first divergence
    model_value: Optional[int] = None  # golden-model value at first divergence
    error_at_divergence: Optional[int] = None  # rtl - model at first divergence
    max_abs_error: int = 0
    length_mismatch: Optional[tuple[int, int]] = None  # (rtl_len, model_len) if unequal
    label: str = ""  # human tag for the report card (e.g. "pdm_cic")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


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
    # a captured yosys netlist (:mod:`mandalathread.cdc`).
    cdc: list[CdcFinding] = field(default_factory=list)
    # The raw aggregated metrics dict, kept verbatim for traceability and for
    # any key we do not yet model.
    raw: dict[str, Any] = field(default_factory=dict)
    # Structured synth/lint warnings (observability arc O-1). Empty for a run
    # ingested without a lint pass; populated by parsing a captured yosys /
    # verilator log (:mod:`mandalathread.lintwarn`). Kept last so sibling arcs can
    # append their own fields without colliding. Imported lazily inside the
    # default factory to avoid an import cycle at module load.
    lint: "list[LintWarning]" = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def signoff_clean(self) -> Optional[bool]:
        return self.signoff.clean


# ---------------------------------------------------------------------------
# Observability arc O-5 — spatial congestion / DRC localization.
# Appended at the end of the module (the Routing field above forward-references
# CongestionHotspot) to keep the diff additive and easy to rebase.
# ---------------------------------------------------------------------------
@dataclass
class CongestionHotspot:
    """A routing-congestion hotspot parsed from the OpenROAD GRT-0096 report.

    The committed congestion reports (``tests/fixtures/signoff/*/congestion.rpt``,
    captured from real LibreLane 3.0.4 / sky130A runs in Arc O-0) are the GRT
    *layer-summary* table — there is no per-(x,y) tile grid in that surface, so
    the coarse "region" we can honestly localize to is the **routing layer**
    (``li1``/``met1``..``met5``). On a dense standard-cell block the local metal
    layers (``met1``/``met2``) saturate first, so a met1/met2 hotspot *is* the
    spatial signature of a packed, wiring-dense region (e.g. the dense MAC array
    in ``congestion_demo``). ``overflow`` is the layer's *total* GRT overflow
    (the "Total Overflow" column); ``usage_pct`` is the layer's routing-resource
    usage. Hotspots are ranked by ``overflow`` (ties broken by ``usage_pct``).
    """

    region: str  # the routing layer the congestion concentrates on, e.g. "met2"
    overflow: int = 0  # total GRT overflow on this layer (the localization signal)
    max_h: int = 0  # max horizontal overflow on the layer
    max_v: int = 0  # max vertical overflow on the layer
    usage_pct: Optional[float] = None  # routing-resource usage on the layer, 0-100
    demand: Optional[int] = None  # routed demand on the layer
    resource: Optional[int] = None  # available routing resource on the layer


@dataclass
class DrcCluster:
    """A spatial+rule cluster of signoff DRC violations (observability arc O-5).

    ``Signoff.violations`` already carries ``rule``/``location``/``source`` per
    record; clustering aggregates them by ``(rule, region)`` so "42 DRC
    violations" becomes the actionable "38 of 42 are the same ``met1`` spacing
    rule clustered in region R". ``region`` is a coarse spatial bucket derived
    from each violation's ``location`` (a grid cell over the die when
    ``(x, y)`` coordinates are present, else the raw location token / ``"—"``).
    Clusters are ranked by ``count`` descending.
    """

    rule: str
    region: str
    count: int = 0
    kind: str = "drc"  # carried from the source violations ("drc"|"lvs"|"antenna")
    source: Optional[str] = None  # "magic" | "klayout" | "netgen" when uniform
