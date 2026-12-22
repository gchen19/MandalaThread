"""Gate for observability arc O-4: critical-path / timing-path ingestion.

The (clean, mutant) oracle (roadmap "Gate philosophy"): the parser is proven by a
*pair* — a mutant carrying exactly one injected fault (the induced 3.6 ns-clock
PWM) whose failing path must be caught *and localized* (right endpoint, right
slack), and a clean twin (a relaxed-clock O-0 report) that must be silent (zero
failing paths).

CRITICAL CI CONSTRAINT: OpenROAD is NOT on PATH at pytest time. These always-run
tests parse the **committed** ``report_checks`` ``.rpt`` fixtures under
``tests/fixtures/timing/`` (captured once in-session from a real harden). No EDA
tool is ever invoked here — generating a fresh report is an in-session harden.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from mandalathread.models import RunMetrics, Timing
from mandalathread.timing_paths import (
    parse_failing_paths,
    parse_failing_paths_file,
    parse_paths,
)

FIX = Path(__file__).parent / "fixtures" / "timing"


def _wns(design: str) -> float:
    m = json.loads((FIX / design / "metrics.json").read_text())
    return float(m["timing__setup__wns"])


# --- the (clean, mutant) parser pair ---------------------------------------
def test_mutant_failing_path_localized() -> None:
    """The induced 3.6 ns PWM exposes its known failing path, slack-matched."""
    paths = parse_failing_paths_file(FIX / "induced_pwm" / "report_checks.rpt")
    assert len(paths) == 1, f"expected one failing path, got {paths}"
    p = paths[0]
    # Localization is part of the oracle: name the real endpoint (the worst path
    # is a reg -> output-port path on this design, per the real captured report).
    assert p.endpoint == "uo_out[0]"
    assert p.startpoint == "_086_"
    assert p.path_type == "reg2out"
    assert p.violated is True
    # Slack matches the metrics.json WNS within tolerance.
    assert math.isclose(p.slack_ns, _wns("induced_pwm"), abs_tol=1e-3)
    # The worst-path cells were captured .
    assert "_061_" in p.stages and "output10" in p.stages
    # Clock-tree buffers are excluded from the data-path cell list.
    assert not any(c.startswith("clkbuf") for c in p.stages)


def test_clean_twin_has_zero_failing_paths() -> None:
    """A relaxed-clock report (all paths MET) yields no failing paths."""
    paths = parse_failing_paths_file(FIX / "clean_pwm" / "report_checks.rpt")
    assert paths == [], f"clean report must yield zero failing paths, got {paths}"


def test_paths_sorted_worst_slack_first() -> None:
    """parse_paths returns paths sorted by slack ascending (worst first)."""
    text = (FIX / "induced_pwm" / "report_checks.rpt").read_text()
    all_paths = parse_paths(text)
    slacks = [p.slack_ns for p in all_paths]
    assert slacks == sorted(slacks)


def test_duplicate_path_prints_deduped() -> None:
    """OpenROAD prints the worst path twice (unconstrained + slack_max); dedupe it."""
    text = (FIX / "induced_pwm" / "report_checks.rpt").read_text()
    failing = parse_failing_paths(text)
    keys = {(p.startpoint, p.endpoint, round(p.slack_ns, 4)) for p in failing}
    assert len(keys) == len(failing)


# --- ingestion plumbs failing paths onto the model -------------------------
def test_ingest_run_populates_failing_paths(tmp_path: Path) -> None:
    """ingest_run finds report_checks under a run dir and fills failing_paths."""
    from mandalathread import ingest

    run = tmp_path / "RUN_x"
    (run / "final").mkdir(parents=True)
    (run / "final" / "metrics.json").write_text(
        (FIX / "induced_pwm" / "metrics.json").read_text()
    )
    # Mimic the real layout: a post-PnR STA step with a per-corner checks.rpt.
    corner = run / "55-openroad-stapostpnr" / "max_ss_100C_1v60"
    corner.mkdir(parents=True)
    (corner / "checks.rpt").write_text(
        (FIX / "induced_pwm" / "report_checks.rpt").read_text()
    )
    rm = ingest.ingest_run(run)
    assert len(rm.timing.failing_paths) == 1
    assert rm.timing.worst_path.endpoint == "uo_out[0]"


def test_ingest_clean_run_has_no_failing_paths(tmp_path: Path) -> None:
    from mandalathread import ingest

    run = tmp_path / "RUN_clean"
    (run / "final").mkdir(parents=True)
    (run / "final" / "metrics.json").write_text(
        (FIX / "clean_pwm" / "metrics.json").read_text()
    )
    corner = run / "55-openroad-stapostpnr" / "nom_tt_025C_1v80"
    corner.mkdir(parents=True)
    (corner / "checks.rpt").write_text(
        (FIX / "clean_pwm" / "report_checks.rpt").read_text()
    )
    rm = ingest.ingest_run(run)
    assert rm.timing.failing_paths == []


HOLD = """
Startpoint: _1_ (rising edge-triggered flip-flop clocked by clk)
Endpoint: _2_ (rising edge-triggered flip-flop clocked by clk)
Path Group: clk
Path Type: {kind}
          {slack}   slack (VIOLATED)
"""


def test_hold_paths_are_not_reported_as_setup_violations() -> None:
    text = HOLD.format(kind="min", slack="-0.90") + HOLD.format(kind="max", slack="-0.10")
    assert [p.slack_ns for p in parse_failing_paths(text)] == [-0.10]
    assert [p.delay_type for p in parse_paths(text)] == ["min", "max"]


def test_ingest_prefers_the_enforced_corner_then_the_worst_slack(tmp_path: Path) -> None:
    from mandalathread import ingest

    sta = tmp_path / "55-openroad-stapostpnr"
    for corner, slacks in {
        "nom_tt_025C_1v80": ["-0.10"], "max_tt_025C_1v80": ["-0.30"],
        "max_ss_100C_1v60": ["-4.00", "-3.00"],
    }.items():
        (sta / corner).mkdir(parents=True)
        (sta / corner / "checks.rpt").write_text(
            "".join(HOLD.format(kind="max", slack=s) for s in slacks))
    paths = ingest.failing_paths_from_run(tmp_path, {"TIMING_VIOLATION_CORNERS": ["*tt*"]})
    assert [(p.corner, p.slack_ns) for p in paths] == [("max_tt_025C_1v80", -0.30)]
    assert ingest.failing_paths_from_run(tmp_path, {})[0].slack_ns == -4.0


def _mutant_metrics() -> RunMetrics:
    paths = parse_failing_paths_file(FIX / "induced_pwm" / "report_checks.rpt")
    return RunMetrics(
        timing=Timing(wns_ns=_wns("induced_pwm"), failing_paths=paths)
    )


def test_report_card_renders_failing_paths() -> None:
    """The report card surfaces the failing-paths section for the mutant."""
    from mandalathread.report import _timing_section

    rm = _mutant_metrics()
    section = _timing_section(rm)
    assert "Failing timing paths" in section
    assert "uo_out[0]" in section
    assert "_061_" in section
    # Clean run: the section is silent (no noise on a passing card).
    assert _timing_section(RunMetrics()) == ""
