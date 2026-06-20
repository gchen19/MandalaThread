/*
 * tt_um_sram_demo — minimal wrapper instantiating ONE SKY130 SRAM macro
 * (sky130_sram_1kbyte_1rw1r_8x1024_8, 1024 words x 8 bits) to exercise the
 * macro-hardening flow. Work order docs/work/09-sram-macro.md (capability arc).
 *
 * The RTL is intentionally trivial — the point is the MACRO FLOW (place the hard
 * macro, draw PDN over it, route, LVS it as a black box), not the logic. This is
 * a byte-wide memory window: write a byte to an address, read it back, over the
 * fixed Tiny Tapeout pins (the macro's 10-bit address is windowed to the low 4
 * bits here; widen as needed).
 *
 *   ui_in [7:0] : din   (byte to write)
 *   uio_in[3:0] : addr  (low 4 bits of the 10-bit macro address; rest zero)
 *   uio_in[4]   : we    (1 = write, 0 = read)
 *   uio_in[5]   : en    (1 = perform an access this cycle)
 *   uo_out[7:0] : dout  (registered read data from the macro)
 *
 * In simulation the macro is the PDK behavioral model; in hardening it is the
 * black-box stub (ports-only) + LEF/GDS/LIB. See the _blackbox.v stub in src/.
 */
`default_nettype none

module tt_um_sram_demo (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire [3:0] addr_win = uio_in[3:0];
    wire       we       = uio_in[4];
    wire       en       = uio_in[5];

    // Macro RW-port (port 0) control — active-low CS/WE per the OpenRAM model.
    wire        csb0   = ~en;          // 0 = selected
    wire        web0   = ~we;          // 0 = write, 1 = read
    wire [0:0]  wmask0 = 1'b1;
    wire [9:0]  addr0  = {6'b0, addr_win};
    wire [7:0]  din0   = ui_in;
    wire [7:0]  dout0;

`ifdef USE_POWER_PINS
    // The macro's vccd1/vssd1 are `inout` supply ports. Connect them to the
    // top-level PDN nets by *name* (VPWR/VGND — the sky130 std-cell power nets,
    // resolved config VDD_PIN/GND_PIN). LibreLane's set-power-connections step
    // (16-odb-setpowerconnections) reads these net names from the post-synth
    // netlist and PDN generation then wires the macro pins straight onto the
    // grid. A 1'b1/1'b0 literal instead would short the tristate port (verilator
    // PORTSHORT) and leave the netlist tied to a constant bit (KeyError on '1').
    wire VPWR;
    wire VGND;
`endif

    sky130_sram_1kbyte_1rw1r_8x1024_8 sram (
`ifdef USE_POWER_PINS
        .vccd1 (VPWR),
        .vssd1 (VGND),
`endif
        .clk0   (clk),
        .csb0   (csb0),
        .web0   (web0),
        .wmask0 (wmask0),
        .addr0  (addr0),
        .din0   (din0),
        .dout0  (dout0),
        // Port 1 (R) unused — disabled
        .clk1   (clk),
        .csb1   (1'b1),
        .addr1  (10'b0),
        .dout1  ()
    );

    // Register the macro read data onto the observable output.
    reg [7:0] dout_q;
    always @(posedge clk) begin
        if (!rst_n) dout_q <= 8'd0;
        else        dout_q <= dout0;
    end

    assign uo_out  = dout_q;
    assign uio_out = 8'b0;
    assign uio_oe  = 8'b0;          // uio all inputs (control window)

    wire _unused = &{ena, uio_in[7:6], 1'b0};

endmodule

`default_nettype wire
