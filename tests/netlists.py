"""Small hand-written designs for the structure views: they need no Yosys.

``SOC`` is what Yosys writes for::

    module soc(input clk, input rst_n, input [7:0] din, output [7:0] dout);
      wire [7:0] mid;
      stage u_a(.clk(clk), .rst_n(rst_n), .d(din), .q(mid));
      stage u_b(.clk(clk), .rst_n(rst_n), .d(mid), .q(dout));
    endmodule
    module stage(input clk, input rst_n, input [7:0] d, output reg [7:0] q);
      always @(posedge clk or negedge rst_n) if (!rst_n) q <= 0; else q <= ~d;
    endmodule

``run`` builds a LibreLane run of the same design, flattened, with a failing path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def port(direction: str, bits: list[Any]) -> dict[str, Any]:
    return {"direction": direction, "bits": bits}


def nets(**bits: list[Any]) -> dict[str, Any]:
    return {k: {"hide_name": 0, "bits": v, "attributes": {}} for k, v in bits.items()}


def dff(d: list[Any], q: list[Any], clk: int = 2, rst: int = 3, **attrs: str) -> dict[str, Any]:
    return {"type": "$adff", "attributes": attrs,
            "parameters": {"WIDTH": len(q), "CLK_POLARITY": 1, "ARST_POLARITY": 0,
                           "ARST_VALUE": 0},
            "port_directions": {"CLK": "input", "ARST": "input", "D": "input", "Q": "output"},
            "connections": {"CLK": [clk], "ARST": [rst], "D": d, "Q": q}}


def invert(a: list[Any], y: list[Any]) -> dict[str, Any]:
    return {"type": "$not", "parameters": {"A_WIDTH": len(a), "Y_WIDTH": len(y)},
            "port_directions": {"A": "input", "Y": "output"}, "connections": {"A": a, "Y": y}}


def instance(module: str, inputs: dict[str, list[Any]], outputs: dict[str, list[Any]]
             ) -> dict[str, Any]:
    return {"type": module, "parameters": {}, "attributes": {},
            "port_directions": {**dict.fromkeys(inputs, "input"),
                                **dict.fromkeys(outputs, "output")},
            "connections": {**inputs, **outputs}}


IN, MID, OUT = list(range(10, 18)), list(range(20, 28)), list(range(30, 38))
STAGE = {
    "ports": {"clk": port("input", [2]), "rst_n": port("input", [3]),
              "d": port("input", IN), "q": port("output", OUT)},
    "cells": {"$not$1": invert(IN, MID), "$procdff$2": dff(MID, OUT)},
    "netnames": nets(clk=[2], rst_n=[3], d=IN, q=OUT),
}
SOC: dict[str, Any] = {"modules": {
    "soc": {
        "attributes": {"top": "1"},
        "ports": {"clk": port("input", [2]), "rst_n": port("input", [3]),
                  "din": port("input", IN), "dout": port("output", OUT)},
        "cells": {
            "u_a": instance("stage", {"clk": [2], "rst_n": [3], "d": IN}, {"q": MID}),
            "u_b": instance("stage", {"clk": [2], "rst_n": [3], "d": MID}, {"q": OUT}),
        },
        "netnames": nets(clk=[2], rst_n=[3], din=IN, mid=MID, dout=OUT),
    },
    "stage": STAGE,
}}


def star(n: int) -> dict[str, Any]:
    """A hub that feeds ``n`` blocks one bit each."""
    bits = list(range(100, 100 + n))
    leaf = {"ports": {"clk": port("input", [2]), "i": port("input", [3])},
            "cells": {"$ff": {**dff([3], [4], 2), "type": "$dff", "connections": {
                "CLK": [2], "D": [3], "Q": [4]}}}, "netnames": nets(clk=[2], i=[3], r=[4])}
    hub = {"ports": {"clk": port("input", [2]), "o": port("output", bits)},
           "cells": {"$ff": {**dff(bits, bits, 2), "type": "$dff", "connections": {
               "CLK": [2], "D": bits, "Q": bits}}}, "netnames": nets(clk=[2], o=bits)}
    cells = {"u_hub": instance("hub", {"clk": [2]}, {"o": bits})}
    cells.update({f"u_{i}": instance("leaf", {"clk": [2], "i": [b]}, {})
                  for i, b in enumerate(bits)})
    return {"modules": {"star": {"attributes": {"top": "1"}, "ports": {"clk": port("input", [2])},
                                 "cells": cells, "netnames": nets(clk=[2], o=bits)},
                        "hub": hub, "leaf": leaf}}


def write(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


# --- a run --------------------------------------------------------------------------------

_LINE = "---------------------------------------------------------------------------------------------"
CHECKS = f"""\
===========================================================================
report_checks -path_delay max (Setup)
============================================================================
======================= nom_ss_100C_1v60 Corner ===================================

Startpoint: _10_ (rising edge-triggered flip-flop clocked by clk)
Endpoint: _11_ (rising edge-triggered flip-flop clocked by clk)
Path Group: clk
Path Type: max

Fanout         Cap        Slew       Delay        Time   Description
{_LINE}
                                  0.000000    0.000000   clock clk (rise edge)
                                  0.000000    0.000000   clock source latency
     1    0.010000    0.100000    0.100000    0.100000 ^ clk (in)
                                                         clk (net)
                      0.100000    0.000000    0.100000 ^ _10_/CLK (sky130_fd_sc_hd__dfrtp_1)
     2    0.010000    0.100000    0.400000    0.500000 ^ _10_/Q (sky130_fd_sc_hd__dfrtp_1)
                                                         mid[0] (net)
                      0.100000    0.050000    0.550000 ^ fanout7/A (sky130_fd_sc_hd__buf_2)
     1    0.010000    0.100000    0.200000    0.750000 ^ fanout7/X (sky130_fd_sc_hd__buf_2)
                                                         net7 (net)
                      0.100000    0.010000    0.760000 ^ _20_/A (sky130_fd_sc_hd__inv_2)
     1    0.010000    0.100000    0.540000    1.300000 v _20_/Y (sky130_fd_sc_hd__inv_2)
                                                         _02_ (net)
                      0.100000    0.000000    1.300000 v _11_/D (sky130_fd_sc_hd__dfrtp_1)
                                              1.300000   data arrival time

                                  1.000000    1.000000   clock clk (rise edge)
                                  0.000000    1.000000   clock source latency
     1    0.010000    0.100000    0.100000    1.100000 ^ clk (in)
                                                         clk (net)
                      0.100000    0.000000    1.100000 ^ _11_/CLK (sky130_fd_sc_hd__dfrtp_1)
                                 -0.250000    0.850000   clock uncertainty
                                  0.000000    0.850000   clock reconvergence pessimism
                                 -0.050000    0.800000   library setup time
                                              0.800000   data required time
{_LINE}
                                              0.800000   data required time
                                             -1.300000   data arrival time
{_LINE}
                                             -0.500000   slack (VIOLATED)
"""

_FF = "sky130_fd_sc_hd__dfrtp_1"
MAPPED = f"""\
module soc(clk, rst_n, din, dout);
  wire \\mid[0] ;
  {_FF} _10_ (.CLK(clk), .D(_01_), .RESET_B(rst_n), .Q(\\mid[0] ));
  sky130_fd_sc_hd__inv_2 _20_ (.A(\\mid[0] ), .Y(_02_));
  {_FF} _11_ (.CLK(clk), .D(_02_), .RESET_B(rst_n), .Q(\\dout[0] ));
endmodule
"""
PLACED = MAPPED.replace("_20_ (.A(\\mid[0] )", "_20_ (.A(net7)").replace(
    "endmodule", "  sky130_fd_sc_hd__buf_2 fanout7 (.A(\\mid[0] ), .X(net7));\nendmodule")
DEF = """\
UNITS DISTANCE MICRONS 1000 ;
DIEAREA ( 0 0 ) ( 100000 50000 ) ;
COMPONENTS 4 ;
    - _10_ sky130_fd_sc_hd__dfrtp_1 + PLACED ( 10000 10000 ) N ;
    - _11_ sky130_fd_sc_hd__dfrtp_1 + PLACED ( 90000 40000 ) FS ;
    - _20_ sky130_fd_sc_hd__inv_2 + PLACED ( 60000 30000 ) N ;
    - fanout7 sky130_fd_sc_hd__buf_2 + SOURCE TIMING + PLACED ( 30000 20000 ) N ;
END COMPONENTS
"""


def flattened() -> dict[str, Any]:
    """``SOC`` after ``flatten``: one module, and blocks only in names."""
    def hdl(owner: str, name: str, bits: list[Any]) -> dict[str, Any]:
        return {"hide_name": 0, "bits": bits, "attributes": {"hdlname": f"{owner} {name}"}}

    a, b = list(range(40, 48)), list(range(50, 58))
    return {"modules": {"soc": {
        "attributes": {"top": "1"},
        "ports": SOC["modules"]["soc"]["ports"],
        "cells": {
            "$flatten\\u_a.$not$1": invert(IN, a),
            "$flatten\\u_a.$procdff$2": dff(a, MID),
            "$flatten\\u_b.$not$1": invert(MID, b),
            "$flatten\\u_b.$procdff$2": dff(b, OUT),
        },
        "netnames": {**nets(clk=[2], rst_n=[3], din=IN, mid=MID, dout=OUT),
                     "u_a.q": hdl("u_a", "q", MID), "u_a.d": hdl("u_a", "d", IN),
                     "u_b.d": hdl("u_b", "d", MID), "u_b.q": hdl("u_b", "q", OUT)},
    }}}


def run(root: Path, checks: str = CHECKS) -> Path:
    """A finished run whose sources are not on this machine."""
    files = {
        "resolved.json": json.dumps({"DESIGN_NAME": "soc", "PDK": "sky130A",
                                     "CLOCK_PORT": "clk", "CLOCK_PERIOD": 1.0,
                                     "VERILOG_FILES": ["/elsewhere/src/soc.v"],
                                     "meta": {"version": 3}}),
        "flow.log": "",
        "01-yosys-jsonheader/soc.h.json": json.dumps(flattened()),
        "02-yosys-synthesis/soc.nl.v": MAPPED,
        "50-openroad-fillinsertion/soc.nl.v": PLACED,
        "50-openroad-fillinsertion/soc.def": DEF,
        "51-openroad-stapostpnr/nom_ss_100C_1v60/checks.rpt": checks,
    }
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        if "/" in rel:
            (root / rel.split("/")[0] / "state_out.json").write_text("{}")
    return root
