"""Equivalence check: committed logs (no tools), then live Yosys runs."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mandalathread.lec import _difference_module, parse_lec_log, run_lec

FIX = Path(__file__).parent / "fixtures" / "lec"
needs_yosys = pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not on PATH")


def _rtl(a, b, c):
    return (a & b) | c


def _mutant(a, b, c):
    return (a | b) | c


def test_logs_of_a_combinational_miter():
    r = parse_lec_log((FIX / "clean.yosys.log").read_text(), top="aoi")
    assert (r.equivalent, r.counterexample, r.error) == (True, None, "")
    r = parse_lec_log((FIX / "mutant.yosys.log").read_text(), top="aoi")
    assert r.equivalent is False
    assert set(r.counterexample) == {"in_a", "in_b", "in_c"}
    v = [r.counterexample[k] for k in ("in_a", "in_b", "in_c")]
    assert _rtl(*v) != _mutant(*v)


def test_a_log_without_verdict_is_inconclusive():
    r = parse_lec_log("x.v:3: ERROR: syntax error\n", top="aoi")
    assert r.status == "inconclusive" and not r.conclusive
    assert "syntax error" in r.error
    assert parse_lec_log("").equivalent is None


def test_port_names_are_escaped_in_the_generated_module():
    text = _difference_module({"a[0]": {"direction": "input", "bits": [2]},
                               "y": {"direction": "output", "bits": [3]}})
    assert "input [0:0] \\a[0] ," in text or "input [0:0] \\a[0] )" in text


COUNTER = """module m(input clk, input rst_n, input en, output [3:0] q, output top);
  reg [3:0] count;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) count <= 0; else if (en) count <= count + {step};
  assign q = count; assign top = count == {last};
endmodule
"""


def _write(path, text):
    path.write_text(text)
    return path


@needs_yosys
def test_live_combinational_pair():
    assert run_lec(FIX / "aoi.v", FIX / "aoi_netlist_clean.v", "aoi").equivalent is True
    r = run_lec(FIX / "aoi.v", FIX / "aoi_netlist_mutant.v", "aoi")
    assert r.equivalent is False
    v = [r.counterexample[k] for k in ("a", "b", "c")]
    assert _rtl(*v) != _mutant(*v)


@needs_yosys
def test_live_sequential_file_equals_itself(tmp_path):
    f = _write(tmp_path / "a b;c.v", COUNTER.format(step=1, last=15))
    r = run_lec(f, f, "m")
    assert r.status == "equivalent", r.error
    assert "induction" in r.method


@needs_yosys
def test_live_rtl_against_its_own_synthesis(tmp_path):
    from mandalathread import _yosys

    f = _write(tmp_path / "m.v", COUNTER.format(step=1, last=15))
    net = tmp_path / "net.v"
    _yosys.run([f"read_verilog {_yosys.quote(f)}", "synth -top m",
                f"write_verilog -noattr {_yosys.quote(net)}"])
    if "$_" in net.read_text():
        pytest.skip("this Yosys writes internal cells into the netlist")
    assert run_lec(f, net, "m").equivalent is True


@needs_yosys
def test_live_difference_comes_with_the_way_to_reach_it(tmp_path):
    good = _write(tmp_path / "good.v", COUNTER.format(step=1, last=2))
    bad = _write(tmp_path / "bad.v", COUNTER.format(step=1, last=3))
    r = run_lec(good, bad, "m")
    assert r.status == "not equivalent"
    assert set(r.differing_outputs) == {"top"}
    # Replay the trace on a model: the outputs must really differ in the last cycle.
    count = None
    for step, cycle in enumerate(r.trace, 1):
        if cycle["rst_n"] == 0:
            count = 0
        if step == len(r.trace):
            assert (count == 2) != (count == 3)
        elif cycle["rst_n"] and cycle["en"] and count is not None:
            count = (count + 1) % 16
    assert r.counterexample == r.trace[-1]


@needs_yosys
def test_live_deep_difference_is_never_called_equivalent(tmp_path):
    wide = COUNTER.replace("[3:0]", "[15:0]")
    good = _write(tmp_path / "good.v", wide.format(step=1, last=40000))
    bad = _write(tmp_path / "bad.v", wide.format(step=1, last=40001))
    r = run_lec(good, bad, "m")
    assert r.status == "inconclusive"
    assert "no difference shows in the first" in r.error


UNDEFINED = {
    # An output with no driver is unknown: neither equal nor a proven difference.
    "undriven": "module m(input a, output y); wire n; assign y = n; endmodule\n",
    "loop": "module m(input a, output y); wire n; assign n = ~n; assign y = n; endmodule\n",
}


@needs_yosys
@pytest.mark.parametrize("name", UNDEFINED)
def test_live_undefined_netlists_are_inconclusive(tmp_path, name):
    good = _write(tmp_path / "good.v", "module m(input a, output y); assign y = a; "
                                       "endmodule\n")
    r = run_lec(good, _write(tmp_path / "bad.v", UNDEFINED[name]), "m")
    assert r.status == "inconclusive", r
    assert r.error


@needs_yosys
def test_live_what_the_method_cannot_handle_is_inconclusive(tmp_path):
    one = COUNTER.format(step=1, last=15)
    f = _write(tmp_path / "m.v", one)
    cases = {
        "clock": one.replace("posedge clk", "negedge clk"),
        "ports": one.replace("output top", "output top, input VPWR"),
        "latches": "module m(input clk, input rst_n, input en, output reg [3:0] q, output "
                   "top); always @* if (en) q = 4'd1; assign top = clk; endmodule\n",
        "missing": "module m(input clk, input rst_n, input en, output [3:0] q, output top);"
                   " sky130_fd_sc_hd__buf_2 u(.A(clk), .X(top)); endmodule\n",
        "ERROR": "module m(input clk\n",
    }
    for word, text in cases.items():
        r = run_lec(f, _write(tmp_path / f"{word}.v", text), "m")
        assert r.status == "inconclusive", (word, r)
        assert word in r.error or word == "missing" and ".lib" in r.error, r.error


@needs_yosys
def test_live_cells_without_pins_are_ignored(tmp_path):
    f = _write(tmp_path / "m.v", COUNTER.format(step=1, last=15))
    g = _write(tmp_path / "n.v", COUNTER.format(step=1, last=15).replace(
        "endmodule", "  lib_tapcell TAP_1 ();\nendmodule"))
    assert run_lec(f, g, "m").equivalent is True


def test_missing_input_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        run_lec(tmp_path / "none.v", tmp_path / "none.v", "m")


HEAD = "module m(input clk, input a, input b, output y);\n"
# netlist body -> a word of the reason. The RTL is ``y = a & b``. A solver takes two
# drivers of one net as a contradiction, and from that it can prove anything.
NOT_DIGITAL = {
    "assign y = a & b; assign y = a | b;": "more than one driver",
    "assign y = a & b; assign y = a;": "more than one driver",
    "assign y = a & b; assign y = 1'b0;": "more than one driver",
    "wire n = a & b; assign n = a | b; assign y = n;": "more than one driver",
    "assign y = a ? b : 1'bz;": "tri-state",
    "assign y = a & b; assign a = b;": "more than one driver",
    "": "is empty",
}


@needs_yosys
@pytest.mark.parametrize("body", NOT_DIGITAL)
def test_live_shorted_and_tristate_netlists_are_inconclusive(tmp_path, body):
    good = _write(tmp_path / "good.v", HEAD + "assign y = a & b; endmodule\n")
    bad = _write(tmp_path / "bad.v", HEAD + body + " endmodule\n")
    r = run_lec(good, bad, "m")
    assert r.status == "inconclusive"
    assert NOT_DIGITAL[body] in r.error


@needs_yosys
def test_live_shorted_register_is_inconclusive(tmp_path):
    good = _write(tmp_path / "good.v", COUNTER.format(step=1, last=15))
    bad = _write(tmp_path / "bad.v", COUNTER.format(step=1, last=15).replace(
        "endmodule", "assign q[0] = q[1];\nendmodule"))
    r = run_lec(good, bad, "m")
    assert r.status == "inconclusive" and "more than one driver" in r.error


@needs_yosys
def test_live_set_and_reset_priority_is_not_guessed(tmp_path):
    # Yosys 0.33 reads both files as the same flop.
    text = ("module m(input clk, input s, input r, input d, output reg q);\n"
            "always @(posedge clk or posedge s or posedge r)\n"
            "  if ({0}) q <= {1}; else if ({2}) q <= {3}; else q <= d;\nendmodule\n")
    a = _write(tmp_path / "a.v", text.format("s", 1, "r", 0))
    b = _write(tmp_path / "b.v", text.format("r", 0, "s", 1))
    assert run_lec(a, b, "m").equivalent is not True


@needs_yosys
def test_live_changed_memory_is_not_equivalent(tmp_path):
    # equiv_simple -short -undef "proves" this pair.
    text = ("module m(input clk, input we, input [1:0] a, input d, output q);\n"
            "reg r [0:3]; always @(posedge clk) if (we) r[a] <= {}d;\n"
            "assign q = r[a];\nendmodule\n")
    a, b = _write(tmp_path / "a.v", text.format("")), _write(tmp_path / "b.v",
                                                              text.format("~"))
    assert run_lec(a, a, "m").equivalent is True
    assert run_lec(a, b, "m").equivalent is False


@needs_yosys
def test_live_assertions_and_messages_are_not_part_of_the_design(tmp_path):
    a = _write(tmp_path / "a.v", HEAD + "assign y = a; always @* assert (a);\n"
               "always @* assume (0);\nalways @(posedge clk) $display(\"x\");\nendmodule\n")
    same = _write(tmp_path / "b.v", HEAD + "assign y = a; endmodule\n")
    other = _write(tmp_path / "c.v", HEAD + "assign y = ~a; endmodule\n")
    r = run_lec(a, same, "m")
    assert r.equivalent is True, r.error
    assert r.to_dict()["assumes"]
    assert run_lec(a, other, "m").equivalent is False


@needs_yosys
def test_live_name_of_a_dropped_register_bit_does_not_stop_the_proof(tmp_path):
    rtl = ("module m(input clk, input d, output q);\nreg [2:0] s;\n"
           "always @(posedge clk) s <= {s[1:0], d};\nassign q = s[1];\nendmodule\n")
    net = ("module m(input clk, input d, output q);\nwire [2:0] s;\n"
           "reg a, b; always @(posedge clk) begin a <= d; b <= a; end\n"
           "assign s[0] = a; assign s[1] = b; assign q = s[1];\nendmodule\n")
    a, b = _write(tmp_path / "a.v", rtl), _write(tmp_path / "b.v", net)
    r = run_lec(a, b, "m")
    assert r.equivalent is True, r.error
    # An output that floats is still an output.
    c = _write(tmp_path / "c.v", net.replace("assign q = s[1]", "assign q = s[2]"))
    assert run_lec(a, c, "m").status == "inconclusive"
