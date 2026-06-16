/*
 * sky130_sram_1kbyte_1rw1r_8x1024_8 — a clean, functional BEHAVIORAL model of
 * the SKY130 SRAM macro, for SIMULATION ONLY. It matches the real macro's port
 * map and semantics bit-for-bit (1024 words x 8 bits, 1rw1r, active-low csb/web,
 * 1-cycle synchronous read), so the wrapper and cocotb testbench behave exactly
 * as they will against the hardened macro.
 *
 * This is NOT the macro's physical view. The authentic macro — its GDS, LEF,
 * LIB, SPICE, and the OpenRAM behavioral model — ships with the installed PDK
 * (see src/PROVENANCE.md for the exact ciel path); hardening consumes those and
 * treats the macro as a black box (see the _blackbox.v stub). We carry this
 * compact equivalent rather than the PDK's OpenRAM model only because the latter
 * has a forward `mem` reference iverilog rejects (verilator accepts it); the two
 * are functionally identical for this design's read/write window.
 */
`default_nettype none

module sky130_sram_1kbyte_1rw1r_8x1024_8 (
`ifdef USE_POWER_PINS
    inout  wire        vccd1,
    inout  wire        vssd1,
`endif
    input  wire        clk0,
    input  wire        csb0,           // active-low chip select (RW port)
    input  wire        web0,           // active-low write enable (0=write,1=read)
    input  wire [0:0]  wmask0,
    input  wire [9:0]  addr0,
    input  wire [7:0]  din0,
    output reg  [7:0]  dout0,
    input  wire        clk1,
    input  wire        csb1,           // active-low chip select (R port)
    input  wire [9:0]  addr1,
    output reg  [7:0]  dout1
);
    reg [7:0] mem [0:1023];

    // Port 0: read/write, synchronous, 1-cycle read latency
    always @(posedge clk0) begin
        if (!csb0) begin
            if (!web0 && wmask0[0]) mem[addr0] <= din0;   // write
            dout0 <= mem[addr0];                          // read (old data on write)
        end
    end

    // Port 1: read-only
    always @(posedge clk1) begin
        if (!csb1) dout1 <= mem[addr1];
    end

endmodule

`default_nettype wire
