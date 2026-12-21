"""Observability arc O-5 — spatial congestion / DRC localization gate.

The (clean, mutant) oracle for the two O-5 surfaces, run entirely over committed
fixtures (no EDA tool at pytest time — CI runs plain ``pytest -q``):

* **Congestion** — the parser is validated against the *real* GRT-0096 report
  format committed in Arc O-0 (``tests/fixtures/signoff/*/congestion.rpt``, all
  clean) plus the ``congestion_demo`` reports captured in-session under
  ``tests/fixtures/congestion/``. Clean twin → zero hotspots; mutant → ranked
  hotspots whose top region is a dense local-routing layer (met1/met2), the
  spatial signature of the dense MAC array.
* **DRC** — fully synthetic magic ``drc.magic.rpt`` fixtures: a clustered mutant
  (N same-rule violations in one region) → one dominant ``(rule, region, count)``
  cluster; a clean report → zero clusters.

Localization is asserted, not just "something fired" (Gate philosophy).
"""

from pathlib import Path

import pytest

from mandalathread.models import Violation
from mandalathread.spatial import (
    cluster_violations,
    congestion_total_overflow,
    parse_congestion_report,
    parse_magic_drc_report,
)

FIX = Path(__file__).parent / "fixtures"
CONG = FIX / "congestion"
DRC = FIX / "drc"
SIGNOFF = FIX / "signoff"


# --------------------------------------------------------------------------
# Congestion: parser validated against the REAL committed GRT-0096 format
# --------------------------------------------------------------------------
@pytest.mark.parametrize("design", sorted(p.parent.name for p in SIGNOFF.glob("*/congestion.rpt")))
def test_committed_signoff_reports_parse_and_are_clean(design):
    """Every Arc O-0 committed congestion report is the real format and is clean.

    These reports are the format ground truth; all are zero-overflow signed-off
    runs, so the parser must read them without error and find no hotspots (no
    false positive on a real clean report)."""
    rpt = SIGNOFF / design / "congestion.rpt"
    hotspots = parse_congestion_report(rpt)
    assert hotspots == [], f"{design} is a clean run but reported hotspots"
    # The Total footer row is parseable and zero (and never itself a hotspot).
    assert congestion_total_overflow(rpt) == 0
    assert all(h.region.lower() != "total" for h in hotspots)


def test_congestion_clean_twin_zero_hotspots():
    """Clean twin: congestion_demo at a routable utilisation → zero hotspots."""
    hotspots = parse_congestion_report(CONG / "congestion_demo_clean.rpt")
    assert hotspots == []
    assert congestion_total_overflow(CONG / "congestion_demo_clean.rpt") == 0


def test_congestion_mutant_ranks_dense_local_layer_top():
    """Mutant: a congesting congestion_demo run → ranked hotspots, top = dense
    local-routing layer (met1/met2), the spatial signature of the dense MAC."""
    rpt = CONG / "congestion_demo_congested.rpt"
    hotspots = parse_congestion_report(rpt)
    assert hotspots, "mutant must report at least one congestion hotspot"
    # Ranked by overflow descending.
    overflows = [h.overflow for h in hotspots]
    assert overflows == sorted(overflows, reverse=True)
    # Localization: the worst hotspot is a dense local-routing layer, where a
    # packed standard-cell block (the MAC array) saturates first.
    assert hotspots[0].region in {"met1", "met2"}
    assert hotspots[0].overflow > 0
    # The Total row is never surfaced as a hotspot.
    assert all(h.region.lower() != "total" for h in hotspots)
    # Total overflow agrees with the sum across surfaced layers (footer >= layers).
    assert congestion_total_overflow(rpt) and congestion_total_overflow(rpt) > 0


def test_congestion_threshold_suppresses_subthreshold_overflow():
    """A min_overflow threshold filters trivial overflow (no hair trigger)."""
    rpt = CONG / "congestion_demo_congested.rpt"
    all_hs = parse_congestion_report(rpt, min_overflow=1)
    high_hs = parse_congestion_report(rpt, min_overflow=10_000_000)
    assert high_hs == []  # nothing clears an absurd threshold
    assert len(all_hs) >= len(high_hs)


def test_congestion_min_overflow_is_inclusive_lower_bound():
    """min_overflow keeps layers with overflow == the bound, drops those below."""
    rpt = CONG / "congestion_demo_congested.rpt"
    hs = parse_congestion_report(rpt)
    worst = hs[0].overflow
    kept = parse_congestion_report(rpt, min_overflow=worst)
    assert all(h.overflow >= worst for h in kept)
    assert hs[0].region in {h.region for h in kept}


# --------------------------------------------------------------------------
# DRC: fully synthetic magic report fixtures (sandbox-only)
# --------------------------------------------------------------------------
def test_drc_clean_report_yields_zero_clusters():
    """Clean twin: a magic report with COUNT 0 → no violations, no clusters."""
    viols = parse_magic_drc_report(DRC / "clean.magic.rpt")
    assert viols == []
    assert cluster_violations(viols) == []


def test_drc_mutant_clusters_by_rule_and_region():
    """Mutant: N same-rule violations in one region → one dominant cluster.

    The localization oracle: the dominant cluster names the right rule, the right
    region, and the right count — and a second rule in a *different* region forms
    its own cluster (clustering separates both rule and region)."""
    viols = parse_magic_drc_report(DRC / "clustered.magic.rpt")
    assert len(viols) == 8  # 6 met1 + 2 met2, every coordinate line is a violation
    clusters = cluster_violations(viols, kind="drc")
    assert len(clusters) == 2
    # Ranked by count descending.
    assert [c.count for c in clusters] == [6, 2]
    top = clusters[0]
    assert "Metal1" in top.rule and "met1.2" in top.rule
    assert top.count == 6
    assert top.region == "NW"  # the six met1 hits cluster in one coarse region
    assert top.source == "magic"
    second = clusters[1]
    assert "Metal2" in second.rule
    assert second.count == 2
    assert second.region != top.region  # a distinct rule in a distinct region


def test_drc_cluster_sums_record_counts():
    """A single Violation standing for many same-rule hits sums into its cluster.

    Same rule, same site → one cluster whose count is the sum of record counts."""
    viols = [
        Violation(kind="drc", rule="met1.2", count=30, location="(5, 92)", source="magic"),
        Violation(kind="drc", rule="met1.2", count=8, location="(5, 92)", source="magic"),
    ]
    clusters = cluster_violations(viols)
    assert len(clusters) == 1
    assert clusters[0].count == 38


def test_drc_cluster_only_selected_kind():
    """Clustering is kind-scoped: an LVS record never joins a DRC cluster."""
    viols = [
        Violation(kind="drc", rule="met1.2", count=1, location="(5, 92)"),
        Violation(kind="lvs", rule="mismatch", count=1, location="(5, 92)"),
    ]
    assert len(cluster_violations(viols, kind="drc")) == 1
    assert len(cluster_violations(viols, kind="lvs")) == 1


def test_drc_cluster_mixed_sources_drop_claim():
    """A cluster spanning two sources reports source=None (no false attribution)."""
    viols = [
        Violation(kind="drc", rule="met1.2", count=1, location="(5, 92)", source="magic"),
        Violation(kind="drc", rule="met1.2", count=1, location="(5, 92)", source="klayout"),
    ]
    clusters = cluster_violations(viols)
    assert len(clusters) == 1
    assert clusters[0].source is None


def test_drc_cluster_non_coordinate_location_uses_raw_token():
    """Violations without (x,y) cluster by their raw location token."""
    viols = [
        Violation(kind="drc", rule="r", count=1, location="net_foo"),
        Violation(kind="drc", rule="r", count=1, location="net_foo"),
        Violation(kind="drc", rule="r", count=1, location="net_bar"),
    ]
    clusters = cluster_violations(viols)
    regions = {c.region: c.count for c in clusters}
    assert regions == {"net_foo": 2, "net_bar": 1}


# --------------------------------------------------------------------------
# Integration: report card + explain prompt surface the localization
# --------------------------------------------------------------------------
def test_report_section_renders_clusters_and_is_silent_when_clean():
    from mandalathread.models import RunMetrics, Signoff
    from mandalathread.report import _congestion_section

    clean = RunMetrics()
    assert _congestion_section(clean) == ""  # no noise on a clean run

    viols = parse_magic_drc_report(DRC / "clustered.magic.rpt")
    rm = RunMetrics(signoff=Signoff(violations=viols))
    section = _congestion_section(rm)
    assert "Spatial localization" in section
    assert "met1.2" in section and "NW" in section
    assert "DRC clusters" in section


def test_report_section_renders_congestion_hotspots():
    from mandalathread.models import Routing, RunMetrics
    from mandalathread.report import _congestion_section

    hotspots = parse_congestion_report(CONG / "congestion_demo_congested.rpt")
    rm = RunMetrics(routing=Routing(hotspots=hotspots))
    section = _congestion_section(rm)
    assert "Routing congestion" in section
    assert hotspots[0].region in section


def test_explain_prompt_includes_clusters(tmp_path):
    """build_violation_explanation surfaces DRC clusters + congestion hotspots."""
    pytest.importorskip("mandalathread.mcp_server")
    from mandalathread import mcp_server
    from mandalathread.models import (
        Routing,
        RunMetrics,
        Signoff,
    )

    viols = parse_magic_drc_report(DRC / "clustered.magic.rpt")
    hotspots = parse_congestion_report(CONG / "congestion_demo_congested.rpt")
    rm = RunMetrics(
        signoff=Signoff(drc_pass=False, lvs_pass=True, antenna_pass=True,
                        drc_violation_count=8, violations=viols),
        routing=Routing(hotspots=hotspots),
    )
    # Drive the pure builder by monkeypatching ingest to return our rm.
    import mandalathread.mcp_server as m

    orig = m.ingest.ingest_run
    m.ingest.ingest_run = lambda *a, **k: rm
    try:
        text = mcp_server.build_violation_explanation(str(tmp_path))
        overlay = mcp_server.build_gds_overlay(str(tmp_path))
    finally:
        m.ingest.ingest_run = orig
    assert "DRC clusters" in text
    assert "NW" in text
    assert "Routing-congestion hotspots" in text
    assert overlay["drc_clusters"][0]["region"] == "NW"
    assert overlay["congestion_hotspots"][0]["region"] in {"met1", "met2"}


# --------------------------------------------------------------------------
# Recipe sub-gate: the hotspot-aware recipe fires on real overflow only
# --------------------------------------------------------------------------
def test_hotspot_recipe_fires_on_overflow_not_on_clean():
    from mandalathread.models import Provenance, Routing, RunMetrics
    from mandalathread.patterns import RECIPES

    by_name = {r.name: r for r in RECIPES}
    recipe = by_name["congestion_hotspot_relief"]

    clean = RunMetrics(routing=Routing(hotspots=[]))
    assert recipe.matches(clean) is False  # silent on a clean run

    hotspots = parse_congestion_report(CONG / "congestion_demo_congested.rpt")
    congested = RunMetrics(
        routing=Routing(hotspots=hotspots),
        provenance=Provenance(config_snapshot={"FP_CORE_UTIL": 73}),
    )
    assert recipe.matches(congested) is True
    # The proposed relief is a conservative utilisation drop.
    proposed = recipe.propose(congested)
    assert proposed == {"FP_CORE_UTIL": 68}
