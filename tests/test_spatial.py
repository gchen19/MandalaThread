"""Congestion and DRC locations, read from committed reports."""

from pathlib import Path

import pytest

from mandalathread.models import Violation
from mandalathread.spatial import (
    cluster_violations,
    drc_violations_from_run,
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
    """Every committed congestion report is the real format and is clean.

    These reports are the format ground truth; all are zero-overflow signed-off
    runs, so the parser must read them without error and find no hotspots (no
    false positive on a real clean report)."""
    rpt = SIGNOFF / design / "congestion.rpt"
    hotspots = parse_congestion_report(rpt)
    assert hotspots == [], f"{design} is a clean run but reported hotspots"
    assert all(h.region.lower() != "total" for h in hotspots)


def test_congestion_clean_twin_zero_hotspots():
    """Clean twin: congestion_demo at a routable utilisation → zero hotspots."""
    hotspots = parse_congestion_report(CONG / "congestion_demo_clean.rpt")
    assert hotspots == []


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
# DRC: hand-written reports in Magic's format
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
    assert top.region == "x 5.19 to 6.57, y 91.8 to 94.3 um"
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


def test_numbers_in_a_net_name_are_not_coordinates():
    (c,) = cluster_violations([Violation(kind="drc", rule="r", location="u12.data[3]")])
    assert c.region == "u12.data[3]"


def test_drc_violations_come_from_the_last_drc_step(tmp_path):
    assert drc_violations_from_run(tmp_path) == []
    for step, report in (("64-magic-drc", "clustered"), ("9-magic-drc", "clean")):
        d = tmp_path / step / "reports"
        d.mkdir(parents=True)
        (d / "drc.magic.rpt").write_text((DRC / f"{report}.magic.rpt").read_text())
    found = drc_violations_from_run(tmp_path)
    assert len(found) == 8 and found[0].location == "(5.19, 92.4)"
    (tmp_path / "101-magic-drc" / "reports").mkdir(parents=True)
    (tmp_path / "101-magic-drc/reports/drc.magic.rpt").write_text("d\n[INFO] COUNT: 0\n")
    assert drc_violations_from_run(tmp_path) == []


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
    assert "met1.2" in section and "y 91.8 to 94.3 um" in section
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
    assert "y 91.8 to 94.3 um" in text
    assert "Routing-congestion hotspots" in text
    assert overlay["drc_clusters"][0]["region"] == "x 5.19 to 6.57, y 91.8 to 94.3 um"
    assert overlay["congestion_hotspots"][0]["region"] in {"met1", "met2"}


def test_long_text_without_a_line_break_is_not_taken_for_a_path():
    assert parse_magic_drc_report("a" * 400) == []
