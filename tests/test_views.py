"""The three functions, and the command line on top of them."""

from __future__ import annotations

import argparse
import json
import shutil

import netlists as n
import pytest

from mandalathread.netlist_source import InspectError
from mandalathread.render import path_page, path_text
from mandalathread.views import (
    block_diagram, design_overview, explain_path, register_cli)


def _cli(*argv: str) -> int:
    p = argparse.ArgumentParser()
    register_cli(p.add_subparsers(required=True))
    args = p.parse_args(argv)
    return args.func(args)


@pytest.fixture
def soc(tmp_path):
    return n.write(tmp_path / "soc.json", n.SOC)


@pytest.fixture
def run(tmp_path):
    return n.run(tmp_path / "run")


def test_overview(soc):
    o = design_overview(soc)
    assert o["top"] == "soc" and o["summary"].startswith("2 blocks of 1 module, 16 register bits")
    assert {m["name"]: (m["instances"], m["register_bits"]) for m in o["modules"]} == {
        "soc": (1, 16), "stage": (2, 8)}
    assert {"from": "u_a", "to": "u_b", "wires": 8, "nets": "mid [8]"} in o["connections"]
    assert "left_out" not in o
    json.dumps(o)


def test_overview_is_capped_and_says_so(tmp_path):
    o = design_overview(n.write(tmp_path / "s.json", n.star(75)))
    assert len(o["connections"]) == 60 and o["left_out"] == {"connections": 15}


@pytest.mark.parametrize("fmt,start", [
    ("mermaid", "flowchart LR"), ("svg", "<svg "), ("html", "<!DOCTYPE html>"),
    ("dot", "digraph")])
def test_formats(soc, tmp_path, fmt, start):
    got = block_diagram(soc, format=fmt)
    assert got["content"].startswith(start) and "file" not in got
    out = tmp_path / f"x.{fmt}"
    got = block_diagram(soc, format=fmt, out=out)
    assert got["file"] == str(out) and "content" not in got
    assert out.read_text().startswith(start)


def test_module_and_bad_format(soc):
    got = block_diagram(soc, module="stage")
    assert got["module"] == "stage" and any("feeds the next one" in x for x in got["notes"])
    with pytest.raises(InspectError, match="unknown format"):
        block_diagram(soc, format="png")


def test_failing_path_through_the_blocks(run):
    x = explain_path(run)
    assert x["violated"] and x["slack_ns"] == -0.5 and x["corner"] == "nom_ss_100C_1v60"
    assert (x["launch_ns"], x["capture_edge_ns"], x["setup_ns"]) == (0.1, 1.0, 0.05)
    assert [(s["cell"], s["block"], s["basis"]) for s in x["stages"]] == [
        ("_10_", "u_a", "named"),
        ("fanout7", "u_a", "buffer"),  # repeats a signal of u_a
        ("_20_", None, "unknown"),  # between the two: names cannot tell
    ]
    assert x["stages"][2]["between"] == ["u_a", "u_b"]
    assert [leg["block"] for leg in x["route"]] == ["u_a", "u_a or u_b"]
    assert x["start"]["register"] == "mid[0]" and x["end"]["block"] == "u_b"
    # Cell and wire delay add up to the arrival time.
    assert x["path_ns"] == 1.2 and x["cells_ns"] == 1.14 and x["wires_ns"] == 0.06
    assert x["die_um"] == [0, 0, 100, 50]
    assert (x["stages"][1]["x_um"], x["stages"][1]["y_um"]) == (30, 20)
    assert x["inserted_buffers"]["count"] == 1
    assert "misses setup by 0.5 ns" in x["summary"]


def test_a_cut_off_search_infers_no_block(run, monkeypatch):
    """Two flops in ``u_a`` around an unnamed cell make it likely to be there too."""
    for f in run.glob("*/*.nl.v"):
        f.write_text(f.read_text().replace("\\dout[0]", "\\mid[1]"))
    assert explain_path(run)["stages"][2]["basis"] == "likely"
    monkeypatch.setattr("mandalathread.views_path.MAX_CONE", 2)
    assert explain_path(run)["stages"][2]["basis"] == "unknown"


def test_path_without_failure_is_not_called_failing(tmp_path):
    ok = n.CHECKS.replace("-0.500000   slack (VIOLATED)", "0.500000   slack (MET)")
    x = explain_path(n.run(tmp_path / "run", ok))
    assert not x["violated"] and "meets setup with 0.5 ns to spare" in x["summary"]


def _earlier_step(run, corner, text):
    n_dir = run / "12-openroad-staprepnr" / corner
    n_dir.mkdir(parents=True)
    (n_dir / "checks.rpt").write_text(text.replace("nom_ss_100C_1v60", corner))


def test_the_last_analysis_counts_not_the_worst(tmp_path):
    """The flow repairs timing: a miss before placement is not the state of the run."""
    ok = n.CHECKS.replace("-0.500000   slack (VIOLATED)", "0.500000   slack (MET)").replace(
        "nom_ss_100C_1v60", "nom_tt_025C_1v80")
    run = n.run(tmp_path / "run", ok)
    mid = run / "31-openroad-stamidpnr"
    mid.mkdir()
    old = run / "51-openroad-stapostpnr"
    next(old.glob("*/checks.rpt")).rename(mid / "checks.rpt")
    shutil.rmtree(old)
    _earlier_step(run, "nom_tt_025C_1v80", n.CHECKS)
    _earlier_step(run, "nom_ss_100C_1v60", n.CHECKS)
    x = explain_path(run)
    assert not x["violated"] and x["corner"] == "nom_tt_025C_1v80"
    assert x["report"].startswith("31-")
    notes = " ".join(x["notes"])
    assert "no sign-off timing" in notes
    assert "miss of 0.5 ns at corner nom_ss_100C_1v60" in notes


def test_a_miss_at_a_corner_that_is_not_enforced_says_so(run):
    resolved = json.loads((run / "resolved.json").read_text())
    n.write(run / "resolved.json", {**resolved, "TIMING_VIOLATION_CORNERS": ["*tt*"]})
    assert any("does not enforce setup at nom_ss" in x for x in explain_path(run)["notes"])
    n.write(run / "resolved.json", {**resolved, "TIMING_VIOLATION_CORNERS": ["*"]})
    assert not any("does not enforce" in x for x in explain_path(run)["notes"])


def test_an_ideal_clock_edge_has_a_slew_column(tmp_path):
    text = n.CHECKS.replace("                                  1.000000    1.000000   clock clk",
                            "                      0.150000    1.000000    1.000000   clock clk")
    assert text != n.CHECKS
    assert explain_path(n.run(tmp_path / "run", text))["capture_edge_ns"] == 1.0


def test_macros_count_as_blocks(run):
    """The header of a design made of black boxes: the path does have blocks."""
    header = next(run.glob("*/*.h.json"))
    box = {"ports": {}, "cells": {}, "netnames": {}, "attributes": {"blackbox": 1}}
    data = {"modules": {"soc": {**n.SOC["modules"]["soc"]}, "stage": box}}
    header.write_text(json.dumps(data))
    x = explain_path(run)
    assert x["stages"][0]["block"] == "u_a"
    assert not any("single block" in note for note in x["notes"])


@pytest.mark.parametrize("old,new", [
    ("0.100000    0.400000    0.500000", "0.100..    0.400000    0.500000"),
    ("0.800000   data required time", ".. data required time")])
def test_a_garbled_report_does_not_crash(tmp_path, old, new):
    run = n.run(tmp_path / "run", n.CHECKS.replace(old, new))
    try:
        path_page(explain_path(run))
    except InspectError:
        pass


@pytest.mark.parametrize("top_area,inside", [(50.0, True), (10.0, False)])
def test_area_says_whether_it_includes_the_instances(run, top_area, inside):
    """Yosys changed what the area of a module covers; the total tells which it is."""
    n.write(run / "02-yosys-synthesis/reports/stat.json", {
        "modules": {"\\soc": {"area": top_area}, "\\stage": {"area": 20.0}},
        "design": {"area": 50.0}})
    o = design_overview(run)
    assert o["modules"][0]["area_um2"] == top_area
    assert ("leaves out the instances" in o["size_note"]) is not inside


def test_a_run_netlist_does_not_claim_that_there_is_no_reset(run):
    header = next(run.glob("*/*.h.json"))
    data = json.loads(header.read_text())
    for c in data["modules"]["soc"]["cells"].values():
        if c["type"] == "$adff":
            c["type"] = "$dff"
            for part in (c["connections"], c["port_directions"]):
                part.pop("ARST")
    header.write_text(json.dumps(data))
    page = block_diagram(run, format="html")["content"]
    assert "none visible" in page and "no reset" not in page


def test_path_without_netlists_or_placement(run):
    for p in [*run.glob("*/*.nl.v"), *run.glob("*/*.h.json"), *run.glob("*/*.def")]:
        p.unlink()
    x = explain_path(run)
    assert all(s["block"] is None for s in x["stages"])
    assert x["die_um"] is None and any("blocks are not known" in s for s in x["notes"])
    assert not any("single block" in s for s in x["notes"])  # nobody knows that
    assert "unknown" in path_text(x) and "On the die" not in path_page(x)


def test_path_errors(run, tmp_path):
    with pytest.raises(InspectError, match="path 7 does not exist; the reports list 1"):
        explain_path(run, 7)
    with pytest.raises(InspectError, match="is not a LibreLane run"):
        explain_path(tmp_path / "nothing")
    next(run.glob("*/*/checks.rpt")).unlink()
    with pytest.raises(InspectError, match="no timing report"):
        explain_path(run)


def test_run_page_shows_path_and_label(run):
    page = block_diagram(run, format="html")["content"]
    assert "Failing timing path" in page and "On the die" in page
    assert "flattened" in page  # what the drawing is based on
    assert "mt-on" in page.split("</style>")[1]  # blocks on the path are outlined


def test_cli(soc, run, tmp_path, capsys):
    assert _cli("inspect", str(soc)) == 0
    assert capsys.readouterr().out.startswith("soc: 2 blocks")
    assert _cli("inspect", str(soc), "--format", "json") == 0
    assert json.loads(capsys.readouterr().out)["top"] == "soc"
    out = tmp_path / "a page.html"
    assert _cli("inspect", str(soc), "--format", "html", "-o", str(out)) == 0
    assert out.exists() and str(out) in capsys.readouterr().out
    assert _cli("path", str(run)) == 0
    assert "misses setup" in capsys.readouterr().out
    assert _cli("inspect", str(tmp_path / "none")) == 2
    assert "does not exist" in capsys.readouterr().err


def test_terminal_output_has_no_control_characters(tmp_path, capsys):
    data = {"modules": {"soc\x1b[31m": n.SOC["modules"]["soc"], "stage": n.STAGE}}
    assert _cli("inspect", str(n.write(tmp_path / "x.json", data))) == 0
    assert "\x1b" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["::error::pwned", "x\n::error::pwned", "##[error]pwned"])
def test_a_name_cannot_start_a_workflow_command(tmp_path, capsys, name):
    data = {"modules": {name: n.SOC["modules"]["soc"], "stage": n.STAGE}}
    f = str(n.write(tmp_path / "x.json", data))
    for extra in ([], ["--format", "svg"], ["--format", "mermaid"], ["--module", name]):
        _cli("inspect", f, *extra)
    got = capsys.readouterr()
    for line in (got.out + got.err).splitlines():
        assert not line.strip().startswith(("::", "##["))
