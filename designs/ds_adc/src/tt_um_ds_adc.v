/*
 * tt_um_ds_adc — a first-order delta-sigma ADC whose entire on-chip portion is
 * 100% standard-cell DIGITAL. Work order docs/work/07-delta-sigma-adc.md. 1x1 tile.
 *
 * The analog loop filter is OFF-CHIP (an external RC integrator + two summing
 * resistors on the test board). The comparator and DAC are PINS, not circuits:
 *   COMPARATOR_IN (uio_in[0])  : 1-bit slicer input  <- external RC output (threshold ~VDD/2)
 *   FEEDBACK_OUT  (uio_out[1]) : 1-bit DAC / feedback -> external summing resistor
 * These two are the ONLY analog-facing nets in the design.
 *
 * On-chip = (a) a 1-bit feedback register that samples COMPARATOR_IN and re-drives
 * FEEDBACK_OUT (this single flop closes the first-order delta-sigma loop through
 * the external RC), and (b) the cic_decimator REUSED VERBATIM from order 06
 * (designs/pdm_cic) which integrates the 1-bit modulator stream over OSR cycles
 * into a multi-bit code tracking the DC input.
 *
 * osr_sel[1:0] (ui_in[1:0]) picks among compile-time OSR presets — implemented as
 * a mux over independent cic_decimator instances (no register bus on this tile).
 *
 *   ui_in[1:0]=osr_sel  ui_in[2]=byte_sel  uo_out[7:0]=code byte
 *   uio_out[2]=code_valid (1-cycle pulse per OSR window)
 */
`default_nettype none

module tt_um_ds_adc (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam integer N = 2, M = 1;
    // OSR presets selected by osr_sel: 00=16, 01=32, 10=64, 11=128.
    localparam integer R0 = 16, R1 = 32, R2 = 64, R3 = 128;

    wire [1:0] osr_sel  = ui_in[1:0];
    wire       byte_sel = ui_in[2];

    // ---- 1-bit feedback register: closes the first-order delta-sigma loop ----
    // Comparator and DAC are pins; this flop samples the slicer and re-drives the
    // feedback bit through the external RC.
    reg fb;
    always @(posedge clk) begin
        if (!rst_n) fb <= 1'b0;
        else        fb <= uio_in[0];      // sample COMPARATOR_IN
    end
    wire mod_bit = fb;                     // the 1-bit modulator (quantizer) output

    // ---- decimators: one cic_decimator per OSR preset, reused from order 06 ----
    wire [ 8:0] o0;  wire v0;              // ACC_W = 1 + 2*log2(16)  = 9
    wire [10:0] o1;  wire v1;              // ACC_W = 1 + 2*log2(32)  = 11
    wire [12:0] o2;  wire v2;              // ACC_W = 1 + 2*log2(64)  = 13
    wire [14:0] o3;  wire v3;              // ACC_W = 1 + 2*log2(128) = 15

    cic_decimator #(.N(N), .R(R0), .M(M), .IN_W(1)) u_cic0 (
        .clk(clk), .rst_n(rst_n), .in_valid(1'b1), .in_data(mod_bit),
        .sample_out(o0), .sample_out_valid(v0));
    cic_decimator #(.N(N), .R(R1), .M(M), .IN_W(1)) u_cic1 (
        .clk(clk), .rst_n(rst_n), .in_valid(1'b1), .in_data(mod_bit),
        .sample_out(o1), .sample_out_valid(v1));
    cic_decimator #(.N(N), .R(R2), .M(M), .IN_W(1)) u_cic2 (
        .clk(clk), .rst_n(rst_n), .in_valid(1'b1), .in_data(mod_bit),
        .sample_out(o2), .sample_out_valid(v2));
    cic_decimator #(.N(N), .R(R3), .M(M), .IN_W(1)) u_cic3 (
        .clk(clk), .rst_n(rst_n), .in_valid(1'b1), .in_data(mod_bit),
        .sample_out(o3), .sample_out_valid(v3));

    // ---- select preset; zero-extend the selected code to 16 bits ----
    reg  [15:0] code;
    reg         code_valid;
    always @(*) begin
        case (osr_sel)
            2'b00: begin code = {7'b0, o0}; code_valid = v0; end
            2'b01: begin code = {5'b0, o1}; code_valid = v1; end
            2'b10: begin code = {3'b0, o2}; code_valid = v2; end
            default: begin code = {1'b0, o3}; code_valid = v3; end
        endcase
    end

    // ---- two-byte readout ----
    assign uo_out  = byte_sel ? code[15:8] : code[7:0];
    assign uio_out = {5'b0, code_valid, fb, 1'b0};   // [2]=code_valid, [1]=FEEDBACK_OUT
    assign uio_oe  = 8'b0000_0110;                   // uio[1],uio[2] outputs; uio[0] input

    wire _unused = &{ena, ui_in[7:3], uio_in[7:1], 1'b0};

endmodule

`default_nettype wire
