"""The run doctor, on real captured runs (tests/captured_runs.py)."""

from __future__ import annotations

import json

import pytest
from captured_runs import edit_json, edit_metrics, tinytapeout, unfinish, unpack

from mandalathread import diagnose as dg
from mandalathread import evidence as ev
from mandalathread import gates as gt
from mandalathread import rules
from mandalathread import runstate as rs
from mandalathread import targets as tg
from mandalathread.cli import main
from mandalathread.edits import suggest_diff


@pytest.fixture
def run(tmp_path):
    return lambda name: unpack(name, tmp_path / "runs" / name)


def names(d):
    return [f.name for f in d.fixes]


def fix(d, name):
    return next(f for f in d.fixes if f.name == name)


# ------------------------------------------------------------------- outcomes

def test_clean(run):
    d = dg.diagnose(run("clean"))
    assert (d.status, d.verdict, d.failed) == (rs.PASSED, gt.CLEAN, False)
    assert d.fixes == []
    # sky130 is enforced at the typical corners only; say so when slow ones miss.
    assert "every enforced check passed" in d.headline and "setup violations" in d.headline
    assert any("does not enforce" in w for w in d.warnings)


def test_placement_abort(run):
    d = dg.diagnose(run("placement_abort"))
    assert d.status == rs.ABORTED and d.stopped_step_id == "OpenROAD.GlobalPlacementSkipIO"
    assert "[GPL-0301]" in d.headline and "129.732 %" in d.headline
    # The die is absolute: FP_CORE_UTIL would do nothing.
    assert names(d) == ["larger_die"]
    assert "FP_CORE_UTIL" not in str([f.changes for f in d.fixes])
    # 161 x 207 um would hold it: we measured a pass at 161 x 170.
    assert fix(d, "larger_die").changes["DIE_AREA"][3] >= 170


def test_legalization_abort_reads_the_step_log(run):
    d = dg.diagnose(run("legalization_abort"))
    assert d.stopped_step_id == "OpenROAD.RepairDesignPostGPL"
    assert [e.code for e in d.errors] == ["DPL-0036"]
    assert d.placement_util_pct == pytest.approx(93.7, abs=0.2)
    # Density 50 and 90 both still failed on this design; only area helped.
    assert names(d) == ["larger_die"]


def test_deferred_setup_failure(run):
    d = dg.diagnose(run("setup_deferred"))
    assert d.status == rs.FAILED_CHECKS and d.stopped_step is None
    assert [g.check for g in d.failed_checks] == ["Checker.SetupViolations"]
    assert names(d) == ["relax_clock"]
    assert not fix(d, "relax_clock").auto


def test_step_that_died_silently(run):
    r = run("legalization_abort")
    log = next(r.glob("32-*/*.log"))
    log.write_text("[INFO RSZ-0027] Inserted 18 buffers.\n        0 |   +0.0% |  497\n")
    (r / "error.log").write_text("")
    edit_json(r / "resolved.json", DESIGN_REPAIR_MAX_SLEW_PCT=40)
    d = dg.diagnose(r)
    assert "without an error message" in d.headline
    assert d.log_tail and names(d) == ["smaller_repair_margin"]
    assert any("memory" in a for a in d.advice)  # a possibility, not a verdict
    assert d.peak_memory


def test_caught_error_is_not_the_headline(run):
    """pdn.tcl catches PSM-0069, but it stays in error.log for the rest of the run."""
    r = run("legalization_abort")
    e = r / "error.log"
    e.write_text("[PSM-0069] Check connectivity failed on VGND.\n" + e.read_text())
    d = dg.diagnose(r)
    assert "[DPL-0036]" in d.headline
    assert [x.code for x in d.earlier_errors] == ["PSM-0069"]


def test_unfinished_checker_without_a_metric_still_failed(run):
    r = run("clean")
    unfinish(r, "-checker-netlistassignstatements")
    (r / "flow.log").unlink()
    d = dg.diagnose(r)
    assert d.status == rs.FAILED_CHECKS and "netlist assign statements" in d.headline


def test_mid_flow_timing_is_not_signoff(run):
    r = run("legalization_abort")
    last = rs.inspect_run(r).last_finished_step.path / "state_out.json"
    state = json.loads(last.read_text())
    state["metrics"]["timing__setup_vio__count__corner:nom_tt_025C_1v80"] = 7
    last.write_text(json.dumps(state))
    assert dg.diagnose(r).failed_checks == []


def test_passed_only_by_waiver(run):
    r = run("clean")
    edit_metrics(r, design__lvs_error__count=4)
    edit_json(r / "resolved.json", ERROR_ON_LVS_ERROR=False)
    d = dg.diagnose(r)
    assert d.status == rs.PASSED and d.failed
    assert "turned off" in d.headline


def test_not_started_and_not_a_run(tmp_path):
    empty = tmp_path / "runs" / "wokwi"
    empty.mkdir(parents=True)
    d = dg.diagnose(empty)
    assert d.status == rs.NOT_STARTED and d.failed and d.advice
    assert not dg.diagnose(tmp_path / "nope").is_run


# -------------------------------------------------------------------- targets

def test_tiny_tapeout_gets_a_tile_size_and_a_diff(run, tmp_path):
    r = tinytapeout(run("placement_abort"), tmp_path)
    d = dg.diagnose(r)
    assert (d.target, d.tiles) == (tg.TINYTAPEOUT, "1x1")
    f = fix(d, "tt_more_tiles")
    assert f.changes == {"tiles": "1x2"} and f.kind == rules.INFO_YAML
    # We hardened this very design at 1x2 and measured 62.4 % at placement.
    assert "about 61 %" in f.why
    assert '-  tiles: "1x1"          # Valid values' in d.diffs["tt_more_tiles"]
    assert '+  tiles: "1x2"          # Valid values' in d.diffs["tt_more_tiles"]
    for f in d.fixes:
        assert not {"DIE_AREA", "FP_CORE_UTIL", "FP_SIZING"} & set(f.changes)


def test_tiny_tapeout_uses_the_checkout_tile_table(run, tmp_path):
    r = tinytapeout(run("placement_abort"), tmp_path)
    t = tmp_path / "tt" / "tech" / "sky130A"
    t.mkdir(parents=True)
    (t / "tile_sizes.yaml").write_text(
        "1x1: 0.00 0.00 161.00 111.52\n9x9: 0.00 0.00 400.00 400.00\n")
    assert fix(dg.diagnose(r), "tt_more_tiles").changes == {"tiles": "9x9"}


def test_wafer_space_never_offers_a_setting_for_area(run):
    d = dg.diagnose(run("placement_abort"), target=tg.WAFER_SPACE)
    assert names(d) == ["ws_larger_slot"] and fix(d, "ws_larger_slot").changes == {}


def test_relative_die_may_lower_core_util(run):
    r = run("placement_abort")
    edit_json(r / "resolved.json", FP_SIZING="relative", FP_CORE_UTIL=90, DIE_AREA=None)
    f = fix(dg.diagnose(r), "lower_core_util")
    assert f.auto and f.changes == {"FP_CORE_UTIL": 56}  # 90 * 16493 / (20652 / 0.8 + 574)


def test_clock_period_checked_against_info_yaml(run, tmp_path):
    r = tinytapeout(run("setup_deferred"), tmp_path, tiles="1x2", clock_hz=50_000_000)
    d = dg.diagnose(r)
    assert fix(d, "clock_matches_info").changes == {"CLOCK_PERIOD": 20.0}
    assert "+  \"CLOCK_PERIOD\": 20.0" in d.diffs["clock_matches_info"]


def test_unknown_target_is_an_error(run):
    with pytest.raises(ValueError):
        dg.diagnose(run("clean"), target="efabless")


# ---------------------------------------------------------------------- rules

def _ctx(code=None, message="", step="OpenROAD.GlobalRouting", util=None, **resolved):
    e = ev.Evidence(errors=[ev.ToolError(message, code)] if code else [],
                    placement_util_pct=util)
    resolved.setdefault("FP_SIZING", "absolute")
    return rules.Context(resolved=resolved, evidence=e, step_id=step,
                         target=tg.detect(None, resolved))


def test_density_fix_only_when_it_can_act():
    def density(**kw):
        return [f.changes for f in rules.propose(_ctx("DRT-0218", "Guide", **kw))]

    assert density(util=42.0, PL_TARGET_DENSITY_PCT=60) == [{"PL_TARGET_DENSITY_PCT": 50}]
    assert density(util=59.0, PL_TARGET_DENSITY_PCT=60) == []  # nothing to gain
    ctx = _ctx("DRT-0218", "Guide", util=42.0, PL_TARGET_DENSITY_PCT=60)
    ctx.evidence.density_raised = True  # GPL-0302: the placer already overrode it
    assert rules.propose(ctx) == []


def test_unplaced_pad_cell_is_not_congestion():
    ctx = _ctx("GRT-0010", "Instance _1_ is not placed.", PDK="ihp-sg13cmos5l", util=46.0)
    assert [f.changes for f in rules.propose(ctx)] == [
        {"EXTRA_EXCLUDED_CELLS": ["sg13cmos5l_IOPad*"]}]
    assert rules.propose(_ctx("GRT-0010", "Instance x is not placed.", PDK="sky130A")) == []


def test_congestion_with_room_to_spare_is_about_wires():
    fixes = rules.propose(_ctx("GRT-0116", "congestion", util=50.0, PL_TARGET_DENSITY_PCT=50))
    assert [f.name for f in fixes] == ["less_wiring"]


def test_experimental_step_is_switched_off_again():
    ctx = _ctx("EST-0104", "inconsistent parasitics state.",
               step="OpenROAD.ResizerTimingPostGRT")
    assert [f.changes for f in rules.propose(ctx)] == [{"RUN_POST_GRT_RESIZER_TIMING": False}]


def test_unknown_error_gets_no_guess():
    assert rules.propose(_ctx("RSZ-3006", "Failed to insert buffer.", util=66.0)) == []


def test_no_rule_ever_proposes_a_waiver():
    src = open(rules.__file__).read().split('"""', 2)[2]
    for word in ("ERROR_ON_", '"RUN_LVS"', "ALLOW_CONGESTION"):
        assert word not in src


def test_area_synthesis_comes_first_when_it_may_be_enough():
    ctx = _ctx("GPL-0301", "Utilization 102.0 % exceeds 100%.", SYNTH_STRATEGY="DELAY 4")
    assert rules.propose(ctx)[0].name == "synth_for_area"
    ctx = _ctx("GPL-0301", "Utilization 177.0 % exceeds 100%.", SYNTH_STRATEGY="DELAY 4")
    assert [f.name for f in rules.propose(ctx)] == ["larger_die", "synth_for_area"]
    assert "not be enough" in rules.propose(ctx)[1].why


def test_every_fix_states_how_we_know(run):
    for name in ("placement_abort", "legalization_abort", "setup_deferred"):
        for f in dg.diagnose(run(name)).fixes:
            assert f.evidence in dg._EVIDENCE_TEXT and f.why


# ------------------------------------------------------------------- evidence

def test_parse_error_log():
    p = ev.parse_error_log(
        "12 Magic DRC errors found. - deferred\n"
        "1.5 power grid violations (as reported by OpenROAD PSM- you may ignore these if "
        "LVS passes) found. - deferred\n"
        "4 mystery things found.\n"
        "Last 2 line(s):\nfoo\n[bar] not an alert here\n\n"
        "Full log file: 'runs/x/05-yosys-synthesis/yosys-synthesis.log'\n"
        "[GPL-0301] after the block\n")
    assert [(c.check, c.value, c.deferred) for c in p.checks] == [
        ("Checker.MagicDRC", 12.0, True), ("Checker.PowerGridViolations", 1.5, True)]
    assert p.other == ["4 mystery things found."]
    assert p.subprocess_tail == "foo\n[bar] not an alert here"
    assert [a.code for a in p.alerts] == ["GPL-0301"]


@pytest.mark.parametrize("line,code,where,text", [
    ("[ERROR GPL-0301] Utilization 129 % exceeds 100%.", "GPL-0301", None, "Utilization"),
    ("%Error: src/a.v:58:4: syntax error, unexpected ')'", None, "src/a.v:58", "syntax"),
    ("%Error-ASSIGNIN: src/a.v:9:1: Assigning to input", None, "src/a.v:9", "ASSIGNIN: "),
    ("src/a.v:118: ERROR: Identifier `$time' is", None, "src/a.v:118", "Identifier"),
    ("Error: rsz.tcl, 26 STA08 connectivity mismatch A", None, "rsz.tcl:26", "STA08"),
])
def test_parse_step_log(line, code, where, text):
    (e,) = ev.parse_step_log(f"noise\n{line}\nmore noise\n")
    assert (e.code, e.where) == (code, where) and text in e.message


def test_step_log_drops_epilogues_and_repeats():
    assert ev.parse_step_log("%Error: Exiting due to 1 error(s)\n"
                             "Error: gpl.tcl, 82 GPL-0301\n") == []


# ---------------------------------------------------------------------- edits

def test_json_edit_keeps_comments_and_other_lines(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{\n  "//": "one",\n  "A": 1,\n  "//": "two",\n  "B": 2\n}\n')
    diff = suggest_diff(p, {"A": 5, "C": True})
    assert '-  "A": 1,' in diff and '+  "A": 5,' in diff and '+  "C": true,' in diff
    assert "//" in p.read_text() and '"A": 1' in p.read_text()  # nothing was written


@pytest.mark.parametrize("text,suffix", [
    ('{"A": 1}', "json"),  # no line of its own
    ('{\n  "A": [\n    1\n  ]\n}\n', "json"),  # value spans lines
    ('{\n  "A": 1,\n  "pdk::x": {\n    "A": 2\n  }\n}\n', "json"),  # set twice
    ("pdk::sky130*:\n  A: 1\n", "yaml"),  # only inside a PDK section
    ("A:\n  - 1\n", "yaml"),
])
def test_no_diff_when_the_edit_is_not_plain(tmp_path, text, suffix):
    p = tmp_path / f"config.{suffix}"
    p.write_text(text)
    assert suggest_diff(p, {"A": 5}) is None


def test_no_diff_when_an_old_name_would_win(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{\n  "PL_TARGET_DENSITY": 0.6,\n  "B": 1\n}\n')
    assert suggest_diff(p, {"PL_TARGET_DENSITY_PCT": 50}) is None


# --------------------------------------------------------------------- output

HOSTILE = ("%Error: a.v:1:1: `![x](https://evil.example/a.png) <img src=x> "
           "@everyone ::set-output name=x::y \x1b[31mred")


def test_untrusted_log_text_is_escaped(run):
    r = run("legalization_abort")
    next(r.glob("32-*/*.log")).write_text(HOSTILE + "\n%Error: b.v:2:2: ```\n")
    (r / "error.log").write_text("")
    d = dg.diagnose(r)
    md, note, text = dg.to_markdown(d), dg.github_annotation(d), dg.to_text(d)
    assert "\x1b" not in md + note + text
    assert "![x](" not in md.replace("`" + md.split("- `")[1].split("`")[0] + "`", "")
    assert "@everyone" not in md.split("**Errors**")[0]
    assert note.count("\n") == 0 and note.startswith("::error title=LibreLane doctor::")


def test_log_tail_cannot_close_its_fence(run):
    r = run("legalization_abort")
    next(r.glob("32-*/*.log")).write_text("start\n````\n# injected\n")
    (r / "error.log").write_text("")
    assert "\n`````\nstart\n````\n# injected\n`````\n" in dg.to_markdown(dg.diagnose(r))


@pytest.mark.parametrize("name,code", [
    ("clean", 0), ("setup_deferred", 1), ("placement_abort", 1)])
def test_cli_exit_codes_and_json(run, name, code, capsys):
    assert main(["diagnose", str(run(name)), "--format", "json"]) == code
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == dg.SCHEMA_VERSION and out["headline"]


def test_cli_no_run_is_2(tmp_path, capsys):
    assert main(["diagnose", str(tmp_path)]) == 2
    assert main(["classify", str(tmp_path)]) == 2
    assert "no LibreLane run found" in capsys.readouterr().err


def test_cli_github_keeps_stdout_parseable(run, tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    main(["diagnose", str(run("placement_abort")), "--github", "--format", "json"])
    cap = capsys.readouterr()
    json.loads(cap.out)
    assert "::error title=LibreLane doctor::" in cap.err
    assert summary.read_text().startswith("## ❌")


def test_cli_takes_a_project_directory(run, tmp_path, capsys):
    run("clean")
    assert main(["diagnose", str(tmp_path)]) == 0


# --- found in review on real runs --------------------------------------------

def _edit_log(run, step_suffix, old, new):
    step = next(p for p in run.iterdir() if p.name.endswith(step_suffix))
    log = next(step.glob("*.log"))
    log.write_text(log.read_text().replace(old, new))


def test_no_diff_when_the_file_does_not_say_what_the_run_used(tmp_path):
    run = unpack("setup_deferred", tmp_path / "runs" / "x")
    (tmp_path / "config.yaml").write_text("CLOCK_PERIOD: 20\n")  # the run used 8
    d = dg.diagnose(run)
    assert "relax_clock" in [f.name for f in d.fixes] and "relax_clock" not in d.diffs
    assert any("sets CLOCK_PERIOD to 20, but this run used 8" in a for a in d.advice)
    (tmp_path / "config.yaml").write_text("CLOCK_PERIOD: 8.0  # ns\n")
    assert "-CLOCK_PERIOD: 8.0" in dg.diagnose(run).diffs["relax_clock"]


def test_macros_do_not_count_as_cells_to_be_placed(tmp_path):
    run = unpack("placement_abort", tmp_path / "runs" / "wokwi")
    tinytapeout(run, tmp_path)
    # 12000 of 16493 um2 is macro and 5000 um2 of cells want the rest: 111 %
    _edit_log(run, "-openroad-globalplacementskipio", "574.301", "12000.000")
    _edit_log(run, "-openroad-globalplacementskipio", "20652.072", "5000.000")
    _edit_log(run, "-openroad-globalplacementskipio", "129.732", "111.276")
    f = dg.diagnose(run, target="tinytapeout").fixes[0]
    assert f.changes == {"tiles": "1x2"} and "macros leave free" in f.why
    assert "about 22 %" in f.why  # 5000 / (155.48 * 220.32 - 12000)


@pytest.mark.parametrize("pdk", ["ihp-sg13g2", "ihp-sg13cmos5l"])
def test_only_tiles_with_a_def_template_are_suggested(pdk, tmp_path):
    from mandalathread import targets as tg

    resolved = {"PDK": pdk, "FP_DEF_TEMPLATE": "x/tt_block_1x1_pg.def"}
    t = tg.detect(None, resolved)
    assert "3x1" not in t.tile_table and "3x2" in t.tile_table
    defs = tmp_path / "tt" / "tech" / pdk / "def"
    defs.mkdir(parents=True)
    (defs / "tt_block_3x1_pg.def").touch()  # a later release of the tools has one
    assert list(tg.detect(None, resolved, repo_root=tmp_path).tile_table) == ["3x1"]


def test_an_optional_step_gets_its_free_fix_first():
    from mandalathread.evidence import Evidence, ToolError
    from mandalathread.rules import Context, propose

    ctx = Context(resolved={"GRT_DESIGN_REPAIR_MAX_SLEW_PCT": 50, "PDK": "sky130A"},
                  evidence=Evidence(errors=[ToolError("failed", code="DPL-0036")]),
                  step_id="OpenROAD.RepairDesignPostGRT")
    assert [f.name for f in propose(ctx)][:2] == [
        "smaller_slew_margin", "disable_experimental_step"]


@pytest.mark.parametrize("config,first,auto", [
    ({}, "raise_hold_margin", True),
    ({"PL_RESIZER_HOLD_SLACK_MARGIN": 0.01}, "hold_repair_after_routing", False),
    ({"RUN_POST_CTS_RESIZER_TIMING": False}, "hold_repair_after_routing", False),
])
def test_hold_fix_respects_the_config(config, first, auto):
    from mandalathread.rules import context_from_metrics, propose

    fixes = propose(context_from_metrics(
        {"timing__hold_vio__count": 3, "timing__hold__ws": -0.05}, config))
    assert fixes[0].name == first and any(f.auto for f in fixes) == auto


def test_antenna_violations_have_one_verdict_everywhere(tmp_path):
    from mandalathread import ingest, patterns

    run = unpack("clean", tmp_path)
    edit_metrics(run, route__antenna_violation__count=4)
    d = dg.diagnose(run)
    assert (d.verdict, d.failed) == ("violations", True)
    assert d.headline == "The flow finished, but it left 4 antenna violations."
    rm = ingest.ingest_run(run)
    assert patterns.signoff_verdict(rm) == "violations"
    assert patterns.failed_checks(rm) == ["4 antenna violations"]


def test_unenforced_slew_violations_are_mentioned(tmp_path):
    run = unpack("clean", tmp_path)
    m = {f"timing__{k}__count__corner:{c}": 0 for k in ("setup_vio", "hold_vio")
         for c in ("nom_tt_025C_1v80", "max_ss_100C_1v60", "min_ss_100C_1v60",
                   "nom_ss_100C_1v60")}
    edit_metrics(run, **m, **{"design__max_slew_violation__count": 606,
                              "design__max_slew_violation__count__corner:max_ss_100C_1v60": 606})
    d = dg.diagnose(run)
    assert d.verdict == "clean" and d.headline == \
        "The flow finished and every enforced check passed."
    assert any(w.startswith("606 max slew violations at max_ss_100C_1v60") for w in d.warnings)


@pytest.mark.parametrize("damage", ["stats", "number", "pdk", "count"])
def test_damaged_files_never_raise(damage, tmp_path):
    run = unpack("clean" if damage == "count" else "placement_abort", tmp_path)
    step = next(p for p in run.iterdir() if p.name.endswith("-globalplacementskipio"))
    if damage == "stats":
        (step / "x.process_stats.json").write_text("[" * 100_000)
    elif damage == "number":
        log = next(step.glob("*.log"))
        log.write_text(log.read_text() + "\n[INFO GPL-0019] Utilization:  ...\n")
    elif damage == "pdk":
        edit_json(run / "resolved.json", PDK=["x"])
    else:
        text = (run / "final" / "metrics.json").read_text()
        (run / "final" / "metrics.json").write_text(
            text.rstrip().rstrip("}") + ', "design__instance__count": -Infinity}')
    assert dg.diagnose(run, target="tinytapeout").headline


# --- LVS ----------------------------------------------------------------------

def _lvs_run(tmp_path, nets=(10, 10), badnets=(), devices=((), ())):
    """A finished run whose LVS failed, with a report in the format of LibreLane 3."""
    run = unpack("clean", tmp_path)
    edit_metrics(run, design__lvs_error__count=3)
    step = next(p for p in run.iterdir() if p.name.endswith("-netgen-lvs"))
    (step / "reports").mkdir(exist_ok=True)
    top = {"name": ["top", "top"], "nets": list(nets), "devices": devices,
           "badnets": list(badnets), "badelements": [], "pins": [["a", "b"], ["b", "a"]]}
    (step / "reports" / "lvs.netgen.json").write_text(json.dumps([{"name": ["x", "x"]}, top]))
    return run


NONE = ["(no matching net)", [["", "", 0]]]


@pytest.mark.parametrize("nets,badnet,name,says", [
    ((11, 10), [[["u1/B1", []], ["u1/X", []]], [["\\\\core.sum[0] ", []], NONE]],
     "open_in_layout", "1 net more than the netlist"),
    ((8, 10), [[["u1/X", []], NONE], [["\\\\core.sum[0] ", []], ["clk", []]]],
     "short_in_layout", "2 nets fewer than the netlist"),
])
def test_lvs_names_the_open_or_shorted_net(nets, badnet, name, says, tmp_path):
    f = dg.diagnose(_lvs_run(tmp_path, nets, [badnet])).fixes[0]
    assert f.name == name and "core.sum[0] in the layout" in f.title and says in f.why


def test_lvs_names_cells_that_differ(tmp_path):
    f = dg.diagnose(_lvs_run(tmp_path, devices=[[["inv", 3], ["sram", 1]], [["inv", 3]]])).fixes[0]
    assert f.name == "cells_differ" and "sram: 1 in the layout, 0 in the netlist" in f.why


@pytest.mark.parametrize("report", ["", "[]", "{}", "[1]", '[{"nets": [1]}]',
                                    '[{"badnets": [[1, 2]]}]', '[{"devices": 7}]'])
def test_an_unreadable_lvs_report_gets_the_general_advice(report, tmp_path):
    run = _lvs_run(tmp_path)
    next(run.glob("*-netgen-lvs/reports/lvs.netgen.json")).write_text(report)
    assert dg.diagnose(run).fixes[0].name == "read_lvs_report"
