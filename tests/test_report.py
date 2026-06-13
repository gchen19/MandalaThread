"""Tests for the Markdown report-card renderer (:mod:`tapewright.report`).

The fixtures under ``tests/fixtures/report/`` are self-contained mini run dirs
(curated ``metrics.json`` + ``resolved.json`` + a real layout PNG) so the tests
need no LibreLane run. ``golden.md`` is the locked rendering; regenerate it with
``scripts``-style one-liner in the PR description if the format changes
intentionally.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tapewright import report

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
    assert "No fix-recipes triggered" in md
    assert "❌" not in md  # nothing failed


def test_violation_verdict_surfaces_recipe(tmp_path: Path) -> None:
    md = report.write_report(
        FIXTURES / "setup_violation_run", out_dir=tmp_path, title=TITLE
    ).read_text()
    assert md.startswith("# ◑ ITERATING")
    assert "`pattern_known`" in md
    # TapeWright's read surfaces the concrete fix + its proposed config change.
    assert "setup_slack_resizer" in md
    assert "RUN_POST_GRT_RESIZER_TIMING" in md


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
