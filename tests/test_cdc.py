"""Clock-crossing screen: committed netlists (no tools), then live Yosys cases."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mandalathread import cdc
from mandalathread.cdc import analyze_netlist, analyze_netlist_file, analyze_verilog

FIX = Path(__file__).parent / "fixtures" / "cdc"
needs_yosys = pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not on PATH")


def test_unsynchronised_crossing_is_found_and_named():
    r = analyze_netlist_file(FIX / "cdc_mutant.netlist.json")
    assert r.status == cdc.FINDINGS
    (f,) = r.findings
    assert (f.signal, f.src_clock, f.dst_clock) == ("crossed_q", "clkA", "clkB")
    assert f.synchronizer_present is False
    assert "data_a" in f.detail and "cdc_mutant.v:" in f.detail


def test_two_flop_synchroniser_is_accepted_on_evidence():
    r = analyze_netlist_file(FIX / "cdc_clean.netlist.json")
    assert (r.status, r.crossings, r.synchronized) == (cdc.NO_FINDINGS, 1, 1)
    assert r.clocks == ["clkA", "clkB"]
    assert "clean" not in r.summary.lower()
    assert r.to_dict()["limits"]


def test_registers_without_reset_are_listed_and_are_not_a_crossing():
    r = analyze_netlist_file(FIX / "xprop_mutant.netlist.json")
    assert r.unreset == ["state"] and r.findings == []
    assert analyze_netlist_file(FIX / "xprop_clean.netlist.json").unreset == []


def _netlist(cells, ports=None):
    return {"modules": {"t": {
        "attributes": {"top": "1"},
        "ports": ports or {"clk": {"direction": "input", "bits": [2]}},
        "cells": cells, "netnames": {}}}}


def _dff(clk, d, q):
    return {"type": "$_DFF_P_", "connections": {"C": [clk], "D": [d], "Q": [q]}}


def test_what_cannot_be_followed_is_not_checked(tmp_path):
    for cells, why in [
        ({"u1": {"type": "ram", "connections": {"q": [5]}}, "f": _dff(2, 5, 6)}, "ram"),
        ({"f": _dff("x", 5, 6)}, "no clock"),
        ({}, "no registers"),
    ]:
        r = analyze_netlist(_netlist(cells))
        assert r.status == cdc.NOT_CHECKED, cells
        assert why in r.summary and r.summary.startswith("Not checked")
    assert analyze_netlist({}).status == cdc.NOT_CHECKED
    broken = tmp_path / "x.json"
    broken.write_text("ERROR")
    assert analyze_netlist_file(broken).status == cdc.NOT_CHECKED


def test_mapped_yosys_cells_are_understood():
    ports = {"a": {"direction": "input", "bits": [2]},
             "b": {"direction": "input", "bits": [3]}}
    r = analyze_netlist(_netlist({"f1": _dff(2, 9, 5), "f2": _dff(3, 5, 6)}, ports))
    assert len(r.findings) == 1
    r = analyze_netlist(_netlist(
        {"f1": _dff(2, 9, 5), "f2": _dff(3, 5, 6), "f3": _dff(3, 6, 7)}, ports))
    assert (r.status, r.synchronized) == (cdc.NO_FINDINGS, 1)


HEAD = "input clkA, input clkB, input rst, input [3:0] d, output [3:0] o"
SRC = "reg [3:0] a; always @(posedge clkA) if (rst) a <= 0; else a <= d;\n"

CASES = {
    # name: (body, number of findings, words in the first detail)
    "logic": ("reg q, q2; always @(posedge clkB) begin q <= a[0] & a[1]; q2 <= q; end "
              "assign o = q2;", 1, "glitch"),
    "one_flop": ("reg q; always @(posedge clkB) q <= a[0]; assign o = q;", 1,
                 "no second flop"),
    "early_use": ("reg q, q2; always @(posedge clkB) begin q <= a[0]; q2 <= q; end "
                  "assign o = q ^ q2;", 1, "before the second flop"),
    "sync": ("reg q, q2; always @(posedge clkB) begin q <= a[0]; q2 <= q; end "
             "assign o = q2;", 0, ""),
    "sync_vector": ("reg [2:0] s; always @(posedge clkB) s <= {s[1:0], a[0]}; "
                    "assign o = s[2];", 0, ""),
    "sync_inverted": ("reg q, q2; always @(posedge clkB) begin q <= ~a[0]; q2 <= q; "
                      "end assign o = q2;", 0, ""),
    "enable": ("reg [3:0] q; always @(posedge clkB) if (a[0]) q <= d; assign o = q;", 1,
               "enable"),
    "same_clock_other_edge": ("reg q; always @(negedge clkA) q <= a[0]; assign o = q;",
                              0, ""),
    "gated_same_clock": ("wire g = clkA & a[1]; reg q; always @(posedge g) q <= a[0]; "
                         "assign o = q;", 0, ""),
    "divided": ("reg h; always @(posedge clkA) if (rst) h <= 0; else h <= ~h; reg q; "
                "always @(posedge h) q <= a[0]; assign o = q;", 1, "no second flop"),
    "async_reset": ("reg q; always @(posedge clkB or posedge a[0]) if (a[0]) q <= 0; "
                    "else q <= d[0]; assign o = q;", 1, "asynchronous reset"),
    "reset_sync": ("reg [1:0] r; always @(posedge clkB or posedge a[0]) if (a[0]) r <= 0;"
                   " else r <= {r[0], 1'b1}; reg q; always @(posedge clkB or negedge r[1])"
                   " if (!r[1]) q <= 0; else q <= d[0]; assign o = q;", 0, ""),
    "memory": ("reg [3:0] m [0:15]; always @(posedge clkA) if (a[0]) m[a] <= d; reg [3:0] "
               "q; always @(posedge clkB) q <= m[d]; assign o = q;", 1, "memory"),
    # clkB clocks no register directly, so only the mux shows that it is a clock.
    "muxed_clock": ("wire c = d[0] ? clkA : clkB; reg q; always @(posedge c) q <= a[0]; "
                    "assign o = q;", 1, "no second flop"),
    "gate_with_muxed_enable": ("wire g = clkA & (d[0] ? a[1] : a[2]); reg q; "
                               "always @(posedge g) q <= a[0]; assign o = q;", 0, ""),
    "tristate_bus": ("reg b; always @(posedge clkB) b <= d[1]; wire t; "
                     "assign t = d[0] ? a[0] : 1'bz; assign t = d[0] ? 1'bz : b; reg q; "
                     "always @(posedge clkB) q <= t; assign o = q;", 1, "glitch"),
}


@needs_yosys
@pytest.mark.parametrize("name", CASES)
def test_live_cases(tmp_path, name):
    body, n, words = CASES[name]
    f = tmp_path / f"{name}.v"
    f.write_text(f"module t({HEAD});\n{SRC}{body}\nendmodule\n")
    r = analyze_verilog(f, "t")
    assert r.not_checked == []
    assert len(r.findings) == n, (r.findings, r.summary)
    if n:
        assert words in r.findings[0].detail


@needs_yosys
def test_live_crossing_through_a_submodule_in_another_file(tmp_path):
    top, sub = tmp_path / "top file;x.v", tmp_path / "sub.v"
    top.write_text(f"module t({HEAD});\n{SRC}wire w; sub u(a[0], a[1], w); reg q; "
                   "always @(posedge clkB) q <= w; assign o = q;\nendmodule\n")
    sub.write_text("module sub(input x, input y, output z); assign z = x | y; endmodule\n")
    assert [f.signal for f in analyze_verilog([top, sub], "t").findings] == ["q"]
    # Without the submodule nothing can be said about the crossing.
    r = analyze_verilog(top, "t")
    assert r.status == cdc.NOT_CHECKED and "sub" in r.summary


@needs_yosys
def test_live_bus_with_bitwise_synchronisers_needs_review(tmp_path):
    f = tmp_path / "bus.v"
    f.write_text(f"module t({HEAD});\n{SRC}reg [3:0] q, q2; always @(posedge clkB) begin "
                 "q <= a; q2 <= q; end assign o = q2;\nendmodule\n")
    r = analyze_verilog(f, "t")
    assert r.status == cdc.NO_FINDINGS and r.synchronized == 4
    assert "gray" in r.review[0]


@needs_yosys
def test_live_syntax_error_is_not_checked(tmp_path):
    f = tmp_path / "bad.v"
    f.write_text("module t(input a, output b) assign b = a; endmodule\n")
    r = analyze_verilog(f, "t")
    assert r.status == cdc.NOT_CHECKED and "syntax error" in r.summary
    assert analyze_verilog(f, "t; shell touch x").status == cdc.NOT_CHECKED


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        analyze_verilog(tmp_path / "none.v", "t")


def test_a_net_with_two_drivers_is_not_checked():
    ports = {"a": {"direction": "input", "bits": [2]},
             "b": {"direction": "input", "bits": [3]}}
    r = analyze_netlist(_netlist({"f1": _dff(2, 3, 5), "f2": _dff(2, 5, 5)}, ports))
    assert r.status == cdc.NOT_CHECKED and "more than one driver" in r.summary


@pytest.mark.parametrize("text", [
    "[]", "null", '{"modules": {"t": []}}', '{"modules": {"t": {"attributes": null}}}',
    '{"modules": {"t": {"cells": {"a": {"type": 5}}}}}',
    '{"modules": {"t": {"cells": {"a": {"type": "$dff", "connections": '
    '{"CLK": [2], "D": [3], "Q": [4, 5]}}}}}}', "[" * 100_000])
def test_json_that_is_not_a_netlist_is_not_checked(tmp_path, text):
    f = tmp_path / "x.json"
    f.write_text(text)
    assert analyze_netlist_file(f).status == cdc.NOT_CHECKED
