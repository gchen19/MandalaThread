/*
 * scratch_rf — on-chip read/write scratch register file, Wishbone slave.
 *
 * A handful of 32-bit words of fast on-chip scratch (no SRAM macro — flop-based
 * register file, D-014). Word-addressed via adr[(RF_AW+1):2]. Byte-enables
 * applied from wb_sel. Single-cycle ack.
 */
`default_nettype none

module scratch_rf #(
    parameter integer RF_WORDS = 8,
    parameter integer RF_AW    = 3
) (
    input  wire        clk,
    input  wire        rst,
    input  wire [31:0] wb_adr,
    input  wire [31:0] wb_dat_w,
    input  wire [3:0]  wb_sel,
    input  wire        wb_we,
    input  wire        wb_stb,
    input  wire        wb_cyc,
    output reg  [31:0] wb_dat_r,
    output reg         wb_ack
);
    reg [31:0] mem [0:RF_WORDS-1];
    integer i;
    initial for (i = 0; i < RF_WORDS; i = i + 1) mem[i] = 32'd0;

    wire [RF_AW-1:0] idx = wb_adr[RF_AW+1:2];
    wire access = wb_cyc & wb_stb & ~wb_ack;

    always @(posedge clk) begin
        if (rst) begin
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
            for (i = 0; i < RF_WORDS; i = i + 1) mem[i] <= 32'd0;
        end else begin
            wb_ack <= access;
            if (access & wb_we) begin
                if (wb_sel[0]) mem[idx][7:0]   <= wb_dat_w[7:0];
                if (wb_sel[1]) mem[idx][15:8]  <= wb_dat_w[15:8];
                if (wb_sel[2]) mem[idx][23:16] <= wb_dat_w[23:16];
                if (wb_sel[3]) mem[idx][31:24] <= wb_dat_w[31:24];
            end
            wb_dat_r <= mem[idx];
        end
    end

    wire _unused = &{wb_adr[31:RF_AW+2], 1'b0};

endmodule

`default_nettype wire
