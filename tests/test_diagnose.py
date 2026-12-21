"""`mandalathread diagnose`: explain a failed LibreLane run from its run directory.

The run directories are built per test by tests/librelane_runs.py; see its
docstring for which parts follow LibreLane 3.0.4's source and which are
illustrative. No LibreLane, PDK or Nix is needed.
"""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

import pytest

from mandalathread import diagnose as dg
from mandalathread.cli import main

sys.path.insert(0, str(Path(__file__).resolve().parent))
import librelane_runs  # noqa: E402


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    return librelane_runs.make_all(tmp_path_factory.mktemp("runs"))


# ------------------------------------------------------------ error.log parser

class TestParseErrorLog:
    def test_deferred_checker_lines(self):
        p = dg.parse_error_log("12 Magic DRC errors found. - deferred\n"
                               "3 LVS errors found. - deferred\n")
        assert [(c.check, c.value, c.deferred, c.config_var) for c in p["checks"]] == [
            ("Checker.MagicDRC", 12.0, True, "ERROR_ON_MAGIC_DRC"),
            ("Checker.LVS", 3.0, True, "ERROR_ON_LVS_ERROR"),
        ]

    def test_immediate_checker_line(self):
        c = dg.parse_error_log("2 Lint errors found.\n")["checks"][0]
        assert c.check == "Checker.LintErrors" and not c.deferred

    def test_decimal_value_and_long_description(self):
        text = ("1.5 power grid violations (as reported by OpenROAD PSM- you may "
                "ignore these if LVS passes) found. - deferred\n")
        c = dg.parse_error_log(text)["checks"][0]
        assert c.check == "Checker.PowerGridViolations" and c.value == 1.5

    def test_unknown_description_is_not_a_check(self):
        p = dg.parse_error_log("4 mystery things found.\n")
        assert p["checks"] == [] and p["other"] == ["4 mystery things found."]

    def test_openroad_alerts(self):
        p = dg.parse_error_log("[GRT-0116] Global routing finished with congestion.\n"
                               "[DRT-0305] Net x has an issue.\n")
        assert [a["code"] for a in p["alerts"]] == ["GRT-0116", "DRT-0305"]

    def test_subprocess_block(self):
        text = ("Subprocess had a non-zero exit.\n"
                "Last 2 line(s):\nfoo\n[bar] not an alert here\n\n"
                "Full log file: 'runs/x/05-yosys-synthesis/yosys-synthesis.log'\n"
                "[GPL-0302] after the block\n")
        p = dg.parse_error_log(text)
        assert p["subprocess_log"] == "runs/x/05-yosys-synthesis/yosys-synthesis.log"
        assert p["subprocess_tail"] == "foo\n[bar] not an alert here"
        assert [a["code"] for a in p["alerts"]] == ["GPL-0302"]
        assert p["other"] == ["Subprocess had a non-zero exit."]

    def test_empty(self):
        p = dg.parse_error_log("")
        assert p["checks"] == [] and p["alerts"] == [] and p["subprocess_log"] is None


# ------------------------------------------------------------- run directories

class TestDiagnose:
    def test_clean(self, runs):
        d = dg.diagnose(runs["clean"])
        assert d.state == "clean" and not d.failed and d.checks == []

    def test_deferred_drc_and_lvs(self, runs):
        d = dg.diagnose(runs["drc_lvs_deferred"])
        assert d.state == "failed_checks"
        assert [c.check for c in d.checks] == ["Checker.MagicDRC", "Checker.LVS"]
        assert d.failed_step is None  # every step finished
        assert "MagicDRC (12)" in d.headline and "LVS (3)" in d.headline

    def test_timing_from_metrics_respects_corner_wildcards(self, runs):
        d = dg.diagnose(runs["timing_deferred"])
        assert d.state == "failed_checks"
        [c] = d.checks
        assert c.check == "Checker.SetupViolations"
        # TIMING_VIOLATION_CORNERS is ['*tt*'] in the real spm config, so the
        # ss-corner violations warn but do not fail the flow.
        assert c.corners == ["nom_tt_025C_1v80"]
        assert d.recipe  # the iterate loop's setup recipe applies

    def test_placement_abort(self, runs):
        d = dg.diagnose(runs["placement_abort"])
        assert d.state == "aborted"
        assert d.failed_step == "21-openroad-globalplacement"
        assert d.failed_step_id == "OpenROAD.GlobalPlacement"
        assert d.flow_error_kind == "placement_overflow"
        assert d.proposed_config == {"FP_CORE_UTIL": 55}
        assert d.subprocess_log.endswith("openroad-globalplacement.log")
        assert "child process exited abnormally" in d.subprocess_tail

    def test_failed_step_is_the_unfinished_one_not_the_last(self, runs, tmp_path):
        import shutil

        run = shutil.copytree(runs["placement_abort"], tmp_path / "r")
        later = run / "99-later-dir"
        later.mkdir()
        (later / "state_in.json").write_text("{}")
        (later / "state_out.json").write_text("{}")
        assert dg.diagnose(run).failed_step == "21-openroad-globalplacement"

    def test_non_deferred_checker_abort(self, runs):
        d = dg.diagnose(runs["lint_abort"])
        assert d.state == "aborted"
        assert d.failed_step_id == "Checker.LintErrors"
        assert d.checks[0].check == "Checker.LintErrors"

    def test_not_a_run(self, tmp_path):
        assert dg.diagnose(tmp_path).state == "not_a_run"
        assert dg.diagnose(tmp_path / "missing").state == "not_a_run"


class TestWildcards:
    @pytest.mark.parametrize("corner,wild,ok", [
        ("nom_tt_025C_1v80", ["*tt*"], True),
        ("nom_ss_100C_1v60", ["*tt*"], False),
        ("nom_ss_100C_1v60", ["*"], True),
        ("nom_ss_100C_1v60", [""], False),
        ("nom_ss_100C_1v60", ["*", "!*ss*"], False),
    ])
    def test_match(self, corner, wild, ok):
        assert dg._wildcard_match(corner, wild) is ok


# -------------------------------------------------------------------- output

class TestOutput:
    def test_markdown_has_headline_table_and_proposal(self, runs):
        md = dg.to_markdown(dg.diagnose(runs["drc_lvs_deferred"]))
        assert md.startswith("### ❌ LibreLane run: The flow ran to the end")
        assert "| Checker.MagicDRC | 12 |  | `ERROR_ON_MAGIC_DRC` |" in md
        md = dg.to_markdown(dg.diagnose(runs["placement_abort"]))
        assert '"FP_CORE_UTIL": 55' in md and "<details>" in md

    def test_annotation_is_one_line(self, runs):
        a = dg.github_annotation(dg.diagnose(runs["placement_abort"]))
        assert a.startswith("::error title=LibreLane::") and "\n" not in a
        assert dg.github_annotation(dg.diagnose(runs["clean"])).startswith("::notice")


class TestCli:
    @pytest.mark.parametrize("case,code", [
        ("clean", 0), ("drc_lvs_deferred", 1), ("placement_abort", 1)])
    def test_exit_codes(self, runs, case, code, capsys):
        assert main(["diagnose", str(runs[case])]) == code
        out = json.loads(capsys.readouterr().out)
        assert out["state"] in ("clean", "failed_checks", "aborted")

    def test_not_a_run_is_2(self, tmp_path, capsys):
        assert main(["diagnose", str(tmp_path)]) == 2

    def test_github_writes_step_summary(self, runs, tmp_path, monkeypatch, capsys):
        summary = tmp_path / "summary.md"
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
        main(["diagnose", str(runs["placement_abort"]), "--github",
              "--format", "markdown"])
        out = capsys.readouterr().out
        assert "::error title=LibreLane::" in out
        assert summary.read_text().startswith("### ❌")

    def test_latest(self, runs, tmp_path, capsys):
        import shutil

        shutil.copytree(runs["clean"], tmp_path / "runs" / "RUN_2026-01-01")
        assert main(["diagnose", str(tmp_path), "--latest"]) == 0


# --------------------------------------------- the table vs LibreLane's source

def _librelane_checker_py() -> Path | None:
    env = (os.environ.get("MANDALATHREAD_LIBRELANE_SRC")
           or os.environ.get("LIBRELANE_REPO"))
    if env:
        p = Path(env) / "librelane" / "steps" / "checker.py"
        return p if p.exists() else None
    try:
        import librelane.steps.checker as mod  # type: ignore[import-not-found]
    except ImportError:
        return None
    return Path(mod.__file__)


@pytest.mark.skipif(_librelane_checker_py() is None,
                    reason="no LibreLane source (set MANDALATHREAD_LIBRELANE_SRC or "
                    "LIBRELANE_REPO to a checkout)")
def test_checker_table_matches_librelane_source():
    tree = ast.parse(_librelane_checker_py().read_text())
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        attrs, error_var = {}, None
        for stmt in node.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
                name = stmt.targets[0].id
                if isinstance(stmt.value, ast.Constant):
                    attrs[name] = stmt.value.value
                elif (name == "error_on_var" and isinstance(stmt.value, ast.Call)
                      and stmt.value.args
                      and isinstance(stmt.value.args[0], ast.Constant)):
                    error_var = stmt.value.args[0].value
        if "metric_description" in attrs and "id" in attrs:
            found[attrs["metric_description"]] = (
                attrs["id"], attrs["metric_name"], error_var)
    assert found == dg.CHECKERS
