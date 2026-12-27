"""Faults that every check of a run passes. The lines are those of the real tools."""

from __future__ import annotations

import time

import pytest
from test_diagnose_causes import names, run, step  # noqa: F401

from mandalathread import diagnose as dg
from mandalathread import doubts
from mandalathread import gates as gt
from mandalathread.patterns import signoff_verdict

NAMES = {"VDD_PIN": "VPWR", "GND_PIN": "VGND", "SCL_POWER_PINS": ["VPWR", "VPB"],
         "SCL_GROUND_PINS": ["VGND", "VNB"]}


# ---------------------------------------------------------------- the supply

@pytest.mark.parametrize("entry, says, right", [
    ("u VPWR VPWR VGND VGND", "has its pin VGND on the net VPWR", "u VPWR VGND VPWR VGND"),
    ("u VPWR VGND VGND VPWR", "has its pin VGND on the net VPWR", "u VPWR VGND VPWR VGND"),
    ("u VGND VPWR VPWR VGND", "has its pin VPWR on the net VGND", "u VPWR VGND VPWR VGND"),
    ("u VPWR VPWR vccd1 vssd1", "has both vccd1 and vssd1 on the net VPWR", ""),
    ("u VPWR VGND VPWR VGND", None, None), ("u VPWR VGND vccd1 vssd1", None, None),
    ("u_.* vdda vssa VPWR VGND", None, None), ("u VPWR VGND", None, None), ("", None, None)])
def test_the_order_of_a_macro_connection(entry, says, right):
    w = doubts.macro_power(NAMES | {"PDN_MACRO_CONNECTIONS": [entry]})
    assert (w and w.says) == says and (w and w.right) == right


@pytest.mark.parametrize("value", [None, 5, "u VPWR VPWR VGND VGND", [None], [["a"]], {"a": 1}])
def test_an_odd_value_is_no_finding(value):
    assert doubts.macro_power(NAMES | {"PDN_MACRO_CONNECTIONS": value}) is None


def test_a_macro_without_ground_is_not_clean(run):  # noqa: F811
    r = run("clean", **NAMES, PDN_MACRO_CONNECTIONS=["u_pwm VPWR VPWR VGND VGND"])
    d = dg.diagnose(r)
    assert d.verdict == gt.INCOMPLETE and "u_pwm has its pin VGND on the net VPWR" in d.headline
    assert names(d)[0] == "macro_supply_mixed_up"
    assert "u_pwm VPWR VGND VPWR VGND" in d.fixes[0].title
    assert dg.github_annotation(d).startswith("::warning ")


# ------------------------------------------------------------ parameters

TOP = """// parameter N = 9
module dotprod4 #(
    parameter integer N = 4,  // slots
    parameter [7:0] W = 8'h10
) (input clk);
  parameter LATE = 3;
  localparam M = 7;
endmodule
"""


@pytest.fixture
def project(run, tmp_path):  # noqa: F811
    def make(source=TOP, name="a.v", **resolved):
        src = tmp_path / "src"
        src.mkdir(exist_ok=True)
        (src / name).write_text(source)
        return run("clean", VERILOG_FILES=[str(src / name)], **resolved)
    return make


@pytest.mark.parametrize("given, said", [
    ("N=2", "Synthesis used N = 2, from SYNTH_PARAMETERS. The source of dotprod4 says 4"),
    ("W=17", "says 8'h10"), ("LATE=1", "says 3"),
    ("N=4", ""), ("W=16", ""), ("N=32'd4", ""), ("M=1", ""), ("UNKNOWN=1", ""), ("N", "")])
def test_a_parameter_that_only_synthesis_sees(project, given, said):
    d = dg.diagnose(project(SYNTH_PARAMETERS=[given]))
    assert said in " ".join(d.doubts) and bool(d.doubts) == bool(said)
    # it can be on purpose, so the verdict stays
    assert d.verdict == gt.CLEAN and not d.failed


# --------------------------------------------------------------- headers

@pytest.mark.parametrize("old, new, found", [
    ("`define A 7'h21", "`define A 7'h42", True),
    ("`define A 7'h42  // rev A", "`define A 7'h42 /* rev C */", False)])
def test_two_headers_with_one_name(project, tmp_path, old, new, found):
    r = project('`include "p.vh"\n' + TOP, VERILOG_INCLUDE_DIRS=[str(tmp_path / "src" / "inc")])
    (tmp_path / "src" / "inc").mkdir()
    (tmp_path / "src" / "p.vh").write_text(old + "\n")
    (tmp_path / "src" / "inc" / "p.vh").write_text(new + "\n")
    said = " ".join(dg.diagnose(r).doubts)
    assert ("takes the one beside the source, src/p.vh" in said) == found
    (tmp_path / "src" / "p.vh").unlink()
    assert not dg.diagnose(r).doubts


# ---------------------------------------------------------- part selects

def test_bits_that_do_not_exist(project, tmp_path):
    r = project()
    src = tmp_path / "src" / "a.v"
    (step(r, "-verilator-lint") / "verilator-lint.log").write_text(
        f"%Warning-SELRANGE: {src}:3:49: Extracting 16 bits from only 8 bit number\n"
        "    : ... note: In instance 'x'\n"
        f"%Warning-SELRANGE: {src}:3:49: Selection index out of range: 15:0 outside 7:0\n"
        f"%Warning-WIDTHEXPAND: {src}:4:48: Operator SUB expects 32 bits\n"
        "%Warning-SELRANGE: /pdk/cells.v:9:1: Selection index out of range: 1:0 outside 0:0\n")
    d = dg.diagnose(r)
    assert len(d.doubts) == 1 and d.doubts[0].startswith("src/a.v:3: Extracting 16 bits")
    assert d.doubts[0] in dg.to_text(d) and "Check this" in dg.to_markdown(d)
    assert d.to_dict()["doubts"] == d.doubts and signoff_verdict_of(r) == gt.CLEAN
    note = dg.github_annotation(d)
    assert note.startswith("::warning ") and "Check this: src/a.v:3" in note


def signoff_verdict_of(r):
    from mandalathread.ingest import ingest_run

    return signoff_verdict(ingest_run(r))


def test_yosys_says_it_when_there_was_no_lint(project, tmp_path):
    r = project()
    (step(r, "-verilator-lint") / "verilator-lint.log").write_text("")
    (step(r, "-yosys-synthesis") / "yosys-synthesis.log").write_text(
        f"{tmp_path}/src/a.v:3: Warning: Range [15:0] select out of bounds on signal `\\ui_in': "
        "Setting 8 MSB bits to undef.\n")
    assert "src/a.v:3: Range [15:0] select out of bounds" in dg.diagnose(r).doubts[0]


def test_a_clean_run_has_none(run):  # noqa: F811
    d = dg.diagnose(run("clean"))
    assert not d.doubts and dg.github_annotation(d).startswith("::notice ")


@pytest.mark.parametrize("part", [
    "/*", '"\\', 'module dotprod4 ', "parameter ", "N= ", "parameter N= ", ' `include "', "//", "'"])
def test_a_hostile_source_is_read_quickly(project, tmp_path, part):
    r = project(part * (1_000_000 // len(part)), SYNTH_PARAMETERS=["N=2"],
                VERILOG_INCLUDE_DIRS=[str(tmp_path)])
    start = time.monotonic()
    dg.diagnose(r)
    assert time.monotonic() - start < 5
