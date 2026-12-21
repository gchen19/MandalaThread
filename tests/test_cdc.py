"""Gate for observability arc O-6: CDC / reset-domain / X-prop lint.

The (clean, mutant) oracle (roadmap "Gate philosophy"): each detector is proven
by a *pair* — a mutant carrying exactly one injected fault that must be caught
*and localized*, and a clean twin that must be silent (no false positive).

CRITICAL CI CONSTRAINT: yosys is NOT on PATH on the CI runner. So these always-run
tests parse the **committed** yosys-JSON netlists under ``tests/fixtures/cdc/``
(generated offline once via ``mandalathread.cdc.netlist_from_verilog``). The live
end-to-end test that re-synthesizes from Verilog is skipped when yosys is absent.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mandalathread.cdc import analyze_netlist_file, analyze_verilog
from mandalathread.models import CdcFinding

FIX = Path(__file__).parent / "fixtures" / "cdc"


# --- CDC pair (clkA -> clkB crossing) --------------------------------------
def test_cdc_mutant_flags_unsynchronized_crossing():
    findings = analyze_netlist_file(FIX / "cdc_mutant.netlist.json")
    cdc = [f for f in findings if f.kind == "cdc"]
    assert len(cdc) == 1, f"expected one CDC finding, got {cdc}"
    f = cdc[0]
    # Localization is part of the oracle: name the signal AND both clocks.
    assert f.signal == "crossed_q"
    assert f.src_clock == "clkA"
    assert f.dst_clock == "clkB"
    assert f.synchronizer_present is False


def test_cdc_clean_twin_is_silent():
    findings = analyze_netlist_file(FIX / "cdc_clean.netlist.json")
    cdc = [f for f in findings if f.kind == "cdc"]
    assert cdc == [], f"2-FF synchronizer must produce no CDC finding, got {cdc}"


# --- reset-init / X-prop pair ----------------------------------------------
def test_xprop_mutant_flags_unreset_register():
    findings = analyze_netlist_file(FIX / "xprop_mutant.netlist.json")
    rst = [f for f in findings if f.kind == "reset_init"]
    assert len(rst) == 1, f"expected one reset-init finding, got {rst}"
    f = rst[0]
    assert f.signal == "state"  # localized to the uninitialized register
    assert f.synchronizer_present is None


def test_xprop_clean_twin_is_silent():
    findings = analyze_netlist_file(FIX / "xprop_clean.netlist.json")
    rst = [f for f in findings if f.kind == "reset_init"]
    assert rst == [], f"a fully-reset register must produce no finding, got {rst}"


# --- cross-talk guards: each fixture trips ONLY its own class ----------------
def test_cdc_fixtures_have_no_spurious_reset_findings():
    # cdc_*.v register all use async reset -> no reset_init findings.
    assert [f for f in analyze_netlist_file(FIX / "cdc_mutant.netlist.json")
            if f.kind == "reset_init"] == []
    assert [f for f in analyze_netlist_file(FIX / "cdc_clean.netlist.json")
            if f.kind == "reset_init"] == []


def test_xprop_fixtures_have_no_cdc_findings():
    # single-clock FSMs -> no crossings.
    assert [f for f in analyze_netlist_file(FIX / "xprop_mutant.netlist.json")
            if f.kind == "cdc"] == []
    assert [f for f in analyze_netlist_file(FIX / "xprop_clean.netlist.json")
            if f.kind == "cdc"] == []


# --- live end-to-end (skipped on CI: no yosys on PATH) ----------------------
@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not on PATH (nix-only)")
def test_live_yosys_matches_committed_fixture():
    """When yosys is present, re-synthesizing the mutant reproduces the finding.

    Guards against fixture drift: the committed JSON must stay in sync with what
    yosys actually emits for the source Verilog.
    """
    findings = analyze_verilog(FIX / "cdc_mutant.v", "cdc_top")
    cdc = [f for f in findings if f.kind == "cdc"]
    assert any(
        f.signal == "crossed_q" and f.src_clock == "clkA"
        and f.dst_clock == "clkB" and f.synchronizer_present is False
        for f in cdc
    )
