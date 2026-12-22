"""Tests for the Markdown report-card renderer (:mod:`mandalathread.report`).

The fixtures under ``tests/fixtures/report/`` are self-contained mini run dirs
(curated ``metrics.json`` + ``resolved.json`` + a real layout PNG) so the tests
need no LibreLane run. ``golden.md`` is the locked rendering; regenerate it with
``scripts``-style one-liner in the PR description if the format changes
intentionally.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mandalathread import report

FIXTURES = Path(__file__).parent / "fixtures" / "report"
CASES = ["clean_run", "setup_violation_run"]
TITLE = "tt_um_tapewright_pwm"


@pytest.mark.parametrize("case", CASES)
def test_report_matches_golden(case: str, tmp_path: Path) -> None:
    fixture = FIXTURES / case
    out = report.write_report(fixture, out_dir=tmp_path, title=TITLE)

    assert out == tmp_path / "report.md"
    got = out.read_text()
    expected = (fixture / "golden.md").read_text()
    assert got == expected, f"{case}: report card drifted from golden.md"


@pytest.mark.parametrize("case", CASES)
def test_bundle_is_self_contained(case: str, tmp_path: Path) -> None:
    """--out copies the layout render in so the bundle is portable."""
    report.write_report(FIXTURES / case, out_dir=tmp_path, title=TITLE)
    render = tmp_path / "render.png"
    assert render.exists() and render.stat().st_size > 0
    assert "![" in (tmp_path / "report.md").read_text()  # render is embedded


def test_clean_verdict_and_no_recipes(tmp_path: Path) -> None:
    md = report.write_report(
        FIXTURES / "clean_run", out_dir=tmp_path, title=TITLE
    ).read_text()
    assert md.startswith("# ✅ CLEAN SIGNOFF")
    assert "No known fix applies" in md
    assert "❌" not in md  # nothing failed


def test_violation_verdict_surfaces_recipe(tmp_path: Path) -> None:
    md = report.write_report(
        FIXTURES / "setup_violation_run", out_dir=tmp_path, title=TITLE
    ).read_text()
    assert md.startswith("# ◑ ITERATING")
    assert "`pattern_known`" in md
    # MandalaThread's read surfaces the concrete fix + its proposed config change.
    assert "setup_repair_after_routing" in md
    assert "RUN_POST_GRT_RESIZER_TIMING" in md


def test_report_card_markdown_renders_without_writing(tmp_path: Path) -> None:
    """report_card_markdown() returns the card as a string (no file), for the MCP
    resource (P4c). It references the render run-relative, like the in-place card."""
    fixture = FIXTURES / "clean_run"
    md = report.report_card_markdown(fixture, title=TITLE)
    assert md.startswith("# ✅ CLEAN SIGNOFF")
    assert "Signoff scorecard" in md
    assert "final/render/" in md  # render referenced in place, not copied
    # it does not write report.md into the run dir
    assert not (fixture / "report.md").exists()


def test_in_place_report_references_existing_render() -> None:
    """Without --out the card lands in the run dir and references the render in place."""
    fixture = FIXTURES / "clean_run"
    out = report.write_report(fixture)
    try:
        assert out == fixture / "report.md"
        assert "final/render/" in out.read_text()
    finally:
        out.unlink()  # keep the fixture tree clean


def test_find_render_prefers_final(tmp_path: Path) -> None:
    (tmp_path / "final" / "render").mkdir(parents=True)
    (tmp_path / "07-klayout-render").mkdir()
    final_png = tmp_path / "final" / "render" / "x.png"
    final_png.write_bytes(b"\x89PNG")
    (tmp_path / "07-klayout-render" / "step.png").write_bytes(b"\x89PNG")
    assert report.find_render(tmp_path) == final_png


def test_find_render_falls_back_to_step(tmp_path: Path) -> None:
    step = tmp_path / "61-klayout-render"
    step.mkdir()
    png = step / "design.png"
    png.write_bytes(b"\x89PNG")
    assert report.find_render(tmp_path) == png


def test_find_render_none_when_absent(tmp_path: Path) -> None:
    assert report.find_render(tmp_path) is None


# --- trajectory card ------------------------------------------------------
# Scenarios are produced by the *real* iterate() engine over deterministic stub
# flows (mirroring tests/test_iterate.py), so the goldens exercise the actual
# loop logic, not a hand-built history.
from mandalathread.flow import RunResult  # noqa: E402
from mandalathread.iterate import iterate  # noqa: E402
from mandalathread.models import Area, Routing, RunMetrics, Signoff, Timing  # noqa: E402

TRAJ_TITLE = "tt_um_tapewright_pwm"


def _converge_result():
    """Congestion loop: lower FP_CORE_UTIL until the router has room → clean."""
    def run_fn(config):
        u = int(config.get("FP_CORE_UTIL", 70))
        drc = 12 if u >= 65 else 0
        m = RunMetrics(
            timing=Timing(wns_ns=0.0, setup_violations=0, hold_violations=0),
            signoff=Signoff(
                drc_pass=(drc == 0), lvs_pass=True, antenna_pass=True,
                drc_violation_count=drc,
            ),
            routing=Routing(drc_violations=drc),
            area=Area(instance_count=3074, utilization_pct=88.0 if drc else 74.0),
        )
        m.provenance.config_snapshot = {"FP_CORE_UTIL": u}
        return RunResult(success=True, returncode=0, metrics=m)

    return iterate(run_fn, {"DESIGN_NAME": "dotprod4", "FP_CORE_UTIL": 70}, budget=5)


def _escalate_result():
    """Large setup gap: no auto recipe fits → escalate to the judgment layer."""
    def run_fn(config):
        m = RunMetrics(
            timing=Timing(wns_ns=-2.356, setup_violations=18, clock_period_ns=1.0, hold_violations=0),
            signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
            area=Area(instance_count=3074, utilization_pct=11.2),
        )
        return RunResult(success=True, returncode=0, metrics=m)

    return iterate(run_fn, {"DESIGN_NAME": TRAJ_TITLE, "CLOCK_PERIOD": 1.0}, budget=3)


TRAJ_CASES = {
    "trajectory_converge": _converge_result,
    "trajectory_escalate": _escalate_result,
}


@pytest.mark.parametrize("case", sorted(TRAJ_CASES))
def test_trajectory_matches_golden(case: str) -> None:
    result = TRAJ_CASES[case]()
    got = report.render_trajectory(result, TRAJ_TITLE)
    expected = (FIXTURES / case / "golden.md").read_text()
    assert got == expected, f"{case}: trajectory card drifted from golden.md"


def test_trajectory_converge_verdict() -> None:
    md = report.render_trajectory(_converge_result(), TRAJ_TITLE)
    assert md.startswith("# ✅ CONVERGED in 3 iterations")
    assert "lower_core_util" in md
    assert "`FP_CORE_UTIL=65`" in md  # the agent's first applied change
    assert "Converged to clean signoff at iteration 3" in md


def test_trajectory_escalate_verdict() -> None:
    md = report.render_trajectory(_escalate_result(), TRAJ_TITLE)
    assert md.startswith("# ◑ ESCALATED — needs judgment")
    assert "relax_clock" in md
    assert "Escalated to the judgment layer" in md


def test_trajectory_links_to_per_iteration_cards(tmp_path: Path) -> None:
    """write_trajectory relativises links to each iteration's per-run card."""
    def run_fn(config):
        m = RunMetrics(
            timing=Timing(wns_ns=0.0, hold_violations=0),
            signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        )
        return RunResult(
            success=True, returncode=0, metrics=m,
            run_dir=tmp_path / "runs" / "RUN_x",
            report_path=tmp_path / "runs" / "RUN_x" / "report.md",
        )

    result = iterate(run_fn, {"DESIGN_NAME": "x"}, budget=2)
    out = report.write_trajectory(result, tmp_path / "trajectory.md", title="x")
    text = out.read_text()
    assert "## Per-iteration detail" in text
    assert "[report card](runs/RUN_x/report.md)" in text  # relative, not absolute
