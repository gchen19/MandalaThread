"""Reading a design: hierarchy, wires, clocks and resets, and where netlists come from."""

from __future__ import annotations

import copy
import os
import shutil
from pathlib import Path

import netlists as n
import pytest

from mandalathread.netlist import build_design, load_design
from mandalathread.netlist_flat import split_flat_name
from mandalathread.netlist_source import RTL, RUN_HEADER, InspectError, Loaded, localize

DESIGNS = Path(__file__).resolve().parent.parent / "designs"
needs_yosys = pytest.mark.skipif(shutil.which("yosys") is None, reason="Yosys not installed")

RTL_TEXT = """\
module top(input clk, input rst_n, input [3:0] a, output [3:0] y);
  wire [3:0] m;
  sub #(.W(4)) u_1(.clk(clk), .rst_n(rst_n), .d(a), .q(m));
  sub #(.W(4)) u_2(.clk(clk), .rst_n(rst_n), .d(m), .q(y));
endmodule
module sub #(parameter W = 1)(input clk, input rst_n, input [W-1:0] d, output reg [W-1:0] q);
  always @(posedge clk) if (!rst_n) q <= 0; else q <= d ^ `MASK;
endmodule
"""


def _bundles(mod):
    label = {x.id: x.label for x in mod.nodes}
    out = {}
    for b in mod.bundles:
        for s, d, nets in ((b.a, b.b, b.ab), (b.b, b.a, b.ba)):
            if nets:
                out[label[s], label[d]] = nets
    return out


def test_hierarchy_wires_clocks_and_resets(tmp_path):
    d = load_design(n.write(tmp_path / "soc.json", n.SOC))
    assert _bundles(d.modules["soc"]) == {
        ("din", "u_a"): {"din": 8}, ("u_a", "u_b"): {"mid": 8}, ("u_b", "dout"): {"dout": 8}}
    assert [(c.name, c.ff_bits, c.source) for c in d.clocks] == [("clk", 16, "input")]
    assert [(r.name, r.kind, r.active, r.ff_bits) for r in d.resets] == [
        ("rst_n", "async", "low", 16)]
    assert d.modules["stage"].paths == [("u_a",), ("u_b",)]
    assert d.crossings() == []


def test_leaf_module_shows_registers_through_logic(tmp_path):
    d = load_design(n.write(tmp_path / "soc.json", n.SOC))
    inside = d.registers(d.find_module("stage"))
    assert set(_bundles(inside)) == {("d", "q"), ("q", "q")}
    assert {x.kind for x in inside.nodes} == {"port", "register"}


def test_two_clocks_give_a_crossing_candidate(tmp_path):
    data = copy.deepcopy(n.SOC)
    top = data["modules"]["soc"]
    top["ports"]["clk2"] = n.port("input", [4])
    top["netnames"].update(n.nets(clk2=[4]))
    top["cells"]["u_b"]["connections"]["clk"] = [4]
    (c,) = load_design(n.write(tmp_path / "x.json", data)).crossings()
    assert (c.src_clock, c.dst_clock, c.related) == ("clk", "clk2", False)
    assert c.examples == ["mid -> dout"] or "u_a" in c.examples[0]


def test_flattened_netlist_recovers_blocks_and_says_so(tmp_path):
    d = load_design(n.run(tmp_path / "run"))
    assert d.kind == RUN_HEADER and d.recovered
    assert ("u_a", "u_b") in _bundles(d.modules["soc"])
    assert "flattened" in d.notes[0] and "soc.v" in d.notes[0]


def test_unknown_module_names_the_known_ones(tmp_path):
    d = load_design(n.write(tmp_path / "soc.json", n.SOC))
    with pytest.raises(InspectError, match="no module or instance named 'nope'.*stage"):
        d.find_module("nope")
    assert d.find_module("u_b").label == "stage"


def test_no_design_is_an_error_not_an_empty_picture(tmp_path):
    with pytest.raises(InspectError):
        load_design(tmp_path)
    with pytest.raises(InspectError, match="does not exist"):
        load_design(tmp_path / "missing")
    empty = {"modules": {"soc": {"attributes": {"top": 1}, "ports": {}, "cells": {},
                                 "netnames": {}}}}
    with pytest.raises(InspectError, match="empty"):
        load_design(n.write(tmp_path / "e.json", empty))


def test_split_flat_name():
    assert split_flat_name("$flatten\\u_soc.\\u_bus.$procdff$12") == ("u_soc", "u_bus")
    assert split_flat_name("$procdff$12") == ()


def test_localize_prefers_the_longest_matching_tail(tmp_path):
    for rel in ("proj/src/a/x.v", "proj/x.v"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    assert localize("/w/ci/src/a/x.v", [tmp_path / "proj"]) == tmp_path / "proj/src/a/x.v"
    assert localize("/w/ci/src/a/y.v", [tmp_path / "proj"]) is None


def _one(cells, ports=None, **nets):
    """A netlist with the single module ``m``."""
    return {"modules": {"m": {"attributes": {"top": "1"}, "cells": cells,
                              "ports": {k: n.port(*v) for k, v in (ports or {}).items()},
                              "netnames": n.nets(**nets)}}}


def _cell(kind, inputs, outputs, **params):
    return {**n.instance(kind, inputs, outputs), "parameters": params}


def _gate_and(a, b, y):
    return _cell("$and", {"A": [a], "B": [b]}, {"Y": [y]}, A_WIDTH=1, B_WIDTH=1, Y_WIDTH=1)


def _flop(clk, d, q):
    return _cell("$dff", {"CLK": [clk], "D": [d]}, {"Q": [q]}, WIDTH=1, CLK_POLARITY=1)


def test_every_driver_of_a_shared_wire_is_drawn(tmp_path):
    """Two tri-state drivers on one wire, and two pads on one inout wire."""
    ends = {"ports": {}, "cells": {}, "netnames": {}, "attributes": {"blackbox": 1}}
    pad = {**n.instance("pad", {}, {}), "port_directions": {"io": "inout"},
           "connections": {"io": [7]}}
    data = _one({"d1": n.instance("drv", {}, {"y": [5]}), "d2": n.instance("drv", {}, {"y": [5]}),
                 "s": n.instance("snk", {"a": [5]}, {}), "p1": pad, "p2": copy.deepcopy(pad)},
                {"ext": ("inout", [7])}, bus=[5], ext=[7])
    data["modules"].update(drv=ends, snk=ends, pad=ends)
    d = load_design(n.write(tmp_path / "t.json", data))
    assert set(_bundles(d.main)) == {
        ("d1", "s"), ("d2", "s"), ("p1", "p2"), ("p2", "p1"),
        ("p1", "ext"), ("ext", "p1"), ("p2", "ext"), ("ext", "p2")}


def test_cells_without_pin_directions_are_reported(tmp_path):
    data = _one({"u": {"type": "ip", "connections": {"a": [2]}}}, {"a": ("input", [2])}, a=[2])
    (note,) = load_design(n.write(tmp_path / "t.json", data)).notes
    assert "does not say which pins are inputs" in note and "ip" in note


def test_gate_level_registers_have_edges_and_resets(tmp_path):
    data = _one({"a": _cell("$_DFFE_NP_", {"C": [2], "D": [4], "E": [4]}, {"Q": [5]}),
                 "b": _cell("$_DFF_PN0_", {"C": [2], "D": [4], "R": [3]}, {"Q": [6]}),
                 "c": _cell("$_SDFF_PP1_", {"C": [2], "D": [4], "R": [9]}, {"Q": [7]}),
                 "d": _cell("$_DLATCH_N_", {"E": [2], "D": [4]}, {"Q": [8]})},
                {"clk": ("input", [2]), "rst_n": ("input", [3]), "clr": ("input", [9])},
                clk=[2], rst_n=[3], d=[4], clr=[9])
    d = load_design(n.write(tmp_path / "t.json", data))
    assert {(c.edge, c.ff_bits + c.latch_bits) for c in d.clocks} == {
        ("falling", 1), ("rising", 2), ("level", 1)}
    assert {(r.name, r.kind, r.active) for r in d.resets} == {
        (None, "none", ""), ("rst_n", "async", "low"), ("clr", "sync", "high")}


def test_gated_clocks_stay_apart_and_an_enable_is_no_clock(tmp_path):
    """``x`` runs on ``ca & en`` and ``y`` on ``cb & en``; neither gated net has a name."""
    data = _one({"g1": _gate_and(2, 4, 10), "g2": _gate_and(3, 4, 11),
                 "x": _flop(10, 5, 6), "y": _flop(11, 6, 7)},
                {"clk_a": ("input", [2]), "clk_b": ("input", [3]), "en": ("input", [4]),
                 "d": ("input", [5])}, clk_a=[2], clk_b=[3], en=[4], d=[5], x=[6], y=[7])
    d = load_design(n.write(tmp_path / "t.json", data))
    assert sorted(c.parents for c in d.clocks) == [["clk_a"], ["clk_b"]]
    (c,) = d.crossings()
    assert c.src_clock != c.dst_clock and not c.related and c.examples == ["x -> y"]


def test_a_divided_clock_has_the_same_origin(tmp_path):
    data = _one({"div": _flop(2, 5, 6), "q": _flop(2, 5, 7), "z": _flop(6, 7, 8)},
                {"clk": ("input", [2]), "d": ("input", [5])}, clk=[2], d=[5], div=[6], q=[7],
                z=[8])
    (c,) = load_design(n.write(tmp_path / "t.json", data)).crossings()
    assert (c.src_clock, c.dst_clock, c.related) == ("clk", "div", True)


def test_sign_extension_is_a_connection(tmp_path):
    data = _one({"s": _cell("$pos", {"A": [4]}, {"Y": [5, 6]}, A_SIGNED=1, A_WIDTH=1, Y_WIDTH=2),
                 "q": _flop(2, 6, 7)}, {"clk": ("input", [2]), "a": ("input", [4])},
                clk=[2], a=[4], q=[7])
    d = load_design(n.write(tmp_path / "t.json", data))
    assert ("a", "q") in _bundles(d.registers(d.main))


def test_an_instance_in_a_generate_block_is_one_block():
    """slang names its scope in ``hdlname``; that scope is not a module."""
    data = copy.deepcopy(n.SOC)
    cells = data["modules"]["soc"]["cells"]
    cells["g[0].u_a"] = {**cells.pop("u_a"), "attributes": {"hdlname": "g[0] u_a"}}
    d = build_design(Loaded(data, RTL, "soc"))
    assert ("g[0].u_a", "u_b") in _bundles(d.main)


@pytest.mark.parametrize("breakage", [
    lambda m: m.update(cells=[]), lambda m: m.update(ports=None),
    lambda m: m["cells"]["u_a"].pop("type"), lambda m: m["netnames"].update(x={}),
    lambda m: m["ports"]["clk"].update(bits=[None]),
    lambda m: m["cells"]["u_a"]["connections"].update(clk=3)])
def test_a_broken_netlist_is_an_error(tmp_path, breakage):
    data = copy.deepcopy(n.SOC)
    breakage(data["modules"]["soc"])
    with pytest.raises(InspectError, match="not a usable Yosys JSON netlist"):
        load_design(n.write(tmp_path / "x.json", data))


def test_a_bad_file_pattern_or_yaml_is_an_error(tmp_path):
    n.write(tmp_path / "config.json", {"DESIGN_NAME": "t", "VERILOG_FILES": ["dir::**x/*.v"]})
    with pytest.raises(InspectError):
        load_design(tmp_path)
    (tmp_path / "config.json").unlink()
    (tmp_path / "info.yaml").write_text("project: {when: 2024-99-99}")
    with pytest.raises(InspectError, match="info.yaml"):
        load_design(tmp_path)


# --- with Yosys ---------------------------------------------------------------------------


def _project(root: Path, text: str = RTL_TEXT, name: str = "top.v") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)
    # JSON is YAML, and quotes any file name.
    n.write(root / "config.json", {"DESIGN_NAME": "top", "VERILOG_FILES": [f"dir::{name}"],
                                   "VERILOG_DEFINES": ["MASK=4'h5"], "CLOCK_PORT": "clk"})
    return root


@needs_yosys
def test_rtl_with_parameters_and_defines(tmp_path):
    d = load_design(_project(tmp_path / "p"))
    assert d.kind == RTL
    assert ("u_1", "u_2") in _bundles(d.modules["top"])
    assert d.find_module("sub").paths == [("u_1",), ("u_2",)]


@needs_yosys
@pytest.mark.parametrize("folder,name", [
    ("with space", "my top.v"), ("p", "a;b.v"), ("q", 'x"; exec -- touch pwned; #.v')])
def test_odd_file_names_are_read_and_never_run(tmp_path, monkeypatch, folder, name):
    monkeypatch.chdir(tmp_path)
    d = load_design(_project(tmp_path / folder, name=name))
    assert ("u_1", "u_2") in _bundles(d.modules["top"])
    assert not list(tmp_path.rglob("pwned*"))


@needs_yosys
def test_yosys_error_is_passed_on(tmp_path):
    with pytest.raises(InspectError) as e:
        load_design(_project(tmp_path / "p", RTL_TEXT.replace("wire [3:0] m;", "wire [3:0 m;")))
    assert "syntax error" in str(e.value) and "top.v" in str(e.value)


def _run_with_netlist(root: Path, tag: str, when: int, netlist: bool = True) -> Path:
    run = root / "runs" / tag
    n.write(run / "resolved.json", {"DESIGN_NAME": "soc", "VERILOG_FILES": [str(root / "top.v")]})
    (run / "01-verilator-lint").mkdir()
    if netlist:
        n.write(run / "05-yosys-jsonheader" / "soc.h.json", n.SOC)
    os.utime(run / "resolved.json", (when, when))
    return run


def test_without_yosys_a_design_directory_uses_its_newest_netlist(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    root = _project(tmp_path / "p")
    with pytest.raises(InspectError, match="Yosys is not on PATH"):
        load_design(root)
    _run_with_netlist(root, "old", 1000)
    _run_with_netlist(root, "good", 2000)
    _run_with_netlist(root, "died_early", 3000, netlist=False)
    d = load_design(root)
    assert d.kind == RUN_HEADER
    assert d.notes[0].startswith("Read from the run good, because Yosys is not on PATH.")


def test_without_yosys_a_missing_source_is_still_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    root = _project(tmp_path / "p")
    _run_with_netlist(root, "good", 2000)
    (root / "top.v").unlink()
    with pytest.raises(InspectError, match="source files not found"):
        load_design(root)


@needs_yosys
def test_missing_source_is_named(tmp_path):
    p = _project(tmp_path / "p")
    (p / "top.v").unlink()
    with pytest.raises(InspectError, match="top.v"):
        load_design(p)


@needs_yosys
def test_a_real_soc_matches_its_rtl():
    """The instance pairs were read off ``rv32_soc.v``."""
    d = load_design(DESIGNS / "rv32_core")
    assert d.main.label == "rv32_soc"
    got = {frozenset(k) for k in _bundles(d.main)}
    slaves = ("u_ram", "u_gpio", "u_uart", "u_mtimer", "u_clint", "u_plic", "u_pwr")
    known = {x.label for x in d.main.nodes}
    for s in slaves:
        if s in known:
            assert frozenset(("u_bus", s)) in got
    assert {frozenset(("u_cpu", "u_bridge")), frozenset(("u_bridge", "u_bus")),
            frozenset(("u_uart", "u_plic")), frozenset(("u_plic", "u_cpu"))} <= got
    assert frozenset(("u_cpu", "u_bus")) not in got  # only through the bridge
    assert frozenset(("u_cpu", "u_ram")) not in got


@needs_yosys
def test_memory_written_on_two_clocks_shows_both(tmp_path):
    d = load_design(_project(tmp_path / "p", """\
module top(input ca, input cb, input wa, input wb, input [2:0] a, input [3:0] d, output [3:0] q);
  reg [3:0] m[0:7];
  always @(posedge ca) if (wa) m[a] <= d;
  always @(posedge cb) if (wb) m[a] <= ~d;
  assign q = m[a];
endmodule
"""))
    assert {c.name for c in d.clocks} == {"ca", "cb"}
    assert sum(c.mem_bits for c in d.clocks) == 32
    assert any("written on 2 clocks" in x for x in d.notes)
