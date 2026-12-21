"""Arc O-7 — Synthesis-vs-RTL logical-equivalence (LEC) gate.

The (clean, mutant) oracle for synth-introduced divergence:

* **clean**  — RTL vs a faithful netlist must prove *equivalent*, silently.
* **mutant** — RTL vs a netlist with one swapped gate must prove *not
  equivalent* AND return a **distinguishing counterexample** — an input vector
  that actually drives the two models to different outputs.

CI runs plain ``pytest`` on a runner where **yosys/SBY are not on PATH**, so the
always-run gate never invokes the tool: it parses yosys output captured offline
and committed under ``tests/fixtures/lec/`` (``*.yosys.log``), and checks the
counterexample distinguishes by re-evaluating the two tiny gate models in pure
Python. The live end-to-end test is guarded by ``shutil.which("yosys")``.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mandalathread.lec import build_lec_script, parse_lec_log, run_lec

FIX = Path(__file__).parent / "fixtures" / "lec"


# --- The two boolean models the netlists implement, in pure Python. ----------
# The counterexample is only meaningful if it makes these two disagree; a vector
# that doesn't is itself a bug in the LEC flow, so the test asserts it does.
def _rtl_model(a: int, b: int, c: int) -> int:
    """Reference RTL: y = (a & b) | c  (aoi.v / aoi_netlist_clean.v)."""
    return (a & b) | c


def _mutant_model(a: int, b: int, c: int) -> int:
    """Mutant netlist: leading AND swapped for OR -> y = (a | b) | c."""
    return (a | b) | c


def test_clean_fixture_proves_equivalent_silently():
    log = (FIX / "clean.yosys.log").read_text()
    result = parse_lec_log(log, top="aoi")
    assert result.conclusive
    assert result.equivalent is True
    assert result.counterexample is None  # no false-positive divergence
    assert result.error == ""


def test_mutant_fixture_reports_not_equivalent_with_counterexample():
    log = (FIX / "mutant.yosys.log").read_text()
    result = parse_lec_log(log, top="aoi")
    assert result.conclusive
    assert result.equivalent is False
    assert result.counterexample is not None
    # The vector is design inputs only — the miter `trigger` signal is stripped.
    assert set(result.counterexample) == {"in_a", "in_b", "in_c"}
    assert "trigger" not in result.counterexample
    assert all(v in (0, 1) for v in result.counterexample.values())


def test_counterexample_actually_distinguishes_the_two_models():
    """The core of the oracle: 'not equivalent' is too weak — the returned
    vector must drive the RTL and the mutant netlist to *different* outputs."""
    log = (FIX / "mutant.yosys.log").read_text()
    result = parse_lec_log(log, top="aoi")
    cex = result.counterexample
    assert cex is not None

    # Map yosys's port names (in_a/in_b/in_c) back to model args.
    a, b, c = cex["in_a"], cex["in_b"], cex["in_c"]
    rtl_out = _rtl_model(a, b, c)
    mutant_out = _mutant_model(a, b, c)
    assert rtl_out != mutant_out, (
        f"counterexample {cex} does NOT distinguish the models "
        f"(both -> {rtl_out}); a non-distinguishing counterexample is a bug"
    )


def test_models_actually_differ_somewhere_and_agree_elsewhere():
    """Sanity-anchor the oracle: the two models are genuinely different
    functions (so the mutant is a real fault) but not trivially so."""
    rows = [
        (a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)
    ]
    diffs = [(a, b, c) for (a, b, c) in rows
             if _rtl_model(a, b, c) != _mutant_model(a, b, c)]
    # They differ exactly when (a ^ b) & ~c: (0,1,0) and (1,0,0).
    assert diffs == [(0, 1, 0), (1, 0, 0)]


def test_no_verdict_is_inconclusive_not_false():
    """A log with no proof line yields equivalent=None (conclusive is False) —
    distinct from a definitive not-equivalent verdict."""
    result = parse_lec_log("ERROR: read_verilog failed\n", top="aoi")
    assert result.equivalent is None
    assert result.conclusive is False
    assert result.error


def test_build_lec_script_shape():
    script = build_lec_script(FIX / "aoi.v", FIX / "aoi_netlist_clean.v", "aoi")
    assert "rename aoi gold" in script
    assert "rename aoi gate" in script
    assert "miter -equiv -make_assert gold gate miter" in script
    assert "sat -prove-asserts" in script


# --- Live end-to-end (only where yosys is actually installed). ---------------
yosys_missing = shutil.which("yosys") is None


@pytest.mark.skipif(yosys_missing, reason="yosys not on PATH (nix-only)")
def test_live_lec_clean_and_mutant_match_fixtures():
    clean = run_lec(FIX / "aoi.v", FIX / "aoi_netlist_clean.v", "aoi")
    assert clean.equivalent is True
    assert clean.counterexample is None

    mutant = run_lec(FIX / "aoi.v", FIX / "aoi_netlist_mutant.v", "aoi")
    assert mutant.equivalent is False
    assert mutant.counterexample is not None
    a, b, c = (mutant.counterexample[k] for k in ("in_a", "in_b", "in_c"))
    assert _rtl_model(a, b, c) != _mutant_model(a, b, c)
