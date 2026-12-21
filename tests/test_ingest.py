"""Ingest tests driven by a *real* LibreLane 3.0.4 ``spm`` run (fixtures/)."""

import json
from pathlib import Path

import pytest

from mandalathread import ingest
from mandalathread.patterns import classify
from mandalathread.models import OutcomeClass

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def spm_metrics():
    return json.loads((FIXTURES / "spm_metrics.json").read_text())


def test_timing_from_real_metrics(spm_metrics):
    t = ingest.timing_from_metrics(spm_metrics)
    assert t.wns_ns == 0.0  # spm meets timing
    assert t.setup_violations == 0
    assert t.hold_violations == 0
    assert t.setup_met is True


def test_area_from_real_metrics(spm_metrics):
    a = ingest.area_from_metrics(spm_metrics)
    assert a.instance_count == 1226
    assert a.die_area_um2 == pytest.approx(10367.1, rel=1e-3)
    assert a.cell_area_um2 == pytest.approx(7214.42, rel=1e-3)
    assert a.utilization_pct == pytest.approx(63.0246, rel=1e-3)


def test_signoff_from_real_metrics_is_clean(spm_metrics):
    s = ingest.signoff_from_metrics(spm_metrics)
    assert s.drc_pass is True
    assert s.lvs_pass is True
    assert s.antenna_pass is True
    assert s.drc_violation_count == 0
    assert s.clean is True
    assert s.violations == []


def test_power_from_real_metrics(spm_metrics):
    p = ingest.power_from_metrics(spm_metrics)
    assert p.total_w == pytest.approx(0.0014772, rel=1e-3)


def test_inf_sentinel_normalised_to_none():
    # STA reports float-max as "infinite slack"; ingest must map it to None.
    assert ingest._num({"k": 1.7976931348623157e308}, "k") is None
    assert ingest._num({"k": 4.10}, "k") == pytest.approx(4.10)


def test_ingest_run_end_to_end(tmp_path):
    """Lay out a run dir like LibreLane does and ingest it whole."""
    (tmp_path / "final").mkdir()
    (tmp_path / "final" / "metrics.json").write_text(
        (FIXTURES / "spm_metrics.json").read_text()
    )
    (tmp_path / "resolved.json").write_text(
        (FIXTURES / "spm_resolved.json").read_text()
    )
    (tmp_path / "06-yosys-synthesis").mkdir()  # a step dir for provenance

    rm = ingest.ingest_run(tmp_path)
    assert rm.provenance.pdk == "sky130A"
    assert rm.provenance.librelane_version == "3.0.4"
    assert rm.timing.clock_period_ns == 10.0  # pulled from resolved config
    assert "06-yosys-synthesis" in rm.provenance.per_step_status
    # The whole run classifies clean.
    assert classify(rm) is OutcomeClass.CLEAN


# --- macro-bearing run (order 09: SRAM macro) ------------------------------
@pytest.fixture
def sram_metrics():
    return json.loads((FIXTURES / "sram_metrics.json").read_text())


@pytest.fixture
def sram_resolved():
    return json.loads((FIXTURES / "sram_resolved.json").read_text())


def test_macro_area_surfaced_from_metrics(sram_metrics):
    assert ingest.macro_area_from_metrics(sram_metrics) == pytest.approx(203316.0)
    a = ingest.area_from_metrics(sram_metrics)
    assert a.macro_area_um2 == pytest.approx(203316.0)


def test_macro_count_from_resolved(sram_resolved):
    assert ingest.macro_count_from_resolved(sram_resolved) == 1


def test_macro_free_run_has_no_macro(spm_metrics):
    # spm is standard-cell-only: LibreLane still emits the macro metrics, as 0.
    assert ingest.macro_area_from_metrics(spm_metrics) == 0.0
    a = ingest.area_from_metrics(spm_metrics)
    assert a.macro_area_um2 == 0.0
    assert a.macro_count == 0
    # resolved-config fallback: empty MACROS -> 0, absent -> None
    assert ingest.macro_count_from_resolved({"MACROS": {}}) == 0
    assert ingest.macro_count_from_resolved({}) is None
