"""What the step before a checker wrote. The files are cut from our own runs."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from mandalathread import reports

DIR = Path(__file__).resolve().parent / "fixtures" / "reports"


def text(name):
    return (DIR / name).read_text()


def test_yosys_loop_has_a_place():
    ((message, where),) = reports.yosys_checks(text("synth_loop.rpt"))
    assert message == "combinational loop in module ihp_counter."
    assert where == "/work/src/ihp_counter.v:21"


def test_yosys_bits_are_one_finding():
    assert reports.yosys_checks(text("synth_drivers.rpt")) == [
        ("rx_byte[7:0] in module tt_um_spi has more than one driver", None)]
    assert reports.yosys_checks(text("synth_undriven.rpt")) == [
        ("uio_oe[7:0] in module tt_um_tapewright_pwm is used but nothing drives it", None)]


def test_latch():
    assert reports.latches(text("latch.rpt")) == [
        ("latch for target in module gf180_counter", "/work/src/gf180_counter.v:21")]


@pytest.mark.parametrize("name, instance, signal, power", [
    ("pins_signal.txt", "u_pwm", ["rst_n"], []), ("pins_power.txt", "u_pwm", [], ["VDPWR"]),
    ("pins_top.txt", "tt_um_i2s", ["clk", "ena", "rst_n", "ui_in[7:0]", "uio_in[7:0]"], [])])
def test_disconnected_pins(name, instance, signal, power):
    (p,) = reports.disconnected_pins(text(name))
    assert (p.instance, p.signal, p.power) == (instance, signal, power)


def test_route_errors():
    r = reports.route_errors(text("route_short.drc"))
    assert r.total == r.on_obstruction == 4 and dict(r.layers) == {"met4": 4}
    assert r.text == "4 Short on met4, the first at (186.2, 181.5) µm"


def test_coverage_and_the_net_behind_it():
    c = reports.coverage(text("checks_unclocked.rpt"))
    assert (c.unclocked, c.unconstrained) == (31, 41) and c.unclocked_pins[0] == "_250_/CLK"
    assert reports.clock_nets(c.unclocked_pins, text("unclocked.nl.v")) == ["bclk"]
    assert reports.coverage("Warning: There is 1 unclocked register/latch pin.\n").unclocked == 1
    assert reports.coverage("") == reports.Coverage()


def test_worst_path():
    p = reports.worst_path(text("max_io.rpt"))
    assert (p.start, p.end, p.from_input, p.to_output) == ("uio_in[1]", "uio_out[4]", True, True)
    assert p.external_ns == 32 and p.slack_ns == pytest.approx(-13.232659)


def test_a_macro_with_nets_and_one_without():
    nl = " logo u_logo ();\n ram \\u_ram[0]  (.clk(clk),\n    .d({a, b}));\n"
    assert not reports.instance_has_nets("u_logo", nl)
    assert reports.instance_has_nets("u_ram[0]", nl) and not reports.instance_has_nets("x", nl)


@pytest.mark.parametrize("reader", [
    reports.yosys_checks, reports.latches, reports.disconnected_pins, reports.route_errors,
    reports.coverage, reports.worst_path])
def test_readers_survive_any_text(reader):
    whole = "".join(p.read_text() for p in sorted(DIR.iterdir()))
    for cut in range(0, len(whole), 97):
        reader(whole[cut:cut + 700])
    for odd in ("", "\0", "│" * 5000, "Startpoint: a\nEndpoint: b\n 1..2 slack (VIOLATED)",
                "violation type:\nbbox = (1..2, 3) - (1, 2) on Layer m"):
        reader(odd)


def test_readers_are_fast_on_large_reports():
    start = time.perf_counter()
    for reader in (reports.worst_path, reports.coverage, reports.black_boxes,
                   lambda t: reports.instance_has_nets("u", t)):
        for unit in ("\n", " ", "inout [\n", "Startpoint: a\n 1.0", " u (.a(b"):
            reader("Startpoint: a\n" + unit * 40_000)
    assert time.perf_counter() - start < 10
