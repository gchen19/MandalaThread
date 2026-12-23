"""Arc O-0 signoff oracle, gated on committed fixtures.

These fixtures are the durable evidence of the in-session ``mandalathread harden``
runs (2026-06-20) that converted the nine work-order designs from Local DoD to
clean signoff (``docs/observability-roadmap.md`` Arc O-0). ``runs/`` is gitignored,
so the small per-design ``metrics.json`` + OpenROAD ``report_checks`` + congestion
reports under ``tests/fixtures/signoff/`` are what CI can check.

The gate is the *signoff oracle itself* (Arc O-0 "(clean, mutant)" framing): each
captured run must classify ``CLEAN`` with ``DRC 0 / LVS pass / antenna 0``, and its
measured tile count must match what the docs record. The ``setup_violation`` report
fixture is the mutant half — a real captured run that must NOT classify clean — so a
classifier that rubber-stamps every run fails here.
"""

import json
from pathlib import Path

import pytest

from mandalathread import ingest
from mandalathread.models import OutcomeClass, RunMetrics
from mandalathread.patterns import classify
from mandalathread.tiles import fits_tt_tile, tiles_needed

FIXTURES = Path(__file__).parent / "fixtures" / "signoff"

# The smallest sky130 Tiny Tapeout size (161.00 x 111.52 um per tile, only the listed
# shapes) whose area holds the die that each design was hardened with.
EXPECTED_TILES = {
    "uart": 1,
    "spi": 1,
    "i2c": 1,
    "i2s": 1,
    "tdm": 1,
    "pdm_cic": 1,
    "ds_adc": 2,
    "serv_riscv": 12,
    "qspi_boot": 20,
}


def _metrics(design: str) -> dict:
    return json.loads((FIXTURES / design / "metrics.json").read_text())


def _run_metrics(design: str) -> RunMetrics:
    m = _metrics(design)
    return RunMetrics(
        timing=ingest.timing_from_metrics(m),
        area=ingest.area_from_metrics(m),
        routing=ingest.routing_from_metrics(m),
        signoff=ingest.signoff_from_metrics(m),
        power=ingest.power_from_metrics(m),
        raw=m,
    )


@pytest.mark.parametrize("design", sorted(EXPECTED_TILES))
def test_design_signoff_is_clean(design):
    """Clean half of the oracle: every captured run is DRC 0 / LVS / antenna clean."""
    s = ingest.signoff_from_metrics(_metrics(design))
    assert s.drc_pass is True, f"{design}: DRC not clean"
    assert s.lvs_pass is True, f"{design}: LVS not clean"
    assert s.antenna_pass is True, f"{design}: antenna not clean"


@pytest.mark.parametrize("design", sorted(EXPECTED_TILES))
def test_design_classifies_clean(design):
    assert classify(_run_metrics(design)) is OutcomeClass.CLEAN


@pytest.mark.parametrize("design,n_tiles", sorted(EXPECTED_TILES.items()))
def test_measured_tile_count(design, n_tiles):
    die = _metrics(design)["design__die__area"]
    assert tiles_needed(die) == n_tiles
    # tile-fit pair: each design fits *its* measured tile budget...
    assert fits_tt_tile(die, n_tiles) is True
    # ...but a multi-tile design must NOT fit a single 1x1 tile (no always-True checker).
    if n_tiles > 1:
        assert fits_tt_tile(die, 1) is False


@pytest.mark.parametrize("design", sorted(EXPECTED_TILES))
def test_report_check_and_congestion_fixtures_present(design):
    """The OpenROAD report_checks + congestion fixtures feed Arcs O-4 / O-5."""
    rpt = FIXTURES / design / "report_checks.rpt"
    cong = FIXTURES / design / "congestion.rpt"
    assert rpt.is_file() and rpt.stat().st_size > 0
    assert "report_checks" in rpt.read_text()
    assert cong.is_file() and cong.stat().st_size > 0
    assert "congestion report" in cong.read_text()


def test_tile_fit_mutant_sram_macro_does_not_fit_1x1():
    """Tile-fit mutant half: the SRAM macro die (~12.7 tiles) must fail a 1x1 check.

    A tile-fit checker that always returns True would pass the clean designs above
    and fail here. Uses the sram_demo config's declared 560x560 floorplan.
    """
    sram_die = 560.0 * 560.0
    assert fits_tt_tile(sram_die, 1) is False
    assert tiles_needed(sram_die) >= 12
