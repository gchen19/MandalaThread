"""Gate for observability arc O-4: critical-path / timing-path ingestion.

The (clean, mutant) oracle (roadmap "Gate philosophy"): the parser is proven by a
*pair* — a mutant carrying exactly one injected fault (the induced 3.6 ns-clock
PWM) whose failing path must be caught *and localized* (right endpoint, right
slack), and a clean twin (a relaxed-clock O-0 report) that must be silent (zero
failing paths). A third sub-gate proves the path-aware recipe scopes to the worst
endpoint's cells — a fix that helps a different path must fail.

CRITICAL CI CONSTRAINT: OpenROAD is NOT on PATH at pytest time. These always-run
tests parse the **committed** ``report_checks`` ``.rpt`` fixtures under
``tests/fixtures/timing/`` (captured once in-session from a real harden). No EDA
tool is ever invoked here — generating a fresh report is an in-session harden.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from mandalathread.models import RunMetrics, Timing, TimingPath
from mandalathread.patterns import (
    _path_aware_setup_fix,
    fix_targets_worst_path,
    match_recipes,
)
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
    # The worst-path cells were captured (what a path-aware fix targets).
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


# --- recipe sub-gate: path-aware fix targets the worst endpoint's cells -----
def _mutant_metrics() -> RunMetrics:
    paths = parse_failing_paths_file(FIX / "induced_pwm" / "report_checks.rpt")
    return RunMetrics(
        timing=Timing(wns_ns=_wns("induced_pwm"), failing_paths=paths)
    )


def test_path_aware_recipe_matches_and_scopes_to_worst_path() -> None:
    rm = _mutant_metrics()
    names = {r.name for r in match_recipes(rm)}
    assert "setup_path_aware_resizer" in names
    proposal = _path_aware_setup_fix(rm)
    assert proposal.get("RUN_POST_GRT_RESIZER_TIMING") is True
    # The fix is aimed at THIS path's cells, not the whole design.
    assert fix_targets_worst_path(proposal, rm) is True


def test_recipe_helping_a_different_path_fails_subgate() -> None:
    """A fix scoped to some *other* path's cells must NOT pass the sub-gate."""
    rm = _mutant_metrics()
    # A don't-touch regex aimed at an unrelated cell: it would protect the worst
    # path's cells (so the resizer can't fix THIS path) -> sub-gate must reject.
    wrong = {
        "RUN_POST_GRT_RESIZER_TIMING": True,
        "RSZ_DONT_TOUCH_RX": "^(?!(_999_)$).*$",
    }
    assert fix_targets_worst_path(wrong, rm) is False


def test_path_aware_recipe_silent_without_path_detail() -> None:
    """Without ingested path detail the path-aware recipe does not fire."""
    rm = RunMetrics(timing=Timing(wns_ns=-0.2, failing_paths=[]))
    names = {r.name for r in match_recipes(rm)}
    assert "setup_path_aware_resizer" not in names
    assert _path_aware_setup_fix(rm) == {}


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
