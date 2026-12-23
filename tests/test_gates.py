"""The gate table evaluates a run the way LibreLane's checkers do."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import pytest
from captured_runs import RUNS

from mandalathread import gates as gt


def _run(name):
    f = json.loads((RUNS / f"{name}.json").read_text())
    return json.loads(f["final/metrics.json"]), json.loads(f["resolved.json"])


def _by_check(metrics, resolved):
    return {r.check: r for r in gt.evaluate(metrics, resolved)}


def test_clean_run_keeps_unenforced_corner_violations_as_warnings():
    metrics, resolved = _run("clean")
    setup = _by_check(metrics, resolved)["Checker.SetupViolations"]
    assert setup.status == gt.WARN
    assert setup.corners == [] and all("_ss_" in c for c in setup.other_corners)
    assert gt.verdict(gt.evaluate(metrics, resolved)) == gt.CLEAN


def test_setup_failure_is_at_the_enforced_corners_only():
    metrics, resolved = _run("setup_deferred")
    setup = _by_check(metrics, resolved)["Checker.SetupViolations"]
    assert setup.status == gt.FAIL
    assert all("_tt_" in c for c in setup.corners) and len(setup.corners) == 3
    # The all-corner slack is far worse; the enforced one is what failed the run.
    assert setup.worst_slack_ns == pytest.approx(-1.123, abs=1e-3)
    assert metrics["timing__setup__ws"] < setup.worst_slack_ns


@pytest.mark.parametrize("metric,check", [
    (g.metric, g.check) for g in gt.GATES
    if not g.timing and g.check not in ("Checker.WireLength", "Checker.LintWarnings")])
def test_every_count_gate_makes_a_run_unclean(metric, check):
    """classify used to call a run with XOR, PDN, pin or hold errors clean."""
    metrics, resolved = _run("clean")
    metrics[metric] = 2
    results = gt.evaluate(metrics, resolved)
    assert next(r for r in results if r.check == check).status == gt.FAIL
    assert gt.verdict(results) == gt.VIOLATIONS


def test_waived_is_still_a_violation():
    metrics, resolved = _run("clean")
    metrics["design__lvs_error__count"] = 4
    resolved["ERROR_ON_LVS_ERROR"] = False
    results = gt.evaluate(metrics, resolved)
    assert next(r for r in results if r.check == "Checker.LVS").status == gt.WAIVED
    assert gt.verdict(results) == gt.VIOLATIONS


def test_shuttle_switches_backed_by_a_second_check_are_only_warnings():
    metrics, resolved = _run("clean")
    metrics.update(magic__drc_error__count=9, klayout__drc_error__count=0,
                   design__power_grid_violation__count=3)
    resolved.update(ERROR_ON_MAGIC_DRC=False, ERROR_ON_PDN_VIOLATIONS=False)
    by = _by_check(metrics, resolved)
    assert by["Checker.MagicDRC"].status == by["Checker.PowerGridViolations"].status == gt.WARN
    del metrics["klayout__drc_error__count"]  # nothing vouches for Magic any more
    assert _by_check(metrics, resolved)["Checker.MagicDRC"].status == gt.WAIVED


@pytest.mark.parametrize("drop", [
    "design__lvs_error__count", "timing__hold_vio__count", "magic__drc_error__count"])
def test_missing_evidence_is_not_a_pass(drop):
    metrics, resolved = _run("clean")
    metrics = {k: v for k, v in metrics.items()
               if not k.startswith((drop, "klayout__drc"))}
    results = gt.evaluate(metrics, resolved)
    assert gt.verdict(results) == gt.INCOMPLETE
    assert gt.missing_evidence(results)
    assert gt.verdict(gt.evaluate({}, {})) == gt.INCOMPLETE


def test_wildcard_that_matches_nothing_fails_like_librelane():
    metrics, resolved = _run("clean")
    resolved["SETUP_VIOLATION_CORNERS"] = ["*typ*"]
    r = _by_check(metrics, resolved)["Checker.SetupViolations"]
    assert r.status == gt.FAIL and "matches no corner" in r.note


@pytest.mark.parametrize("kind", ["setup", "hold"])
def test_switching_a_timing_check_off_is_a_waiver(kind):
    metrics, resolved = _run("setup_deferred")
    metrics[f"timing__{kind}_vio__count__corner:nom_tt_025C_1v80"] = 5
    resolved[f"{kind.upper()}_VIOLATION_CORNERS"] = [""]  # LibreLane then checks nothing
    r = _by_check(metrics, resolved)[f"Checker.{kind.title()}Violations"]
    assert r.status == gt.WAIVED and "nom_tt_025C_1v80" in r.corners
    assert gt.verdict(gt.evaluate(metrics, resolved)) == gt.VIOLATIONS


@pytest.mark.parametrize("config,kind,corner", [
    ({"TIMING_VIOLATION_CORNERS": [""]}, "setup", "nom_tt_025C_1v80"),
    ({"SETUP_VIOLATION_CORNERS": ["*ff*"]}, "setup", "nom_tt_025C_1v80"),
    ({"HOLD_VIOLATION_CORNERS": ["*tt*"]}, "hold", "max_ff_n40C_1v95"),
])
def test_narrowing_a_timing_check_is_a_waiver(config, kind, corner):
    metrics, resolved = _run("clean")
    metrics |= {f"timing__{kind}_vio__count__corner:{corner}": 5,
                f"timing__{kind}__ws__corner:{corner}": -3.0,
                "timing__setup_vio__count__corner:max_ff_n40C_1v95": 0,
                "timing__hold_vio__count__corner:nom_tt_025C_1v80": 0} | (
                {f"timing__{kind}_vio__count__corner:{corner}": 5})
    r = _by_check(metrics, resolved | config)[f"Checker.{kind.title()}Violations"]
    assert r.status == gt.WAIVED and corner in r.corners and r.worst_slack_ns == -3.0
    assert gt.verdict(gt.evaluate(metrics, resolved | config)) == gt.VIOLATIONS


def test_timing_without_a_final_analysis_is_not_evidence():
    metrics, resolved = _run("clean")
    results = gt.evaluate(metrics, resolved | {"RUN_MCSTA": False})
    assert gt.verdict(results) == gt.INCOMPLETE
    assert "setup violations" in gt.missing_evidence(results)


def test_corner_match_supports_exclusion():
    assert gt.corner_match("nom_tt_025C", ["*tt*"])
    assert not gt.corner_match("nom_tt_025C", ["*", "!*tt*"])
    assert not gt.corner_match("nom_tt_025C", [""])  # LibreLane's "no corner"


def test_infinite_slack_sentinel_is_ignored():
    m = {"timing__setup__ws__corner:nom_tt": 1.7976931348623157e308}
    assert gt.worst_slack(m, "setup", {}) is None


def _checker_py() -> Path | None:
    env = os.environ.get("MANDALATHREAD_LIBRELANE_SRC") or os.environ.get("LIBRELANE_REPO")
    if env:
        p = Path(env) / "librelane" / "steps" / "checker.py"
        return p if p.exists() else None
    try:
        import librelane.steps.checker as mod  # type: ignore[import-not-found]
    except ImportError:
        return None
    return Path(mod.__file__)


@pytest.mark.skipif(_checker_py() is None,
                    reason="set LIBRELANE_REPO or MANDALATHREAD_LIBRELANE_SRC to a checkout")
def test_table_matches_librelane_source():
    found = {}
    for node in ast.parse(_checker_py().read_text()).body:
        if not isinstance(node, ast.ClassDef):
            continue
        attrs, error_var = {}, None
        for stmt in node.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
                name = stmt.targets[0].id
                if isinstance(stmt.value, ast.Constant):
                    attrs[name] = stmt.value.value
                elif (name == "error_on_var" and isinstance(stmt.value, ast.Call)
                      and stmt.value.args and isinstance(stmt.value.args[0], ast.Constant)):
                    error_var = stmt.value.args[0].value
        if "metric_description" in attrs and "id" in attrs:
            found[attrs["id"]] = (attrs["metric_name"], attrs["metric_description"], error_var)
    ours = {g.check: (g.metric, g.description, g.control) for g in gt.GATES if not g.timing}
    # LibreLane declares this switch but its step never reads it.
    ours["Checker.LintTimingConstructs"] = (
        *ours["Checker.LintTimingConstructs"][:2], "ERROR_ON_LINTER_TIMING_CONSTRUCTS")
    assert ours == found
