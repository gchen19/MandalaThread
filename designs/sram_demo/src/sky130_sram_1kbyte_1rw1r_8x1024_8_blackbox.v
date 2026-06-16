/*
 * Black-box stub for the sky130 SRAM macro (ports only, no body) — used for
 * SYNTHESIS / HARDENING. The macro's physical reality comes from its LEF
 * (abstract) + GDS (layout) + LIB (timing); LVS treats it as a black-box cell.
 * The behavioral model (sky130_sram_1kbyte_1rw1r_8x1024_8.v, from the PDK) is
 * used only for SIMULATION. The two are never compiled together.
 *
 * Port map mirrors the OpenRAM model bit-for-bit (1024 words x 8 bits, 1rw1r):
 *   Port 0 (RW): clk0, csb0 (active-low CS), web0 (active-low write), wmask0,
 *                addr0[9:0], din0[7:0], dout0[7:0]
 *   Port 1 (R) : clk1, csb1 (active-low CS), addr1[9:0], dout1[7:0]
 */
`default_nettype none

(* blackbox *)
module sky130_sram_1kbyte_1rw1r_8x1024_8 (
`ifdef USE_POWER_PINS
    inout  wire        vccd1,
    inout  wire        vssd1,
`endif
    input  wire        clk0,
    input  wire        csb0,
    input  wire        web0,
    input  wire [0:0]  wmask0,
    input  wire [9:0]  addr0,
    input  wire [7:0]  din0,
    output wire [7:0]  dout0,
    input  wire        clk1,
    input  wire        csb1,
    input  wire [9:0]  addr1,
    output wire [7:0]  dout1
);
endmodule

`default_nettype wire
