"""Causes that the fault-injection study found without an answer, or with a poor one.

Each case is a captured run that is made to end the way the real one did. The log lines are
those of the real tools."""

from __future__ import annotations

import json
import os

import pytest
from captured_runs import edit_json, edit_metrics, unpack
from test_diagnose_causes import names, run, sta, step, stop_at  # noqa: F401

from mandalathread import diagnose as dg
from mandalathread import evidence as ev


def first(d):
    assert d.fixes, d.headline
    return d.fixes[0]


# ------------------------------------------------------------- tool messages

def test_a_layer_of_another_pdk(run):  # noqa: F811
    r = run("placement_abort", PDK="ihp-sg13g2", RT_MAX_LAYER="met4")
    stop_at(r, "openroad-globalplacement", "[ERROR GRT-0005] Layer met4 not found.")
    f = first(dg.diagnose(r))
    assert f.name == "layer_of_another_pdk" and "RT_MAX_LAYER" in f.title
    assert "TopMetal2" in f.why and not f.changes


def test_macro_pins_outside_the_die(run):  # noqa: F811
    r = run("placement_abort", DIE_AREA=[0, 0, 300, 250],
            MACROS={"pwm": {"instances": {"u_pwm": {"location": [170, 70]}}}})
    stop_at(r, "openroad-globalrouting",
            "[WARNING GRT-0039] Found pin clk outside die area in instance u_pwm.\n"
            "[WARNING GRT-0039] Found pin ena outside die area in instance u_pwm.\n"
            "[ERROR GRT-0028] Found 2 pins outside die area.")
    f = first(dg.diagnose(r))
    assert f.title.startswith("Move u_pwm") and "2 pins of u_pwm" in f.why
    assert "[170, 70]" in f.why


SLOPE = ("[ERROR RSZ-0090] Max transition time from SDC is 0.040ns. Best achievable transition "
         "time is 0.043ns with a load of 0.01pF")


@pytest.mark.parametrize("resolved, name", [
    ({"MAX_TRANSITION_CONSTRAINT": 0.04}, "raise_max_transition"),
    ({"MAX_TRANSITION_CONSTRAINT": 0.75, "MACROS": {"sram": {}}}, "macro_lib_max_transition"),
    ({"MAX_TRANSITION_CONSTRAINT": 0.75}, "max_transition_source")])
def test_who_asks_for_a_slope_that_no_buffer_makes(run, resolved, name):  # noqa: F811
    r = run("placement_abort", **resolved)
    stop_at(r, "openroad-repairdesignpostgpl", SLOPE)
    assert first(dg.diagnose(r)).name == name


@pytest.mark.parametrize("line, name, says", [
    (r"ui_in[0]", "escape_pin_brackets", r"ui_in\[0\]"),
    (r"clk", "add_missing_pins", "Add ui_in[0]")])
def test_the_pin_order_file(run, tmp_path, line, name, says):  # noqa: F811
    r = run("placement_abort", IO_PIN_ORDER_CFG=str(tmp_path / "pins.cfg"))
    (tmp_path / "pins.cfg").write_text(f"#N\n{line}\n")
    stop_at(r, "odb-customioplacement", "\n".join(
        f"[ERROR] ui_in[{i}] not found in config but found in design." for i in range(30)))
    d = dg.diagnose(r)
    assert first(d).name == name and says in first(d).title
    # counted before the list is cut
    assert "(and 29 more)" in d.headline and "and 22 more" in dg.to_text(d)
    assert "and 22 more" in dg.to_markdown(d) and d.to_dict()["error_count"] == 30


@pytest.mark.parametrize("line, title", [
    ("@min_distance=12", "Remove @min_distance=12 from pins.cfg"),
    ("#N", "Move at least 3 pins from side N")])
def test_too_many_pins_on_one_side(run, tmp_path, line, title):  # noqa: F811
    r = run("placement_abort", IO_PIN_ORDER_CFG=str(tmp_path / "pins.cfg"))
    (tmp_path / "pins.cfg").write_text(line + "\n")
    stop_at(r, "odb-customioplacement", "[ERROR] The N side of the floorplan doesn't have enough "
            "slots for all the pins: 16 pins/13 slots.")
    assert first(dg.diagnose(r)).title.startswith(title)


@pytest.mark.parametrize("netlist, title", [
    ("  pwm u_pwm_ch0 (\n", "Write u_pwm_ch0 instead of u_pwm"),
    ("  other u1 (\n", "Check the instance name u_pwm")])
def test_a_macro_instance_that_is_not_in_the_netlist(run, netlist, title):  # noqa: F811
    r = run("placement_abort", MACROS={"pwm": {"instances": {"u_pwm": {}}}})
    for p in r.glob("*-yosys-synthesis/*.nl.v"):
        p.unlink()
    (step(r, "-yosys-synthesis") / "x.nl.v").write_text("module x;\n" + netlist)
    stop_at(r, "openroad-checkmacroinstances", "[ERROR] No macro instance u_pwm found.")
    assert first(dg.diagnose(r)).title.startswith(title)


@pytest.mark.parametrize("resolved, key", [
    ({}, "DRT_THREADS"), ({"OPENROAD_THREADS": 8}, "OPENROAD_THREADS")])  # LibreLane 3.0, 3.1
def test_threads_that_the_machine_does_not_give(run, resolved, key):  # noqa: F811
    r = run("placement_abort", **resolved)
    stop_at(r, "openroad-detailedrouting",
            "OMP: Error #34: System unable to allocate necessary resources for OMP thread:\n"
            "Signal 6 received\n 1# main in /bin/openroad")
    d = dg.diagnose(r)
    assert "unable to allocate" in d.headline and first(d).name == "machine_limit"
    assert key in first(d).title
    assert "without an error message" not in dg.to_text(d)


def test_a_line_of_an_sdc_file(run):  # noqa: F811
    r = run("placement_abort")
    d90 = stop_at(r, "openroad-staprepnr")
    # this step runs one process per corner, so it has no log of its own
    (r / "error.log").write_text(
        "Subprocess had a non-zero exit.\nSubprocess had a non-zero exit.\nLast 2 line(s):\n"
        "Warning: top.sdc line 2, pin 'r_reg/Q' not found.\n"
        "Error: top.sdc line 2, empty ports/pins/nets argument.\n\n"
        f"Full log file: 'runs/RUN_1/{d90.name}/nom_ss_100C_1v60/sta.log'\n")
    (d90 / "config.json").write_text('{"meta": {"step": "OpenROAD.STAPrePNR"}}')
    d = dg.diagnose(r)
    assert "top.sdc:2" in d.headline and "r_reg/Q" in d.headline
    assert first(d).title == "Correct line 2 of top.sdc."
    assert d.log_path == f"{d90.name}/nom_ss_100C_1v60/sta.log"


@pytest.mark.parametrize("place", ["../../x", "/etc"])
def test_a_log_name_cannot_lead_out_of_the_run(run, place):  # noqa: F811
    r = run("placement_abort")
    d90 = stop_at(r, "openroad-staprepnr")
    (r / "error.log").write_text(
        f"Last 1 line(s):\nx\n\nFull log file: 'a/{d90.name}/{place}/../../sta.log'\n")
    assert dg.diagnose(r).log_path is None


def test_diodes_on_every_net(run):  # noqa: F811
    r = run("legalization_abort", "HEURISTIC_ANTENNA_THRESHOLD: 0.09\n",
            HEURISTIC_ANTENNA_THRESHOLD=0.09, RUN_HEURISTIC_DIODE_INSERTION=True)
    d90 = stop_at(r, "odb-heuristicdiodeinsertion", "[ERROR DPL-0036] Detailed placement failed.")
    (d90 / "config.json").write_text('{"meta": {"step": "Odb.HeuristicDiodeInsertion"}}')
    assert first(dg.diagnose(r)).changes == {"HEURISTIC_ANTENNA_THRESHOLD": 90}


# ------------------------------------------------- lines of another step

def test_lines_of_another_step_are_not_the_reason(run):  # noqa: F811
    r = run("placement_abort")
    other = 'Error while reading cell "bitcell" (byte position 7): Unknown layer'
    # Magic writes this to a side log of its step
    (step(r, "-yosys-synthesis") / "macro.get_bbox.log").write_text(other + "\n")
    d90 = stop_at(r, "klayout-render")
    (d90 / "klayout-render.log").write_text("The layout has multiple top cells in Layout.top_cell\n")
    (r / "error.log").write_text(other + "\n")
    d = dg.diagnose(r)
    assert "multiple top cells" in d.headline and "bitcell" not in d.headline
    assert not d.errors
    also = " ".join(d.warnings)
    assert "yosys-synthesis" in also and "bitcell" in also


def test_a_line_that_nobody_printed_still_counts(run):  # noqa: F811
    r = run("placement_abort")
    d90 = stop_at(r, "klayout-render")
    (d90 / "klayout-render.log").write_text("Loading\n")
    (r / "error.log").write_text("Something odd happened\n")
    assert "Something odd happened" in dg.diagnose(r).headline


def test_a_row_of_a_table_is_not_quoted_as_the_reason(run):  # noqa: F811
    r = run("placement_abort")
    d90 = stop_at(r, "openroad-resizertimingpostcts")
    (d90 / "openroad-resizertimingpostcts.log").write_text("  890 |  8 | 798 | _2319_/D\n")
    d = dg.diagnose(r)
    assert d.headline.endswith("without an error message.") and "ran out of memory" in dg.to_text(d)


# ------------------------------------------------------------- hold and corners

GATED = """Startpoint: _568_ (rising edge-triggered flip-flop clocked by clk)
Endpoint: _275_ (rising clock gating-check end-point clocked by clk)
Path Group: gated clock
"""


def hold(r, slack):
    m = json.loads((r / "final" / "metrics.json").read_text())
    edit_metrics(r, **{k: (3 if "vio__count" in k else slack) for k in m
                       if k.startswith(("timing__hold_vio__count", "timing__hold__ws"))})


def test_a_clock_gated_by_logic(run):  # noqa: F811
    r = run("clean")
    hold(r, -9.873)
    for c in json.loads((r / "resolved.json").read_text())["STA_CORNERS"]:
        sta(r, "min.rpt", GATED, c)
    f = first(dg.diagnose(r))
    assert f.name == "clock_gate_in_logic" and "_275_" in f.title


def test_a_large_hold_miss_is_not_a_matter_of_buffers(run):  # noqa: F811
    r = run("clean")
    hold(r, -9.873)
    assert names(dg.diagnose(r)) == ["hold_miss_from_clock"]


@pytest.mark.parametrize("key", ["SETUP_VIOLATION_CORNERS", "TIMING_VIOLATION_CORNERS"])
def test_the_corner_setting_that_matches_nothing(run, key):  # noqa: F811
    r = run("clean", **{key: ["*_zz_*"]})
    d = dg.diagnose(r)
    f = next(f for f in d.fixes if f.name == "fix_corner_wildcard")
    assert key in f.title and "covers no corner" in d.headline
    assert "0 setup violations" not in d.headline


# --------------------------------------------------------- the run before this one

@pytest.fixture
def two(tmp_path):
    def make(name, before, now):
        (tmp_path / "config.yaml").write_text("PDK: sky130A\n")
        runs = []
        for tag, resolved in (("RUN_1", before), ("RUN_2", now)):
            r = unpack(name, tmp_path / "runs" / tag)
            edit_json(r / "resolved.json", **resolved)
            t = 1_700_000_000 + 1000 * len(runs)
            for p in r.rglob("*"):
                os.utime(p, (t, t))
            runs.append(r)
        return runs
    return make


def test_a_change_that_did_nothing_is_not_proposed_again(two):
    _, r = two("setup_deferred", {"CLOCK_PERIOD": 8}, {"CLOCK_PERIOD": 9.5})
    d = dg.diagnose(r)
    assert "RUN_1" in d.since_last_run and "CLOCK_PERIOD went from 8 to 9.5" in d.since_last_run
    assert "stayed at" in d.since_last_run and "unlikely to help" in d.since_last_run
    assert d.since_last_run in dg.to_text(d) and "since_last_run" in d.to_dict()
    if len(d.fixes) > 1:
        assert "CLOCK_PERIOD" not in d.fixes[0].changes


def test_the_same_error_with_the_same_numbers(two):
    _, r = two("placement_abort", {"PL_TARGET_DENSITY_PCT": 60}, {"PL_TARGET_DENSITY_PCT": 65})
    assert "had no effect on it" in dg.diagnose(r).since_last_run


@pytest.mark.parametrize("now", [{}, {"DESIGN_NAME": "another"}])
def test_nothing_to_compare(two, now):
    _, r = two("placement_abort", {}, now)
    assert dg.diagnose(r).since_last_run == ""


def test_the_older_run_is_not_compared_with_the_newer(two):
    r, _ = two("placement_abort", {"PL_TARGET_DENSITY_PCT": 60}, {"PL_TARGET_DENSITY_PCT": 65})
    assert dg.diagnose(r).since_last_run == ""


def test_a_start_and_gate_are_read_from_the_first_path_only():
    from mandalathread.reports import gated_by

    assert gated_by(GATED) == ("_275_", "_568_")
    plain = GATED.replace("rising clock gating-check end-point", "rising edge-triggered flip-flop")
    assert gated_by(plain + GATED) is None and gated_by("") is None


def test_an_unmarked_openmp_line():
    e = ev.parse_step_log("OMP: Error #34: System unable to allocate necessary resources for "
                          "OMP thread:\n")
    assert [x.message for x in e] == ["System unable to allocate necessary resources for OMP thread"]
