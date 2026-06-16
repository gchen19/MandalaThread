/*
 * tt_um_pdm_cic — a PDM (pulse-density-modulation) microphone front-end on the
 * Tiny Tapeout tile. Work order docs/work/06-pdm-cic.md. 1x1 tile.
 *
 * Generates the PDM clock by counter division of the 50 MHz system clock (an
 * output waveform plus a one-cycle sample enable — no second clock tree),
 * samples the 1-bit PDM data stream on the pdm_clk rising edge, and runs it
 * through a CIC decimation filter (the reusable cic_decimator submodule, also
 * consumed by order 07) to produce a multi-bit PCM sample.
 *
 *   R=32, N=2, M=1  => ACC_W = 1 + ceil(2*log2(32)) = 11 bits, DC gain = 1024.
 *
 *   ui_in[0]   : byte_sel (0 = low 8 bits of last PCM sample, 1 = high bits)
 *   uio_in[1]  : pdm_data (1-bit stream, sampled on pdm_clk rising edge)
 *   uio_out[0] : pdm_clk  (generated clock, output waveform)
 *   uo_out[7:0]: pcm_byte (low or high byte of the last decimated sample)
 */
`default_nettype none

module tt_um_pdm_cic (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam integer R = 32, N = 2, M = 1;
    localparam integer PDM_DIV = 4;                 // clk cycles per pdm_clk period
    localparam integer PDM_HALF = PDM_DIV / 2;
    localparam integer ACC_W = 1 + $clog2((R*M) ** N);   // matches cic_decimator (=11)

    // ---- PDM clock generation (single clock domain, divided enable) ----
    reg [3:0] pcnt;
    reg       pdm_clk;
    wire pdm_half_tick = (pcnt == PDM_HALF[3:0] - 4'd1);
    wire pdm_sample_en = pdm_half_tick & ~pdm_clk;  // one-cycle enable at pdm_clk rising edge

    always @(posedge clk) begin
        if (!rst_n) begin pcnt <= 4'd0; pdm_clk <= 1'b0; end
        else if (pdm_half_tick) begin pcnt <= 4'd0; pdm_clk <= ~pdm_clk; end
        else pcnt <= pcnt + 4'd1;
    end

    // ---- 1-bit sampler ----
    reg pdm_bit;
    always @(posedge clk) begin
        if (!rst_n) pdm_bit <= 1'b0;
        else if (pdm_sample_en) pdm_bit <= uio_in[1];   // sample on pdm_clk rising edge
    end

    // ---- CIC decimator (reusable submodule) ----
    wire [ACC_W-1:0] cic_out;
    wire             cic_valid;
    cic_decimator #(.N(N), .R(R), .M(M), .IN_W(1)) u_cic (
        .clk(clk), .rst_n(rst_n),
        .in_valid(pdm_sample_en),
        .in_data(pdm_bit),
        .sample_out(cic_out),
        .sample_out_valid(cic_valid)
    );

    // ---- holding register + two-byte readback ----
    reg [ACC_W-1:0] pcm;
    always @(posedge clk) begin
        if (!rst_n) pcm <= {ACC_W{1'b0}};
        else if (cic_valid) pcm <= cic_out;
    end

    wire [7:0] pcm_lo = pcm[7:0];
    wire [7:0] pcm_hi = {{(16-ACC_W){1'b0}}, pcm[ACC_W-1:8]};   // zero-pad above true MSB

    assign uo_out  = ui_in[0] ? pcm_hi : pcm_lo;
    assign uio_out = {7'b0, pdm_clk};                // pdm_clk on uio[0]; others 0
    assign uio_oe  = 8'b1111_1101;                   // uio[1]=pdm_data input; rest outputs

    wire _unused = &{ena, ui_in[7:1], uio_in[0], uio_in[7:2], 1'b0};

endmodule

`default_nettype wire
