"""A project for which LibreLane made no run directory: the reason is in its own files.

What LibreLane 3.0.4 accepts and refuses here was compared with its own config loader.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import pytest

from mandalathread import diagnose as dg
from mandalathread import known_settings as ks
from mandalathread import preflight as pf
from mandalathread import runstate as rs
from mandalathread.cli import main

YAML = "DESIGN_NAME: top\nVERILOG_FILES:\n  - dir::src/a.v\nCLOCK_PERIOD: 20\nPDK: gf180mcuD\n"
JSON = {"DESIGN_NAME": "top", "VERILOG_FILES": ["dir::src/a.v"], "CLOCK_PERIOD": 20}


@pytest.fixture
def project(tmp_path):
    def make(text, name="config.yaml"):
        (tmp_path / "src").mkdir(exist_ok=True)
        (tmp_path / "src" / "a.v").write_text("module top; endmodule\n")
        (tmp_path / name).write_text(text if isinstance(text, str) else json.dumps(text, indent=1),
                                     encoding="utf-8")
        return tmp_path
    return make


def check(root, **env):
    return pf.preflight(root, env=env)


@pytest.mark.parametrize("more", [
    "", "RUN_CTS: true\n", "RUN_CTS: TRUE  # why\n", "RUN_CTS: yes\nRUN_CTS: false\n",
    "FOO_OPT_X: 1\n", '"//": note\n', "pdk::gf180*:\n  RUN_CTS: true\n", "QUIT_ON_LINTER_ERRORS: true\n",
    "DIODE_INSERTION_STRATEGY: 3\n", "PNR_SDC_FILE: dir::src/a.v\n", "RUN_CTS: expr::1 == 1\n",
    "meta:\n  version: 1\nRUN_CTS: 1\nX_Y: 3\n", "meta: {version: 1}\nRUN_CTS: 1\n",
    "FP_OBSTRUCTIONS: [[1, 2, 3, 4]]\n"])
def test_what_librelane_accepts(project, more):
    p = check(project(YAML + more))
    assert p.is_project and p.ok and not p.stoppers


@pytest.mark.parametrize("more, says, fix", [
    ("RUN_CTS: yes\n", "RUN_CTS must be true or false, not yes", "Write RUN_CTS: true."),
    ("RUN_CTS: 'off' # x\n", "RUN_CTS must be true or false, not 'off'", "Write RUN_CTS: false."),
    ("RUN_CTS: 1\n", "RUN_CTS must be true or false, not 1", "Write RUN_CTS: true."),
    ("meta:\n  version: 1\nRUN_CTS: no\n", "RUN_CTS must be true or false, not no", "false"),
    ("PDN_CFG: dir::pdn.tcl\n", "PDN_CFG points to pdn.tcl, which does not exist", "config file"),
    ("<<<<<<< HEAD\nA: 1\n", "config.yaml is not valid YAML", "Line 6 has a git merge conflict"),
])
def test_what_librelane_refuses(project, more, says, fix):
    (e,) = check(project(YAML + more)).errors
    assert says in e.message and fix in e.fix


def test_a_source_file_in_another_case(project):
    root = project(YAML.replace("src/a.v", "src/A.v"))
    if (root / "src" / "A.v").exists():
        pytest.skip("this file system ignores case")
    (e,) = check(root).errors
    assert (e.line, e.message) == (3, "VERILOG_FILES lists src/A.v, which does not exist")
    assert "The file is called a.v" in e.fix


@pytest.mark.parametrize("key, near", [("SYNTH_STRATERGY", "SYNTH_STRATEGY"), ("QQ_ZZ_WW", None)])
def test_a_name_we_do_not_know_is_a_reason_to_ask_not_an_error(project, key, near):
    p = check(project(YAML + f"{key}: 1\n"))
    (w,) = p.stoppers
    assert p.ok and w.level == pf.WARNING and w.line == 6 and key in w.message
    assert (f"Did you mean {near}?" in w.fix) if near else ("Did you mean" not in w.fix)


@pytest.mark.parametrize("change, says", [
    ({}, None), ({"RUN_CTS": 1, "X_Y": 2}, None), ({"RUN_CTS": "true"}, None),
    ({"RUN_CTS": "yes"}, 'must be true or false, not "yes"'),
    ({"meta": {"version": 2}, "RUN_CTS": 1}, "must be true or false, not 1"),
    ({"meta": {"version": 2}, "X_Y": 1}, "X_Y is not a setting"),
    ({"PNR_SDC_FILE": "dir::no.sdc"}, "no.sdc, which does not exist")])
def test_json_is_only_strict_if_it_says_so(project, change, says):
    found = check(project(JSON | change, "config.json")).stoppers
    assert [says in x.message for x in found] == ([True] if says else [])


@pytest.mark.parametrize("text, says", [
    ("\ufeff" + json.dumps(JSON), "byte order mark"), (json.dumps(JSON)[:-1] + ",}", "not valid JSON"),
    ('{"DESIGN_NAME": "a",\n<<<<<<< HEAD\n"A": 1}', "not valid JSON")])
def test_broken_json(project, text, says):
    (e,) = check(project(text, "config.json")).errors
    assert says in e.message and ("<<<" not in text or "merge conflict" in e.fix)


@pytest.mark.parametrize("env, more, bad", [
    ({"STD_CELL_LIBRARY": "sky130_fd_sc_hd"}, "", True),
    ({"STD_CELL_LIBRARY": "gf180mcu_fd_sc_mcu7t5v0"}, "", False),
    ({"STD_CELL_LIBRARY": "my_cells"}, "", False),
    ({"STD_CELL_LIBRARY": "sky130_fd_sc_hd"}, "STD_CELL_LIBRARY: gf180mcu_fd_sc_mcu7t5v0\n", False),
    ({"STD_CELL_LIBRARY": "sky130_fd_sc_hd", "PDK": "sky130A"}, "", True)])  # the config wins
def test_a_cell_library_of_another_pdk_in_the_environment(project, env, more, bad):
    p = check(project(YAML + more), **env)
    assert p.ok and [x.where for x in p.stoppers] == (["environment"] if bad else [])


def test_what_is_not_a_librelane_project(tmp_path):
    assert not check(tmp_path).is_project
    (tmp_path / "config.yaml").write_text("theme: dark\n")
    assert not check(tmp_path).is_project
    (tmp_path / "config.yaml").write_text(YAML)
    (tmp_path / "config.json").write_text(json.dumps(JSON))
    assert not check(tmp_path).is_project  # which of the two is used, we cannot know


# --------------------------------------------------------------- in diagnose

@pytest.fixture(autouse=True)
def no_library(monkeypatch):
    monkeypatch.delenv("STD_CELL_LIBRARY", raising=False)


def test_diagnose_names_the_error_that_left_no_run(project, capsys):
    root = project(YAML + "RUN_CTS: yes\n")
    for path in (root, root / "runs", root / "runs" / "gone"):
        d = dg.diagnose(path)
        assert (d.status, d.verdict) == (rs.NOT_A_RUN, "incomplete")
        assert "stops a run before it starts: RUN_CTS must be true or false, not yes (config.yaml:6)" \
            in d.headline
    assert main(["diagnose", str(root)]) == 2  # as before: there is no run
    assert "Write RUN_CTS: true." in capsys.readouterr().out
    assert "Write RUN" in dg.to_markdown(d) and d.to_dict()["preflight"]["ok"] is False


def test_diagnose_says_so_if_the_files_look_right(project, tmp_path):
    d = dg.diagnose(project(YAML))
    assert d.headline == "There is no LibreLane run here." and "last lines" in d.advice[0]
    (tmp_path / "x").mkdir()
    assert "is not a LibreLane run directory" in dg.diagnose(tmp_path / "x").headline


def test_an_info_yaml_beside_a_librelane_config(project):
    root = project(YAML)
    (root / "info.yaml").write_text("project:\n  top_module: tt_um_x\n")
    assert dg.diagnose(root).headline == "There is no LibreLane run here."
    assert "src/config.json is missing" in dg.to_text(dg.diagnose(root, target="tinytapeout"))


# ------------------------------------------------------- against the real thing

_SRC = os.environ.get("MANDALATHREAD_LIBRELANE_SRC") or os.environ.get("LIBRELANE_REPO")


@pytest.mark.skipif(not _SRC, reason="set LIBRELANE_REPO or MANDALATHREAD_LIBRELANE_SRC")
def test_every_librelane_setting_is_known():
    seen = 0
    for f in (Path(_SRC) / "librelane").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Variable" and n.args \
                    and isinstance(n.args[0], ast.Constant) and len(n.args) > 1:
                name, kind = n.args[0].value, ast.unparse(n.args[1])
                assert name in ks.NAMES, name
                assert (name in ks.SWITCHES) == (kind in ("bool", "Optional[bool]", "bool | None")), name
                seen += 1
    assert seen > 300
