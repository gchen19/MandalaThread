"""Where a test failed: cycle, signal, waveform and coverage, read from **committed**
fixtures — CI has no simulator at pytest time. The cocotb-shaped JUnit XML, the
VCD waveform, and the coverage JSON under ``tests/fixtures/verify/`` were
captured once offline (``tests/fixtures/verify/capture/capture.sh``); these tests
parse those files and never shell out to iverilog/cocotb.

What the gate proves (localization is the oracle — "it failed" is too weak):

  * off-by-one counter mutant -> a typed ``TestFailure`` at **cycle 255**,
    ``signal=count``, ``expected=255``, ``got=254``, **plus** a VCD slice that
    shows that cycle stuck at 254; the clean twin yields **no** ``TestFailure``;
  * a 4-state FSM run that exercises 3 states -> ``Coverage`` reports **3/4** and
    **names the missing bin (DONE)**; the all-states run reports **4/4**.

The live-sim capture path is guarded behind an ``iverilog``-present skip so it
runs only when regenerating fixtures, never in CI.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from mandalathread.report import render_verify_section
from mandalathread.verify import (
    Coverage,
    TestFailure,
    format_coverage,
    format_test_failure,
    parse_coverage,
    parse_failure_message,
    parse_failures,
    vcd_window,
)

FIX = Path(__file__).parent / "fixtures" / "verify"
CLOCK_PERIOD = 10_000  # ps; the capture TB runs a 100 MHz clock (10 ns period)


# ===========================================================================
# Mutant half — off-by-one counter must be caught AND localized.
# ===========================================================================

def test_mutant_failure_is_localized():
    failures = parse_failures(FIX / "counter_mutant.results.xml")
    assert len(failures) == 1
    tf = failures[0]
    assert tf.test == "test_count_sequence"
    assert tf.cycle == 255          # the failing cycle is the oracle
    assert tf.signal == "count"
    assert tf.expected == "255"
    assert tf.got == "254"
    assert tf.localized is True


def test_mutant_waveform_slice_shows_failing_cycle():
    """The VCD slice around cycle 255 must show `count` stuck at 254."""
    win = vcd_window(
        FIX / "counter_mutant.vcd",
        ["count", "en", "rst_n"],
        cycle=255,
        clock_period=CLOCK_PERIOD,
        pre=3,
        post=1,
    )
    assert "count" in win.signals
    assert win.times, "expected a non-empty window around the failure"
    counts = {row["count"] for row in win.rows}
    # the bug: the counter saturates at 254 and never reaches 255 here
    assert "254" in counts
    assert "255" not in counts
    text = win.to_text()
    assert "count" in text and "254" in text


def test_clean_counter_has_no_failure():
    """The silent half: a correct counter yields zero TestFailure records."""
    failures = parse_failures(FIX / "counter_clean.results.xml")
    assert failures == []


def test_clean_counter_reaches_255_in_waveform():
    """Contrast oracle: the clean DUT's waveform *does* reach 255 (no false neg)."""
    win = vcd_window(
        FIX / "counter_clean.vcd",
        ["count"],
        cycle=255,
        clock_period=CLOCK_PERIOD,
        pre=2,
        post=6,
    )
    counts = {row["count"] for row in win.rows}
    assert "255" in counts


# ===========================================================================
# Coverage sub-gate — names the missing bin.
# ===========================================================================

def test_coverage_three_of_four_names_missing_bin():
    cov = parse_coverage(FIX / "coverage_3state.json")
    assert cov.points_hit == 3
    assert cov.points_total == 4
    assert cov.complete is False
    assert cov.missing_bins == ["DONE"]      # the actionable localization
    assert cov.point == "fsm.state"


def test_coverage_all_states_complete():
    cov = parse_coverage(FIX / "coverage_allstates.json")
    assert cov.points_hit == 4
    assert cov.points_total == 4
    assert cov.complete is True
    assert cov.missing_bins == []


def test_coverage_derives_totals_from_by_bin(tmp_path):
    """A summary that ships only by_bin still yields hit/total + missing bins."""
    p = tmp_path / "cov.json"
    p.write_text('{"by_bin": {"A": 1, "B": 0, "C": 2}}')
    cov = parse_coverage(p)
    assert cov.points_total == 3
    assert cov.points_hit == 2
    assert cov.missing_bins == ["B"]


# ===========================================================================
# Message parser — tolerant of varied assertion wordings.
# ===========================================================================

def test_parse_failure_message_variants():
    tf = parse_failure_message(
        "AssertionError: count mismatch at cycle 17: signal count expected 9 got 8"
    )
    assert (tf.cycle, tf.signal, tf.expected, tf.got) == (17, "count", "9", "8")

    tf = parse_failure_message("signal q: 0 != 1 at time=320 ns")
    assert tf.signal == "q"
    assert tf.expected == "1" and tf.got == "0"
    # a time-based message localizes by time when no cycle is present
    assert tf.cycle is None and tf.time == 320.0 and tf.time_unit == "ns"

    tf = parse_failure_message("expected 0xFF but got 0xFE")
    assert tf.expected == "0xFF" and tf.got == "0xFE"


def test_parse_failure_message_keeps_raw_when_unstructured():
    tf = parse_failure_message("the dut exploded")
    assert tf.localized is False
    assert tf.cycle is None and tf.time is None
    assert tf.message == "the dut exploded"


# ===========================================================================
# Report-card render hook — silent when clean, localized when not.
# ===========================================================================

def test_render_verify_section_clean_is_silent():
    cov = parse_coverage(FIX / "coverage_allstates.json")
    assert render_verify_section([], coverage=cov) != ""  # coverage still shown
    # but with nothing at all, the additive hook adds nothing
    assert render_verify_section([]) == ""


def test_render_verify_section_localizes_failure():
    failures = parse_failures(FIX / "counter_mutant.results.xml")
    win = vcd_window(
        FIX / "counter_mutant.vcd", ["count", "en"],
        cycle=255, clock_period=CLOCK_PERIOD,
    )
    cov = parse_coverage(FIX / "coverage_3state.json")
    md = render_verify_section(failures, coverage=cov, window=win)
    assert "## Functional verification" in md
    assert "cycle 255" in md
    assert "`count`" in md
    assert "254" in md                       # the got value in the table/waveform
    assert "missing: DONE" in md


# ===========================================================================
# One-line formatters (report/agent surfaces).
# ===========================================================================

def test_formatters():
    tf = TestFailure(test="t", cycle=255, signal="count", expected="255", got="254")
    s = format_test_failure(tf)
    assert "cycle 255" in s and "count" in s and "254" in s

    assert "missing: DONE" in format_coverage(
        Coverage(points_hit=3, points_total=4, by_bin={"A": 1, "B": 1, "C": 1, "DONE": 0})
    )
    assert "all bins hit" in format_coverage(
        Coverage(points_hit=2, points_total=2, by_bin={"A": 1, "B": 1})
    )


# ===========================================================================
# Live-sim capture path — guarded; runs only to regenerate fixtures.
# ===========================================================================

@pytest.mark.skipif(shutil.which("iverilog") is None, reason="iverilog not on PATH")
def test_capture_script_regenerates_fixtures(tmp_path):
    """Sanity-check the capture flow end-to-end when a simulator is present.

    Re-runs the off-by-one mutant capture and confirms the regenerated JUnit
    still localizes the same fault. Skipped in CI (no simulator); this guards the
    fixtures against silent drift when iverilog *is* available.
    """
    cap = FIX / "capture"
    work = tmp_path
    subprocess.run(
        ["iverilog", "-g2012", "-o", str(work / "m.vvp"),
         str(cap / "counter_tb.v"), str(cap / "counter_mutant.v")],
        check=True,
    )
    subprocess.run(
        ["vvp", str(work / "m.vvp"),
         f"+XML={work / 'm.xml'}", f"+VCD={work / 'm.vcd'}"],
        check=True, capture_output=True,
    )
    failures = parse_failures(work / "m.xml")
    assert len(failures) == 1
    assert failures[0].cycle == 255 and failures[0].got == "254"


def test_times_in_messages():
    assert parse_failure_message("stopped at time 1.2.3").time == 1.2
    assert parse_failure_message("ran out of time...").time is None
    tf = parse_failure_message("mismatch @ 12.5 ns")
    assert (tf.time, tf.time_unit) == (12.5, "ns")


VCD = """$timescale
\t10ps
$end
$scope module tb $end
$var wire 4 ! count [3:0] $end
$scope module dut $end
$var reg 4 ! count [3:0] $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
b0 !
#100
b101 !
#200
b110 !
"""


def test_vcd_time_units_shared_ids_and_missing_signals(tmp_path):
    vcd = tmp_path / "a.vcd"
    vcd.write_text(VCD)
    names = ["tb.count", "tb.dut.count", "nope"]
    win = vcd_window(vcd, names, center_time=1.0, center_unit="ns", pre=0, post=0)
    assert (win.timescale, win.times) == ("10ps", [100])
    # Both names have the same id in the file, so both have the value.
    assert win.rows == [{"tb.count": "5", "tb.dut.count": "5"}]
    assert win.missing == ["nope"] and "not in the VCD file: nope" in win.to_text()
    vcd.write_text(VCD.replace("10ps", "?"))
    with pytest.raises(ValueError, match="timescale"):
        vcd_window(vcd, names, center_time=1.0, center_unit="ns")
