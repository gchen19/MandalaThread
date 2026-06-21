/*
 * dp_ram — on-chip word RAM holding the firmware image, Wishbone slave.
 *
 * No SRAM macro (D-014): a flop-based array, preloaded from a $readmemh hex file
 * (the firmware built by the riscv32 toolchain). This is the "RAM the core runs
 * from" in S-2 simulation and hardening; on the silicon path (S-3/S-5) code/RAM
 * move to external QSPI and this shrinks to a boot scratch.
 *
 * Word-addressed via adr[(AW+1):2]; byte-enables from wb_sel; single-cycle ack.
 * RAM_INIT (a hex path) is passed by the test/harden config; if empty the array
 * resets to 0.
 */
`default_nettype none

module dp_ram #(
    parameter integer WORDS   = 512,         // 2 KiB
    parameter integer AW      = 9,           // clog2(WORDS)
    parameter         RAM_INIT = ""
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
    reg [31:0] mem [0:WORDS-1];
    integer i;
    initial begin
        for (i = 0; i < WORDS; i = i + 1) mem[i] = 32'd0;
        if (RAM_INIT != "") $readmemh(RAM_INIT, mem);
    end

    wire [AW-1:0] idx = wb_adr[AW+1:2];
    wire access = wb_cyc & wb_stb & ~wb_ack;

    always @(posedge clk) begin
        if (rst) begin
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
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

    wire _unused = &{wb_adr[31:AW+2], 1'b0};

endmodule

`default_nettype wire
