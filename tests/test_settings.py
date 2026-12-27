"""The author's own settings as a cause: the table, the core, and custom SDC files."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from mandalathread import settings as st
from mandalathread import targets as tg

SKY = {"PDK": "sky130A", "meta": {"librelane_version": "3.0.4"}}


def generic(tmp_path=None, text=None):
    if text is not None:
        (tmp_path / "config.yaml").write_text(text)
    return tg.Target(tg.GENERIC, tmp_path, fixed_die=True)


def keys(found):
    return [c.key for c in found]


def test_only_a_change_that_does_harm_counts(tmp_path):
    t = generic(tmp_path, "GRT_ADJUSTMENT: 0.1\nDRT_OPT_ITERS: 1\nRUN_CTS: true\n")
    r = SKY | {"GRT_ADJUSTMENT": 0.1, "DRT_OPT_ITERS": 1, "RUN_CTS": True}
    assert keys(st.changed(r, t)) == ["DRT_OPT_ITERS"]
    assert st.changed(r, t, st.POWER) == []
    assert keys(st.changed(r | {"GRT_ADJUSTMENT": 0.9}, t, st.ROUTE)) == ["GRT_ADJUSTMENT"]


def test_a_value_the_config_file_does_not_name_is_not_the_authors(tmp_path):
    # a PDK or a newer LibreLane may have another default
    r = SKY | {"DRT_OPT_ITERS": 1}
    assert st.changed(r, generic(tmp_path, "PDK: sky130A\n")) == []
    assert keys(st.changed(r, generic())) == ["DRT_OPT_ITERS"]  # no file to ask
    assert st.changed(r | {"meta": {"librelane_version": "3.1.0"}}, generic()) == []
    assert st.changed(SKY | {"IO_DELAY_CONSTRAINT": 80}, generic()) == []  # the PDK's to set


def test_an_old_name_counts_as_the_new_one(tmp_path):
    t = generic(tmp_path, "IO_PCT: 80\n")
    assert keys(st.changed(SKY | {"IO_DELAY_CONSTRAINT": 80}, t)) == ["IO_DELAY_CONSTRAINT"]


@pytest.mark.parametrize("pdk, value, harm", [
    ("sky130A", [0.99, 0, 0, 0, 0, 0], False), ("sky130A", [0.99, 0.9, 0, 0, 0, 0], True),
    ("gf180mcuD", [0, 0, 0, 0, 0], False), ("gf180mcuD", [0.99, 0, 0, 0, 0], True),
    ("ihp-sg13g2", [0] * 7, False), ("unknown", [1] * 6, False)])
def test_layer_adjustments_have_a_usual_value_per_pdk(tmp_path, pdk, value, harm):
    t = generic(tmp_path, "GRT_LAYER_ADJUSTMENTS: []\n")
    assert bool(st.changed({"PDK": pdk, "GRT_LAYER_ADJUSTMENTS": value}, t)) is harm


@pytest.mark.parametrize("value, harm", [("met5", False), ("met3", True), ("odd", False)])
def test_layers_are_compared_by_height(tmp_path, value, harm):
    t = generic(tmp_path, "RT_MAX_LAYER: met3\n")
    assert bool(st.changed(SKY | {"RT_MAX_LAYER": value}, t)) is harm


def test_what_a_shuttle_template_sets_is_not_the_authors(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "config.json").write_text(
        '{\n"TOP_MARGIN_MULT": 1,\n"FP_PDN_VPITCH": 38.87,\n"GRT_ALLOW_CONGESTION": 1,\n'
        '"RT_MAX_LAYER": "met4"\n}\n')
    t = tg.Target(tg.TINYTAPEOUT, tmp_path, fixed_die=True, die_locked=True)
    r = SKY | {"TOP_MARGIN_MULT": 1, "PDN_VPITCH": 1000, "GRT_ALLOW_CONGESTION": True,
               "RT_MAX_LAYER": "met4"}
    assert st.changed(r, t) == []
    assert keys(st.changed(r | {"TOP_MARGIN_MULT": 4}, t)) == ["TOP_MARGIN_MULT"]


def test_going_back_never_turns_a_check_off():
    for s in st.SETTINGS:
        assert not s.key.startswith("ERROR_ON_") and "VIOLATION_CORNERS" not in s.key
        if s.key.startswith("RUN_"):
            assert s.usual is True and s.worse == st.OFF


BOX = {"design__die__bbox": "0.0 0.0 160.0 100.0"}


def test_core_lost_to_margins(tmp_path):
    t = generic(tmp_path, "TOP_MARGIN_MULT: 15\nBOTTOM_MARGIN_MULT: 15\n")
    r = SKY | {"TOP_MARGIN_MULT": 15, "BOTTOM_MARGIN_MULT": 15, "LEFT_MARGIN_MULT": 12,
               "RIGHT_MARGIN_MULT": 12}
    m = BOX | {"design__core__bbox": "5.52 40.8 154.1 57.12"}
    loss = st.usual_core(r, m, t)
    assert loss.keys == ["TOP_MARGIN_MULT", "BOTTOM_MARGIN_MULT"]
    assert loss.usual_um2 / loss.now_um2 == pytest.approx(4.7, abs=0.2)
    # with FP_SIZING relative the die grows instead
    t.fixed_die = False
    assert st.usual_core(r, m, t) is None


def test_core_lost_to_core_area_and_a_small_loss_is_none(tmp_path):
    t = generic(tmp_path, "CORE_AREA: [6, 11, 80, 50]\n")
    r = SKY | {"CORE_AREA": [6, 11, 80, 50]}
    loss = st.usual_core(r, BOX | {"design__core__bbox": "6 11 80 50"}, t)
    assert loss.keys == ["CORE_AREA"] and loss.now_um2 == 74 * 39
    assert st.usual_core(r, BOX | {"design__core__bbox": "6 11 154 89"}, t) is None
    assert st.usual_core(r, {}, t) is None


# ----------------------------------------------------------------- SDC files

def test_sdc_numbers_variables_and_continued_lines():
    c = st.parse_sdc("# create_clock -period 1\nset p 12.5\ncreate_clock [get_ports clk] \\\n"
                     "  -name clk -period $p\nset_clock_uncertainty -hold 0.4 [get_clocks clk]\n"
                     "set_input_delay 2.0 -clock clk [all_inputs]\n", "a.sdc")
    assert (c.period, c.clocks, c.follows_config, c.delays_follow) == (12.5, 1, False, False)
    assert (c.setup_uncertainty, c.hold_uncertainty) == (0.0, 0.4)


def test_sdc_that_reads_the_settings():
    c = st.parse_sdc("create_clock [get_ports clk] -period $::env(CLOCK_PERIOD)\n"
                     "set d [expr $::env(CLOCK_PERIOD) * 0.2]\nset_output_delay $d [all_outputs]\n"
                     "set_clock_uncertainty $::env(CLOCK_UNCERTAINTY_CONSTRAINT) [all_clocks]\n", "a")
    assert c.period is None and c.follows_config and c.delays_follow
    assert st.reaches_timing("CLOCK_UNCERTAINTY_CONSTRAINT", c)
    assert not st.reaches_timing("IO_DELAY_CONSTRAINT", c)
    assert st.reaches_timing("RUN_CTS", c) and not st.reaches_timing("IO_DELAY_CONSTRAINT", None)


@pytest.mark.parametrize("line, wide", [
    ("set_false_path -from [get_clocks clk]", True),
    ("set_false_path -from [get_ports rst_n]", False),
    ("set_false_path -from [get_clocks a] -to [get_clocks b]", False)])
def test_only_a_false_path_from_the_whole_clock_is_too_wide(line, wide):
    assert bool(st.parse_sdc(line, "a").false_from_clock) is wide


def test_signoff_that_asks_for_more_than_place_and_route_did(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "so.sdc").write_text(
        "create_clock [get_ports clk] -period 2.5\nset_clock_uncertainty 0.8 [get_clocks clk]\n")
    # the run was made in a container, so the recorded path is another one
    r = SKY | {"CLOCK_PERIOD": 20, "CLOCK_UNCERTAINTY_CONSTRAINT": 0.25,
               "SIGNOFF_SDC_FILE": "/work/repo/src/so.sdc"}
    gap = st.stricter_signoff(r, tmp_path, st.SETUP)
    assert gap.ns == pytest.approx(18.05) and "2.5 ns" in gap.what[0] and "20 ns" in gap.what[0]
    assert st.stricter_signoff(r, tmp_path, st.HOLD).ns == pytest.approx(0.55)
    same = r | {"PNR_SDC_FILE": r["SIGNOFF_SDC_FILE"]}
    assert st.stricter_signoff(same, tmp_path, st.SETUP) is None
    assert st.stricter_signoff(r | {"SIGNOFF_SDC_FILE": "/gone.sdc"}, tmp_path, st.SETUP) is None


def test_a_recorded_path_never_leads_out_of_the_project(tmp_path):
    outside = tmp_path / "secret.sdc"
    outside.write_text("create_clock -period 1\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "link.sdc").symlink_to(outside)
    for p in (str(outside), "../secret.sdc", str(repo / "link.sdc"), "", None, 3, "a\0b"):
        assert st.find_file(p, repo) is None
    (repo / "ok.sdc").write_text("")
    assert st.find_file("/work/x/ok.sdc", repo) == repo.resolve() / "ok.sdc"


# --------------------------------------------------------------- power straps

LEF = "MACRO m\n  CLASS BLOCK ;\n  SIZE 161.000 BY 111.520 ;\nEND m\n"


@pytest.mark.parametrize("offset, pitch, missed", [(16.65, 153.18, True), (10, 40, False)])
def test_a_macro_between_two_straps(tmp_path, offset, pitch, missed):
    (tmp_path / "m.lef").write_text(LEF)
    r = SKY | {"PDN_HOFFSET": offset, "PDN_HPITCH": pitch, "PDN_HWIDTH": 1.6, "PDN_HSPACING": 1.7,
               "MACROS": {"m": {"lef": ["/w/m.lef"], "instances": {
                   "u": {"location": [70, 70], "orientation": "N"}}}}}
    found = st.missed_macro(r, {"design__core__bbox": "5.52 10.88 294.4 239.36"}, tmp_path)
    assert (found is not None) is missed
    if found:
        assert found.instance == "u" and found.top == pytest.approx(181.52)


# ------------------------------------------------------- against the real thing

def _librelane() -> Path | None:
    env = os.environ.get("MANDALATHREAD_LIBRELANE_SRC") or os.environ.get("LIBRELANE_REPO")
    p = Path(env) / "librelane" if env else None
    return p if p and p.is_dir() else None


@pytest.mark.skipif(_librelane() is None,
                    reason="set LIBRELANE_REPO or MANDALATHREAD_LIBRELANE_SRC to a checkout")
def test_table_matches_librelane_source():
    found = {}
    for f in _librelane().rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Variable" and n.args \
                    and isinstance(n.args[0], ast.Constant):
                kw = {k.arg: k.value for k in n.keywords}
                default = kw.get("default")
                found[n.args[0].value] = (
                    default.value if isinstance(default, ast.Constant) else None,
                    "pdk" in kw)
    for s in st.SETTINGS:
        assert s.key in found, s.key
        default, pdk = found[s.key]
        assert s.pdk == pdk, s.key
        if not pdk:
            assert s.usual == default, s.key


# ------------------------------------- what an independent review found (2026-12-25)

def test_a_layer_adjustment_of_zero_means_the_global_one():
    r = SKY | {"GRT_ADJUSTMENT": 0.3}
    fewer = r | {"GRT_LAYER_ADJUSTMENTS": [0.99, 0.1, 0.1, 0.1, 0.1, 0.1]}
    t = generic()
    t_keys = {c.key for c in st.changed(fewer | {"GRT_ADJUSTMENT": 0.9}, t, st.ROUTE)}
    assert t_keys == set()  # every layer has its own value, and more tracks than usual


def test_the_routers_real_limit_is_what_counts(tmp_path):
    t = generic(tmp_path, "GRT_LAYER_ADJUSTMENTS: []\nGRT_ADJUSTMENT: 0.9\n")
    layers = [0.99, 0.1, 0.1, 0.1, 0.1, 0.1]
    r = SKY | {"GRT_ADJUSTMENT": 0.9, "GRT_LAYER_ADJUSTMENTS": layers}
    assert st.changed(r, t) == []
    assert keys(st.changed(r | {"GRT_LAYER_ADJUSTMENTS": [0.99, 0, 0, 0, 0, 0]}, t)) == [
        "GRT_ADJUSTMENT"]
    assert keys(st.changed(r | {"GRT_ADJUSTMENT": 0.3, "GRT_LAYER_ADJUSTMENTS": [0.99, 0.8] + [0] * 4},
                           t)) == ["GRT_LAYER_ADJUSTMENTS"]


def test_what_the_wafer_space_template_sets(tmp_path):
    t = generic(tmp_path, "GRT_ALLOW_CONGESTION: true\nPL_RESIZER_HOLD_SLACK_MARGIN: 0.35\n")
    t.key = tg.WAFER_SPACE
    r = {"PDK": "gf180mcuD", "GRT_ALLOW_CONGESTION": True, "PL_RESIZER_HOLD_SLACK_MARGIN": 0.35}
    assert st.changed(r, t) == []


def test_an_uncertainty_we_cannot_read_is_not_zero(tmp_path):
    (tmp_path / "so.sdc").write_text("create_clock [get_ports clk] -period 20\n"
                                     "set_clock_uncertainty 0.25 [get_clocks clk]\n")
    p = tmp_path / "pnr.sdc"
    r = SKY | {"CLOCK_PERIOD": 20, "CLOCK_UNCERTAINTY_CONSTRAINT": 0.25,
               "PNR_SDC_FILE": "/w/pnr.sdc", "SIGNOFF_SDC_FILE": "/w/so.sdc"}
    clock = "create_clock [get_ports clk] -period 20\n"
    for text in (clock + "set_clock_uncertainty $::env(SYNTH_CLOCK_UNCERTAINTY) [all_clocks]\n",
                 "source $::env(SCRIPTS_DIR)/base.sdc\n",
                 clock + "set_clock_uncertainty [expr 0.1 * $x] [all_clocks]\n"):
        p.write_text(text)
        assert st.stricter_signoff(r, tmp_path, st.HOLD) is None, text
    p.write_text(clock)
    assert st.stricter_signoff(r, tmp_path, st.HOLD).ns == 0.25


@pytest.mark.parametrize("name, text, differs", [
    ("config.yaml", "# new comment\nCLOCK_PERIOD: 20.0\nDIE_AREA: [0, 0, 1, 1]\n", []),
    ("config.yaml", "CLOCK_PERIOD: 10\nVERILOG_FILES: dir::src/*.v\nX_Y: 1\n", ["CLOCK_PERIOD", "X_Y"]),
    ("config.yaml", "QUIT_ON_TR_DRC: false\nSDC_FILE: a.sdc\nIO_PCT: 20\npdk::sky130*:\n  A_B: 1\n", []),
    ("config.json", '{"//": "x", "CLOCK_PERIOD": 20, "X_Y": 1}', []),  # only a warning in JSON
    ("config.json", '{"CLOCK_PERIOD": 5}', ["CLOCK_PERIOD"]), ("config.json", "[[", [])])
def test_config_drift(tmp_path, name, text, differs):
    (tmp_path / name).write_text(text)
    run = {"CLOCK_PERIOD": 20, "DIE_AREA": [0, 0, 1, 1], "VERILOG_FILES": ["/w/a.v"],
           "IO_DELAY_CONSTRAINT": 20}
    assert st.config_drift(tmp_path / name, run) == differs


@pytest.mark.skipif(_librelane() is None,
                    reason="set LIBRELANE_REPO or MANDALATHREAD_LIBRELANE_SRC to a checkout")
def test_every_old_name_is_known():
    from mandalathread.edits import OLD_NAMES
    ours = {o for olds in OLD_NAMES.values() for o in olds} | st._MORE_OLD_NAMES
    for f in _librelane().rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.keyword) and n.arg == "deprecated_names":
                for e in getattr(n.value, "elts", []):
                    old = (e.elts[0] if isinstance(e, ast.Tuple) else e).value
                    assert old in ours or old.startswith(("QUIT_ON_", "FP_PDN_")), old


def test_a_name_that_librelane_3_1_renamed_is_no_change(tmp_path):
    (tmp_path / "config.yaml").write_text("DRT_THREADS: 4\n")
    for run in ({"OPENROAD_THREADS": 4}, {"DRT_THREADS": 4}):
        assert st.config_drift(tmp_path / "config.yaml", run) == []


def test_margins_beside_a_pad_ring_are_not_questioned(tmp_path):
    t = generic(tmp_path, "TOP_MARGIN_MULT: 40\n")
    r = SKY | {"TOP_MARGIN_MULT": 40}
    assert keys(st.changed(r, t)) == ["TOP_MARGIN_MULT"]
    for ring in ({"PAD_WEST": ["a"]}, {"PDN_CORE_RING": True}, {"meta": {"flow": "Chip"}}):
        assert st.changed(r | ring, t) == []
