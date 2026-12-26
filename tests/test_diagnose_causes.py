"""Where the doctor used to name the wrong cause, or none (fault injection, 2026-12-25).

The captured runs of tests/captured_runs.py, changed to look like the failures we
produced by hardening designs with one fault each."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from captured_runs import edit_json, edit_metrics, tinytapeout, unfinish, unpack

from mandalathread import diagnose as dg
from mandalathread import gates as gt
from mandalathread import ingest, rules
from mandalathread import runstate as rs
from mandalathread.cli import main
from mandalathread.patterns import classify

REPORTS = Path(__file__).resolve().parent / "fixtures" / "reports"


@pytest.fixture
def run(tmp_path):
    def make(name, config="PDK: sky130A\n", **resolved):
        (tmp_path / "config.yaml").write_text(config)
        r = unpack(name, tmp_path / "runs" / "RUN_1")
        if resolved:
            edit_json(r / "resolved.json", **resolved)
        return r
    return make


def names(d):
    return [f.name for f in d.fixes]


def step(r, suffix):
    return next(p for p in r.iterdir() if p.name.endswith(suffix))


def last_metrics(r, **changes):
    """Change the metrics of a run that stopped early."""
    done = [s for s in rs.step_dirs(r) if s.finished][-1].path / "state_out.json"
    state = json.loads(done.read_text())
    state["metrics"] = (state.get("metrics") or {}) | changes
    done.write_text(json.dumps(state))


def stop_at(r, slug, error=""):
    """Make a captured run end in another step."""
    for s in rs.step_dirs(r):
        if not s.finished:
            (s.path / "state_out.json").write_text("{}")
    d = r / f"90-{slug}"
    d.mkdir()
    (d / "state_in.json").write_text("{}")
    step_id = next((s for s in ("OpenROAD.ResizerTimingPostCTS", "OpenROAD.ResizerTimingPostGRT",
                                "OpenROAD.GlobalRouting", "OpenROAD.GeneratePDN", "Magic.WriteLEF")
                    if s.replace(".", "-").lower() == slug), None)
    (d / "config.json").write_text(json.dumps({"meta": {"step": step_id}}))
    (r / "error.log").write_text("")  # what stopped the captured run
    if error:
        (d / f"{slug}.log").write_text(error + "\n")
        (r / "error.log").write_text(error.replace("[ERROR ", "[") + "\n")
    return d


# ---------------------------------------------------- 1. the author's own settings

def test_a_core_lost_to_margins_is_not_a_design_that_is_too_big(run):
    r = run("placement_abort", "TOP_MARGIN_MULT: 15\nBOTTOM_MARGIN_MULT: 15\n",
            TOP_MARGIN_MULT=15, BOTTOM_MARGIN_MULT=15, LEFT_MARGIN_MULT=12, RIGHT_MARGIN_MULT=12)
    last_metrics(r, design__die__bbox="0 0 161 400", design__core__bbox="5.52 40.8 155.48 130.56")
    d = dg.diagnose(r)
    assert names(d)[0] == "check_setting_core"
    assert "TOP_MARGIN_MULT and BOTTOM_MARGIN_MULT" in d.fixes[0].title
    assert d.fixes[0].changes == {"TOP_MARGIN_MULT": 4, "BOTTOM_MARGIN_MULT": 4}
    assert "-TOP_MARGIN_MULT: 15" in d.diffs["check_setting_core"]
    # what does not fit in the small core is about a third of the usual one
    assert "larger_die" not in names(d)


def test_a_design_that_is_too_big_anyway_is_told_both(tmp_path):
    r = unpack("placement_abort", tmp_path / "runs" / "wokwi")
    tinytapeout(r, tmp_path, config='{\n  "CORE_AREA": [6, 11, 150, 60],\n  "CLOCK_PERIOD": 8\n}\n')
    edit_json(r / "resolved.json", CORE_AREA=[6, 11, 150, 60])
    last_metrics(r, design__die__bbox="0 0 161 111.52", design__core__bbox="6 11 150 85")
    d = dg.diagnose(r)
    assert names(d)[0] == "check_setting_core" and "Remove CORE_AREA" in d.fixes[0].title
    more = next(f for f in d.fixes if f.name == "tt_more_tiles")
    assert "even with the usual margins" in more.why


@pytest.mark.parametrize("key, value, usual", [
    ("GRT_ADJUSTMENT", 0.9, 0.3), ("RT_MAX_LAYER", "met2", "met5"),
    ("GRT_LAYER_ADJUSTMENTS", [0.99, 1, 1, 1, 1, 1], [0.99, 0, 0, 0, 0, 0])])
def test_congestion_from_a_setting_is_not_blamed_on_the_rtl(run, key, value, usual):
    r = run("legalization_abort", f"{key}: {json.dumps(value)}\n", **{key: value})
    stop_at(r, "openroad-globalrouting", "[WARNING GRT-0704] Try reduce the layer adjustment "
            "from 100% to 50%\n[ERROR GRT-0116] Global routing finished with congestion.")
    d = dg.diagnose(r)
    first = d.fixes[0]
    assert first.name == f"check_setting_{key.lower()}" and first.changes == {key: usual}
    assert "from 100 % to 50 %" in first.why
    assert "less_wiring" not in names(d)
    # the value may be deliberate: nothing is applied without asking
    assert not any(f.auto for f in d.fixes)


def test_padding_and_the_timing_settings_behind_a_failed_repair(run):
    r = run("legalization_abort", "DPL_CELL_PADDING: 8\n", DPL_CELL_PADDING=8)
    assert names(dg.diagnose(r))[0] == "check_setting_dpl_cell_padding"
    r2 = run("legalization_abort", "CLOCK_UNCERTAINTY_CONSTRAINT: 2.5\n", DPL_CELL_PADDING=0,
             CLOCK_UNCERTAINTY_CONSTRAINT=2.5)
    stop_at(r2, "openroad-resizertimingpostcts", (REPORTS / "repair_hold.log").read_text())
    d = dg.diagnose(r2)
    assert names(d) == ["check_setting_clock_uncertainty_constraint", "repair_ran_out_of_buffers"]
    assert "66 registers missed hold" in d.fixes[1].why and "2.22 ns short" in d.fixes[1].why


def test_an_ignored_die_area(run):
    r = run("setup_deferred", "DIE_AREA: [0, 0, 160, 100]\n", FP_SIZING="relative",
            DIE_AREA=[0, 0, 160, 100])
    edit_metrics(r, magic__drc_error__count=3)
    d = dg.diagnose(r)
    assert names(d)[0] == "check_setting_fp_sizing" and "ignored DIE_AREA" in d.fixes[0].why
    # nothing to say about a run that passed
    ok = run("clean", "DIE_AREA: [0, 0, 160, 100]\n", FP_SIZING="relative", DIE_AREA=[0, 0, 1, 1])
    assert dg.diagnose(ok).fixes == []


def test_routing_errors_are_only_crowding_in_a_crowded_design(run):
    r = run("clean")
    edit_metrics(r, route__drc_errors=4)
    d = r / "44-openroad-detailedrouting"
    d.mkdir(exist_ok=True)
    for s in ("state_in.json", "state_out.json"):
        (d / s).write_text("{}")
    (d / "x.drc").write_text((REPORTS / "route_short.drc").read_text())
    (r / "flow.log").write_text("")
    found = dg.diagnose(r)
    assert names(found)[0] == "wires_hit_obstruction" and "met4" in found.fixes[0].why
    assert "4 Short on met4" in dg.to_text(found)
    edit_json(r / "resolved.json", DRT_OPT_ITERS=1)
    (r.parent.parent / "config.yaml").write_text("DRT_OPT_ITERS: 1\n")
    assert names(dg.diagnose(r))[0] == "check_setting_drt_opt_iters"


def test_power_straps(run):
    r = run("legalization_abort")
    stop_at(r, "openroad-generatepdn", "[ERROR PDN-0185] Insufficient width (16.32 um) to add "
            'straps on layer met5 in grid "stdcell_grid" with total strap width 4.9 um and '
            "offset 16.6 um.")
    edit_json(r / "resolved.json", PDN_HORIZONTAL_LAYER="met5")
    (f,) = dg.diagnose(r).fixes
    assert "PDN_HOFFSET to less than 11.4" in f.title and "16.32 µm high" in f.why


def test_a_step_whose_input_was_never_made(run):
    r = run("legalization_abort", "RUN_MAGIC_STREAMOUT: false\n", RUN_MAGIC_STREAMOUT=False)
    stop_at(r, "magic-writelef")
    d = dg.diagnose(r)
    assert names(d) == ["check_setting_run_magic_streamout"]
    assert d.fixes[0].changes == {"RUN_MAGIC_STREAMOUT": True}
    assert "running out of memory" not in dg.to_text(d)


def test_settings_that_no_fix_mentions_are_listed(run):
    r = run("legalization_abort", "GRT_MACRO_EXTENSION: 4\nPL_RESIZER_HOLD_SLACK_MARGIN: 0.5\n",
            GRT_MACRO_EXTENSION=4)
    stop_at(r, "openroad-globalrouting", "[ERROR GRT-9999] Something new.")
    d = dg.diagnose(r)
    assert d.fixes == [] and d.settings == [
        "GRT_MACRO_EXTENSION is 4 (usually 0). It enlarges the area around macros that wires "
        "avoid."]
    assert "Your settings that act here" in dg.to_text(d) and "MACRO" in dg.to_markdown(d)
    assert json.loads(json.dumps(d.to_dict()))["settings"] == d.settings


# ------------------------------------------- 2. timing that nobody looked at

def sta(r, name="checks.rpt", text="", corner="nom_tt_025C_1v80"):
    d = step(r, "-openroad-stapostpnr") / corner
    d.mkdir(exist_ok=True)
    (d / name).write_text(text)


@pytest.mark.parametrize("config, title", [
    ({"CLOCK_PORT": "clk"}, "Clock these registers"), ({"CLOCK_PORT": None}, "Set CLOCK_PORT")])
def test_registers_without_a_clock_are_not_a_clean_run(run, config, title):
    r = run("clean", **config)
    sta(r, text=(REPORTS / "checks_unclocked.rpt").read_text())
    (step(r, "-yosys-synthesis") / "x.nl.v").write_text((REPORTS / "unclocked.nl.v").read_text())
    d = dg.diagnose(r)
    assert (d.status, d.verdict, d.failed) == (rs.PASSED, gt.INCOMPLETE, False)
    assert "not really checked: 31 register clock pins have no clock" in d.headline
    assert names(d) == ["clock_the_registers"] and d.fixes[0].title.startswith(title)
    assert "bclk" in d.fixes[0].why
    assert dg.github_annotation(d).startswith("::warning ")
    assert classify(ingest.ingest_run(r)).value == "needs_judgment"


def test_an_unclocked_latch_is_called_a_latch(run):
    r = run("clean")
    sta(r, text="Warning: There is 1 unclocked register/latch pin.\n  _9_/GATE\n")
    (step(r, "-yosys-synthesis") / "reports").mkdir()
    (step(r, "-yosys-synthesis") / "reports" / "latch.rpt").write_text(
        (REPORTS / "latch.rpt").read_text())
    assert names(dg.diagnose(r)) == ["latch_not_timed"]


NO_PATH = 1000000043329398900000000000000000000000


@pytest.mark.parametrize("slack", [NO_PATH, 1e39, float("inf")])
def test_no_path_is_not_zero_slack(run, slack):
    r = run("clean")
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: slack for k in m if k.startswith("timing__setup__ws")})
    d = dg.diagnose(r)
    assert d.verdict == gt.INCOMPLETE and "not one path has a setup check" in d.headline
    rm = ingest.ingest_run(r)
    assert rm.timing.wns_ns is None  # LibreLane writes 0 there


def test_a_false_path_from_the_clock_is_named(run, tmp_path):
    r = run("clean", SIGNOFF_SDC_FILE="/work/so.sdc")
    (tmp_path / "so.sdc").write_text("create_clock [get_ports clk] -period 20\n"
                                     "set_false_path -from [get_clocks clk]\n")
    os.utime(tmp_path / "so.sdc", (1, 1))
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: NO_PATH for k in m if k.startswith("timing__setup__ws")})
    d = dg.diagnose(r)
    assert names(d) == ["false_path_too_wide"] and "so.sdc" in d.fixes[0].title


def test_hold_needs_a_fast_corner(run):
    r = run("clean", "STA_CORNERS: [nom_tt_025C_1v80]\n", STA_CORNERS=["nom_tt_025C_1v80"])
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: None for k in m if "__corner:" in k and "nom_tt" not in k})
    d = dg.diagnose(r)
    assert d.verdict == gt.INCOMPLETE and "only nom_tt_025C_1v80 was analysed" in d.headline
    assert names(d) == ["check_setting_sta_corners"]


@pytest.mark.parametrize("pins, lib, timed", [
    (".clk(clk)", {}, False), ("", {}, True), (".clk(clk)", {"*": ["/m.lib"]}, True),
    (".clk(clk)", {"nom_ss*": ["/m.lib"]}, False)])
def test_a_macro_without_a_timing_model(run, pins, lib, timed):
    macro = {"gds": ["/m.gds"], "lef": ["/m.lef"], "nl": ["/m.v"], "spef": {}, "lib": lib,
             "instances": {"u_m": {"location": [1, 1], "orientation": "N"}}}
    r = run("clean", MACROS={"m": macro})
    sta(r, text="nothing to report\n")
    nl = r / "final" / "nl"
    nl.mkdir(exist_ok=True)
    (nl / "x.nl.v").write_text(f"module x (clk);\n m u_m ({pins});\nendmodule\n")
    d = dg.diagnose(r)
    assert (d.verdict == gt.CLEAN) is timed
    assert names(d) == ([] if timed else ["macro_without_timing"])


def test_a_few_endpoints_without_a_constraint_are_only_mentioned(run):
    r = run("clean")
    sta(r, text="Warning: There are 2 unconstrained endpoints.\n  a\n  b\n")
    d = dg.diagnose(r)
    assert d.verdict == gt.CLEAN and any("2 endpoints have no timing" in w for w in d.warnings)


def test_a_real_violation_is_not_hidden_by_missing_clocks(run):
    r = run("setup_deferred")
    sta(r, text=(REPORTS / "checks_unclocked.rpt").read_text())
    d = dg.diagnose(r)
    assert d.verdict == gt.VIOLATIONS and names(d)[0] == "relax_clock"
    assert "clock_the_registers" in names(d)


# ------------------------------------------------------------- 3. an old run

def age(run_dir, seconds):
    t = time.time() - seconds
    for name in ("resolved.json", "flow.log"):
        if (run_dir / name).exists():
            os.utime(run_dir / name, (t, t))


def test_a_run_with_another_config_says_so(run, tmp_path, capsys):
    r = run("clean", "PDK: sky130A\nCLOCK_PERIOD: 20.0  # 50 MHz\nVERILOG_FILES: [dir::a.v]\n",
            VERILOG_FILES=["/work/src/a.v", "/gone.v"])
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.v").write_text("")
    assert dg.diagnose(r).newer_files == []
    age(r, 3600)
    d = dg.diagnose(r)  # a checkout looks like this: newer files, the same content
    assert d.newer_files == ["config.yaml", "src/a.v"] and d.run_time and not d.config_changes
    assert "has changed" not in dg.to_text(d) + dg.github_annotation(d)
    assert any("src/a.v are newer than this run" in w for w in d.warnings)
    # a misspelled key: LibreLane refuses the config and makes no run
    config = tmp_path / "config.yaml"
    config.write_text(config.read_text() + "SYNTH_STRATERGY: DELAY 1\n")
    d = dg.diagnose(r)
    assert d.config_changes == ["SYNTH_STRATERGY"]
    assert main(["diagnose", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.index("changed since this run (SYNTH_STRATERGY)") < out.index("Also:")
    assert "started 20" in out and "RUN_1" in out
    assert "SYNTH_STRATERGY" in dg.to_markdown(d) and "SYNTH_STRATERGY" in dg.github_annotation(d)


# --------------------------------------------- 4. what the check objects to

def checker(r, step_slug, name, text, checker_slug, metric, count):
    """The run stops at a checker, with the report of the step that counted."""
    for s in rs.step_dirs(r):
        if s.ordinal > 8:
            for f in sorted(s.path.rglob("*"), reverse=True):
                f.unlink() if f.is_file() else f.rmdir()
            s.path.rmdir()
    d = step(r, step_slug)
    (d / name).parent.mkdir(exist_ok=True)
    (d / name).write_text(text)
    unfinish(r, checker_slug)
    (r / "error.log").write_text("")
    for s in rs.step_dirs(r):
        if s.name.endswith(checker_slug):
            for later in rs.step_dirs(r):
                if later.ordinal > s.ordinal:
                    for f in sorted(later.path.rglob("*"), reverse=True):
                        f.unlink() if f.is_file() else f.rmdir()
                    later.path.rmdir()
    last_metrics(r, **{metric: count})


@pytest.mark.parametrize("report, title", [
    ("synth_loop.rpt", "Break the combinational loop at /work/src/ihp_counter.v:21."),
    ("synth_drivers.rpt", "Drive rx_byte[7:0] in module tt_um_spi from one place only."),
    ("synth_undriven.rpt", "Drive uio_oe[7:0] in module tt_um_tapewright_pwm.")])
def test_yosys_checks_name_the_net(run, report, title):
    r = run("legalization_abort")
    checker(r, "-yosys-synthesis", "reports/pre_synth_chk.rpt", (REPORTS / report).read_text(),
            "-checker-yosyssynthchecks", "synthesis__check_error__count", 8)
    d = dg.diagnose(r)
    assert d.stopped_step.endswith("checker-yosyssynthchecks")
    assert [f.title for f in d.fixes] == [title]
    assert d.log_path.endswith("reports/pre_synth_chk.rpt")
    # a single finding is shown as well: the headline has only the count
    assert len(d.errors) == 1 and "Errors:" in dg.to_text(d) and "**Errors**" in dg.to_markdown(d)


@pytest.mark.parametrize("log, resolved, name, says", [
    ("lint_modmissing.log", {}, "add_missing_source", "uart_rx"),
    ("lint_define.log", {}, "fix_lint", "gf180_counter.v:15"),
    ("lint_define.log", {"LINTER_DEFINES": ["LINT"], "VERILOG_DEFINES": ["CNT_W=8"]},
     "check_setting_linter_defines", "CNT_W")])
def test_lint_errors_are_read_from_the_linter(run, log, resolved, name, says):
    r = run("legalization_abort", **resolved)
    checker(r, "-verilator-lint", "verilator-lint.log", (REPORTS / log).read_text(),
            "-checker-linterrors", "design__lint_error__count", 1)
    d = dg.diagnose(r)
    assert names(d) == [name] and says in d.fixes[0].title


@pytest.mark.parametrize("table, name, says", [
    ("pins_signal.txt", "connect_macro_pins", "Connect rst_n of u_pwm"),
    ("pins_power.txt", "connect_macro_power", "VDPWR"),
    ("pins_top.txt", "unused_inputs", "logic behind these pins")])
def test_disconnected_pins_of_a_macro_are_not_unused_logic(run, table, name, says):
    macros = {"tt_um_tapewright_pwm": {"instances": {"u_pwm": {"location": [70, 70]}}}}
    r = run("clean", MACROS=macros, DESIGN_NAME="tt_um_i2s")
    s = r / "48-odb-reportdisconnectedpins"
    s.mkdir(exist_ok=True)
    for f in ("state_in.json", "state_out.json"):
        (s / f).write_text("{}")
    (s / "full_disconnected_pins_table.txt").write_text((REPORTS / table).read_text())
    edit_metrics(r, design__critical_disconnected_pin__count=1)
    d = dg.diagnose(r)
    assert names(d)[0] == name and says in d.fixes[0].title


# --------------------------------------------------------- 5. clock advice

def slow(r, text):
    s = step(r, "-openroad-stapostpnr")
    m = json.loads((r / "final" / "metrics.json").read_text())
    ws = {k.split(":")[1]: v for k, v in m.items() if k.startswith("timing__setup__ws__corner:")
          and "tt" in k}
    for c in ws:
        (s / c).mkdir(exist_ok=True)
        (s / c / "max.rpt").write_text(text)
    return min(ws.values())


IO_PATH = (REPORTS / "max_io.rpt").read_text()


def test_a_slower_clock_is_not_proposed_where_it_makes_things_worse(run):
    r = run("setup_deferred", "IO_DELAY_CONSTRAINT: 80\n", IO_DELAY_CONSTRAINT=80, CLOCK_PERIOD=20)
    slow(r, IO_PATH)  # 16 ns in and 16 ns out of a 20 ns period
    d = dg.diagnose(r)
    assert names(d) == ["check_setting_io_delay_constraint"]
    assert d.fixes[0].changes == {"IO_DELAY_CONSTRAINT": 20}
    # the same without a setting to blame
    r = run("setup_deferred", IO_DELAY_CONSTRAINT=80, CLOCK_PERIOD=20)
    assert names(dg.diagnose(r)) == ["io_delays_fill_period"]


def test_the_new_period_allows_for_delays_that_grow_with_it(run):
    r = run("setup_deferred", IO_DELAY_CONSTRAINT=20, CLOCK_PERIOD=20)
    before = dg.diagnose(r).fixes[-1].changes["CLOCK_PERIOD"]
    slack = slow(r, IO_PATH.replace("16.000000", "4.000000"))
    f = dg.diagnose(r).fixes[-1]
    # 4 ns at each end of 20 ns: a longer period gains 0.6 ns per ns
    assert f.changes["CLOCK_PERIOD"] == pytest.approx((20 - slack / 0.6) * 1.05, abs=0.11)
    assert f.changes["CLOCK_PERIOD"] > before and "only 0.6 ns" in f.why


def test_a_clock_that_the_sdc_file_fixes(run, tmp_path):
    (tmp_path / "so.sdc").write_text("create_clock [get_ports clk] -period 2.5\n")
    r = run("setup_deferred", CLOCK_PERIOD=20, SIGNOFF_SDC_FILE="/w/so.sdc")
    d = dg.diagnose(r)
    assert names(d) == ["check_setting_sdc", "relax_sdc_clock"]
    assert "2.5 ns" in d.fixes[0].why and "CLOCK_PERIOD would not help" in d.fixes[1].why
    assert all("CLOCK_PERIOD" not in f.changes for f in d.fixes)
    # the same file for place and route leaves only the period itself
    edit_json(r / "resolved.json", PNR_SDC_FILE="/w/so.sdc")
    assert names(dg.diagnose(r)) == ["relax_sdc_clock"]


def test_a_setting_that_costs_little_is_listed_but_not_blamed(run):
    r = run("setup_deferred", "CLOCK_UNCERTAINTY_CONSTRAINT: 0.26\n",
            CLOCK_UNCERTAINTY_CONSTRAINT=0.26)
    d = dg.diagnose(r)
    assert names(d) == ["relax_clock"]
    assert d.settings and d.settings[0].startswith("CLOCK_UNCERTAINTY_CONSTRAINT is 0.26")


def test_a_doubted_setting_stops_the_loop():
    ctx = rules.Context(resolved={"PDK": "sky130A", "PL_TARGET_DENSITY_PCT": 80, "GRT_ADJUSTMENT": 0.9,
                                  "meta": {"librelane_version": "3.0.4"}},
                        metrics={"design__instance__utilization": 0.75},
                        step_id="OpenROAD.GlobalRouting")
    ctx.evidence.errors = [dg.ev_mod.ToolError("congestion", "GRT-0116")]
    fixes = rules.propose(ctx)
    assert fixes[0].name == "check_setting_grt_adjustment"
    assert not any(f.auto for f in fixes)
    ctx.resolved["GRT_ADJUSTMENT"] = 0.3
    rest = rules.propose(ctx)
    assert [f.name for f in fixes[1:]] == [f.name for f in rest] and any(f.auto for f in rest)


# ------------------------------------- what an independent review found (2026-12-25)

def test_a_core_inside_a_pad_ring_is_not_a_mistake(run):
    r = run("placement_abort", "CORE_AREA: [365, 365, 1235, 1235]\n",
            CORE_AREA=[365, 365, 1235, 1235], PAD_SOUTH=["p1"])
    last_metrics(r, design__die__bbox="0 0 1600 1600", design__core__bbox="365 365 1235 1235")
    assert names(dg.diagnose(r)) == ["larger_die"]


@pytest.mark.parametrize("change, first", [
    ({"DRT_OPT_ITERS": 60}, "wires_hit_obstruction"), ({"PDN_VWIDTH": 2}, "wires_hit_obstruction"),
    ({"RT_MAX_LAYER": "met4", "PDN_MULTILAYER": False}, "wires_hit_obstruction"),
    ({"ROUTING_OBSTRUCTIONS": ["met4 1 1 2 2"]}, "check_setting_routing_obstructions")])
def test_a_setting_never_hides_what_the_router_reported(run, change, first):
    r = run("clean", "".join(f"{k}: 1\n" for k in change), **change)
    edit_metrics(r, route__drc_errors=4)
    (r / "44-openroad-detailedrouting" / "x.drc").write_text(
        (REPORTS / "route_short.drc").read_text())
    (r / "flow.log").write_text("")
    found = names(dg.diagnose(r))
    assert found[0] == first and "wires_hit_obstruction" in found


def test_the_place_and_route_sdc_file_is_also_that_of_signoff(run, tmp_path):
    (tmp_path / "p.sdc").write_text("create_clock [get_ports clk] -period 2.5\n")
    r = run("setup_deferred", CLOCK_PERIOD=20, PNR_SDC_FILE="/w/p.sdc")
    (f,) = dg.diagnose(r).fixes
    assert f.name == "relax_sdc_clock" and "in p.sdc from 2.5" in f.title


def test_the_clock_that_fails_is_the_one_to_change(run, tmp_path):
    (tmp_path / "p.sdc").write_text("create_clock [get_ports spi] -name spi_clk -period 100\n"
                                    "create_clock [get_ports clk] -name clk -period 20\n")
    r = run("setup_deferred", PNR_SDC_FILE="/w/p.sdc")
    (f,) = dg.diagnose(r).fixes  # the path was not read
    assert "100" not in f.title and "the failing path's clock" in f.title
    slow(r, IO_PATH)
    f = next(f for f in dg.diagnose(r).fixes if f.name == "relax_sdc_clock")
    assert "the period of clk in p.sdc from 20" in f.title


def test_a_hold_miss_has_nothing_to_do_with_the_period(run):
    r = run("clean", "TIME_DERATING_CONSTRAINT: 7\n", TIME_DERATING_CONSTRAINT=7,
            CLOCK_PERIOD=100)
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: (3 if "vio__count" in k else -0.12) for k in m
                       if k.startswith(("timing__hold_vio__count", "timing__hold__ws"))})
    d = dg.diagnose(r)
    assert not any(n.startswith("check_setting") for n in names(d)) and "raise_hold_margin" in names(d)


def test_padding_that_does_nothing_and_repair_that_has_not_run(run):
    config = "DPL_CELL_PADDING: 1\nGPL_CELL_PADDING: 4\nPL_RESIZER_HOLD_SLACK_MARGIN: 0.5\n"
    r = run("legalization_abort", config, DPL_CELL_PADDING=1, GPL_CELL_PADDING=4,
            PL_RESIZER_HOLD_SLACK_MARGIN=0.5)
    assert names(dg.diagnose(r)) == ["larger_die"]
    stop_at(r, "openroad-resizertimingpostcts", "[ERROR DPL-0036] Detailed placement failed.")
    assert names(dg.diagnose(r))[0] == "check_setting_pl_resizer_hold_slack_margin"


def test_a_skipped_step_is_blamed_only_for_what_it_does(run):
    config = "RUN_SPEF_EXTRACTION: false\nRUN_FILL_INSERTION: false\n"
    r = run("clean", config, RUN_SPEF_EXTRACTION=False, RUN_FILL_INSERTION=False)
    edit_metrics(r, design__lvs_error__count=3)
    found = names(dg.diagnose(r))
    assert found[0] == "check_setting_run_fill_insertion" and "read_lvs_report" in found
    assert "check_setting_run_spef_extraction" not in found


def test_missing_results_are_named_next_to_a_timing_doubt(run):
    r = run("clean", RUN_MCSTA=False)
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: None for k in m if "lvs" in k or "drc_error" in k})
    d = dg.diagnose(r)
    assert "RUN_MCSTA is off" in d.headline
    assert "There is also no result for LVS errors, a DRC result" in d.headline


def test_a_doubt_keeps_the_violations_at_other_corners(run):
    r = run("clean")
    sta(r, text="Warning: There is 1 unclocked register/latch pin.\n  _9_/CLK\n")
    d = dg.diagnose(r)
    assert d.verdict == gt.INCOMPLETE and any("setup violation" in w for w in d.warnings)


def test_a_long_pin_list_does_not_hide_its_count(run):
    pins = "".join(f"  u_core/registers/bank_{i:06d}/CLK\n" for i in range(30_000))
    r = run("clean")
    sta(r, text=f"Warning: There are 30000 unclocked register/latch pins.\n{pins}"
                f"Warning: There are 30000 unconstrained endpoints.\n{pins}")
    assert "30000 register clock pins" in dg.diagnose(r).headline


def test_nothing_to_time_is_not_a_doubt(run):
    r = run("clean")
    m = json.loads((r / "final" / "metrics.json").read_text())
    none = {k: NO_PATH for k in m if k.startswith(("timing__setup__ws", "timing__hold__ws"))}
    edit_metrics(r, **none, design__instance__count__class__x=1,
                 **{"design__instance__count__class:tie_cell": 1,
                    "design__instance__count__class:sequential_cell": None,
                    "design__instance__count__class:macro": None})
    assert dg.diagnose(r).verdict == gt.CLEAN


@pytest.mark.parametrize("resolved, log, pins, timed", [
    ({"EXTRA_LIBS": ["/m.lib"]}, "", ".clk(clk)", True),  # read at every corner
    ({}, "", ".pad(ua)", True), ({}, "", ".pad(ua[0])", True),  # an analog pad only
    ({"MACROS": None}, "Warning: x.v line 3, module m not found. Creating black box for u_m.\n",
     ".clk(clk)", False),  # declared by EXTRA_LEFS
    ({"MACROS": None}, "", ".clk(clk)", True)])
def test_which_macros_the_timing_tool_does_not_know(run, resolved, log, pins, timed):
    macro = {"gds": ["/m.gds"], "lef": ["/m.lef"], "instances": {"u_m": {"location": [1, 1]}}}
    r = run("clean", **({"MACROS": {"m": macro}} | resolved))
    sta(r, text="nothing to report\n")
    sta(r, "sta.log", log)
    nl = r / "final" / "nl"
    nl.mkdir(exist_ok=True)
    (nl / "x.nl.v").write_text(f"module x (clk, ua);\n input clk;\n inout [1:0] ua;\n m u_m ({pins});\n"
                               "endmodule\n")
    assert (dg.diagnose(r).verdict == gt.CLEAN) is timed


def test_one_router_pass_in_a_roomy_design_is_the_whole_answer(run):
    r = run("clean", "DRT_OPT_ITERS: 1\n", DRT_OPT_ITERS=1)
    edit_metrics(r, route__drc_errors=4)
    (r / "44-openroad-detailedrouting" / "x.drc").write_text(
        (REPORTS / "route_short.drc").read_text().replace("obstruction:", "net:"))
    (r / "flow.log").write_text("")
    assert names(dg.diagnose(r)) == ["check_setting_drt_opt_iters"]


def test_hold_cost_of_the_derate_is_not_guessed_from_a_setup_path(run):
    r = run("setup_deferred", "TIME_DERATING_CONSTRAINT: 7\n", TIME_DERATING_CONSTRAINT=7,
            CLOCK_PERIOD=100)
    slow(r, IO_PATH)
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: (3 if "vio__count" in k else -0.12) for k in m
                       if k.startswith(("timing__hold_vio__count", "timing__hold__ws"))})
    d = dg.diagnose(r)
    asked = [f for f in d.fixes if f.name == "check_setting_time_derating_constraint"]
    assert all("hold misses" not in f.why for f in asked)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 10**400, "x\u202e\x1b[31my"])
def test_damaged_numbers_and_text_do_no_harm(run, value):
    r = run("setup_deferred", CLOCK_PERIOD=value, DPL_CELL_PADDING=value, PDN_CFG=value)
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, route__antenna_violation__count=value, design__lvs_error__count=value,
                 **{k: value for k in m if k.startswith("timing__setup__ws")})
    d = dg.diagnose(r)
    text = dg.to_text(d) + dg.to_markdown(d) + dg.github_annotation(d)
    assert "\x1b" not in text and "\u202e" not in text
    classify(ingest.ingest_run(r))


# ------------------- 6. found with a second set of faults, after the rest was written

PATHS = "Startpoint: _1_ (rising edge-triggered flip-flop clocked by clk)\nEndpoint: {}\n"
AT_OUTPUT = PATHS.format("uio_out[2] (output port clocked by clk)")
AT_REGISTER = PATHS.format("a_rather_long_register_name\n          (rising edge-triggered flip-flop "
                           "clocked by clk)")


@pytest.mark.parametrize("paths, checked", [
    (AT_OUTPUT * 3, False), (AT_OUTPUT * 3 + AT_REGISTER, True),
    (AT_OUTPUT * 1000, True),  # the list is cut off at 1000, so it proves nothing
    ("", True)])
def test_a_constant_that_blocks_every_register_path(run, tmp_path, paths, checked):
    r = run("clean", SIGNOFF_SDC_FILE="/work/so.sdc")
    (tmp_path / "so.sdc").write_text("create_clock [get_ports clk] -period 20\n"
                                     "set_case_analysis 0 [get_ports rst_n]\n")
    os.utime(tmp_path / "so.sdc", (1, 1))
    edit_metrics(r, **{"design__instance__count__class:sequential_cell": 40})
    sta(r, "max.rpt", paths)
    sta(r, "min.rpt", paths)
    d = dg.diagnose(r)
    if checked:
        assert d.verdict == gt.CLEAN and not d.fixes
    else:
        assert d.verdict == gt.INCOMPLETE and "ends in a register" in d.headline
        assert names(d) == ["case_analysis_blocks_paths"] and "rst_n" in d.fixes[0].title


CLOCK = "Clock: {}\nSources: {} \nGenerated: no\nVirtual: {}\nPropagated: no\nPeriod: 20.0\n"


@pytest.mark.parametrize("ideal, ok", [("", True), ("clk\n", False), ("io_clk\n", True)])
def test_signoff_with_an_ideal_clock_is_not_clean(run, ideal, ok):
    r = run("clean")
    sta(r, "unpropagated.rpt", ideal)
    sta(r, "clock.rpt", CLOCK.format("clk", "clk", "no") + CLOCK.format("io_clk", "", "yes"))
    d = dg.diagnose(r)
    if ok:
        assert d.verdict == gt.CLEAN and not d.fixes
    else:
        assert d.verdict == gt.INCOMPLETE and "ideal clock" in d.headline
        assert names(d) == ["propagate_clocks"]


@pytest.mark.parametrize("hold_line, first", [
    ("", "multicycle_without_hold"),
    ("set_multicycle_path -hold 1 -from [get_ports a]\n", None)])
def test_a_setup_multicycle_without_its_hold_line(run, tmp_path, hold_line, first):
    r = run("legalization_abort", PNR_SDC_FILE="/work/p.sdc")
    (tmp_path / "p.sdc").write_text("create_clock [get_ports clk] -period 20\n"
                                    "set_multicycle_path -setup 2 -from [get_ports a]\n" + hold_line)
    os.utime(tmp_path / "p.sdc", (1, 1))
    d = stop_at(r, "openroad-resizertimingpostcts", "[ERROR RSZ-0060] Max buffer count reached.")
    (d / "openroad-resizertimingpostcts.log").write_text((REPORTS / "repair_hold.log").read_text())
    got = names(dg.diagnose(r))
    assert (got[0] == first) if first else ("multicycle_without_hold" not in got)


@pytest.mark.parametrize("config, twice", [
    ("VERILOG_FILES: [dir::a.v]\nVERILOG_FILES: [dir::cic.v]\n", True),
    ("VERILOG_FILES: [dir::cic.v]\n", False)])
def test_a_missing_top_module_is_a_matter_of_the_config(run, config, twice):
    r = run("legalization_abort", config=config, VERILOG_FILES=["/work/cic.v"])
    checker(r, "-verilator-lint", "verilator-lint.log",
            "%Error: Specified --top-module 'top' was not found in design.\n",
            "-checker-linterrors", "design__lint_error__count", 1)
    fix = dg.diagnose(r).fixes[0]
    assert fix.name == "top_not_found" and "cic.v" in fix.why
    assert ("sets VERILOG_FILES twice" in fix.why) == twice


def test_a_keep_out_region_comes_before_a_larger_die(run):
    d = dg.diagnose(run("legalization_abort", config="FP_OBSTRUCTIONS: [[0, 0, 100, 90]]\n",
                        FP_OBSTRUCTIONS=[[0, 0, 100, 90]]))
    assert d.fixes[0].name == "check_setting_fp_obstructions"


def test_a_missing_clock_tree_is_named_next_to_slew_violations(run):
    r = run("clean", config="RUN_CTS: false\n", RUN_CTS=False)
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: 76 for k in m if k.startswith("design__max_slew_violation__count")})
    d = dg.diagnose(r)
    assert not d.failed and any("RUN_CTS" in s for s in d.settings)


def setup_path(r, start_clock, end_clock, external):
    sta(r, "max.rpt", f"""Startpoint: rst (input port clocked by {start_clock})
Endpoint: _128_ (rising edge-triggered flip-flop clocked by {end_clock})
Path Group: {end_clock}
Path Type: max

                               {external:.6f} {external:.6f} ^ input external delay
                                             -4.790000   slack (VIOLATED)
""")
    edit_metrics(r, **{"timing__setup_vio__count": 4,
                       "timing__setup_vio__count__corner:nom_tt_025C_1v80": 4,
                       "timing__setup__ws": -4.79,
                       "timing__setup__ws__corner:nom_tt_025C_1v80": -4.79})


@pytest.mark.parametrize("clocks, external, fix", [
    (("clk", "aud"), 4, "path_between_clocks"),
    (("clk", "clk"), 4000, "io_delays_exceed_period"),
    (("clk", "clk"), 4, "relax_sdc_clock")])
def test_no_slower_clock_where_the_clock_is_not_the_cause(run, tmp_path, clocks, external, fix):
    r = run("clean", SIGNOFF_SDC_FILE="/work/so.sdc", PNR_SDC_FILE="/work/so.sdc")
    (tmp_path / "so.sdc").write_text("create_clock [get_ports clk] -name clk -period 20\n"
                                     f"set_input_delay {external} -clock clk [all_inputs]\n")
    os.utime(tmp_path / "so.sdc", (1, 1))
    setup_path(r, *clocks, external)
    d = dg.diagnose(r)
    assert names(d) == [fix]
    assert not d.diffs


@pytest.mark.parametrize("why, name", [
    ("(type $_DFFSR_PPP_) cannot be legalized: dffs with async set and reset are not supported",
     "flip_flop_with_set_and_reset"),
    ("(type $_SDFF_PN1_) cannot be legalized: D flip-flops are not supported",
     "no_cell_for_register")])
def test_a_register_without_a_cell(run, why, name):
    r = run("legalization_abort")
    for s in rs.step_dirs(r):
        if not s.finished:
            (s.path / "state_out.json").write_text("{}")
    d = r / "90-yosys-synthesis"
    d.mkdir()
    (d / "state_in.json").write_text("{}")
    (d / "config.json").write_text(json.dumps({"meta": {"step": "Yosys.Synthesis"}}))
    (d / "yosys-synthesis.log").write_text(f"ERROR: FF t.$auto$ff.cc:337:slice$1 {why}.\n")
    (r / "error.log").write_text("")
    assert names(dg.diagnose(r)) == [name]
