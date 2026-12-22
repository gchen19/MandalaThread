"""Regression guard (roadmap P1c): never let an auto-applied fix make a *guarded*
metric worse.

The iterate loop applies a recipe and re-runs; :func:`check_regression` compares
the new run to the run *before* the fix. Guarded metrics are the ones a fix must
not regress: setup and hold slack, DRC and antenna violation counts, and LVS pass.
Area and utilisation are deliberate PPA levers the recipes move on purpose
(e.g. ``lower_core_util`` trades area for routability), so they are **not**
guarded. When a regression is found the loop reverts to the prior config and
escalates to judgment rather than continuing down a path that's getting worse.
"""

from __future__ import annotations

from .gates import worst_slack
from .models import RunMetrics

# Sub-noise WNS wobble shouldn't trip the guard (ps-scale STA jitter between runs).
WNS_REGRESSION_EPS_NS = 0.01


def _drc(m: RunMetrics) -> "int | None":
    """DRC count: prefer the authoritative signoff count, fall back to routing-stage."""
    c = m.signoff.drc_violation_count
    return c if c is not None else m.routing.drc_violations


def _slack(m: RunMetrics, kind: str) -> "float | None":
    """Worst slack at the corners LibreLane enforces."""
    v = worst_slack(m.raw, kind, m.provenance.config_snapshot) if m.raw else None
    if v is None and kind == "setup":
        v = m.timing.wns_ns
    return v


def check_regression(before: RunMetrics, after: RunMetrics) -> list[str]:
    """Return human-readable descriptions of every guarded metric that got worse.

    Empty list == no regression. ``None`` values are skipped (a metric that isn't
    reported in both runs can't be compared).
    """
    out: list[str] = []

    for kind, name in (("setup", "WNS"), ("hold", "hold slack")):
        bt, at = _slack(before, kind), _slack(after, kind)
        if bt is None or at is None:
            continue
        # Losing some of a positive margin is not a regression; going (further)
        # below zero is.
        if min(at, 0.0) < min(bt, 0.0) - WNS_REGRESSION_EPS_NS:
            out.append(f"{name} {bt:+.3f} → {at:+.3f} ns")

    bd, ad = _drc(before), _drc(after)
    if bd is not None and ad is not None and ad > bd:
        out.append(f"DRC {bd} → {ad}")

    ba, aa = before.routing.antenna_violations, after.routing.antenna_violations
    if ba is not None and aa is not None and aa > ba:
        out.append(f"antenna {ba} → {aa}")

    if before.signoff.lvs_pass is True and after.signoff.lvs_pass is False:
        out.append("LVS pass → fail")

    return out
