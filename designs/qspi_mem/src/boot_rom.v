/*
 * boot_rom — on-chip read-only boot ROM, Wishbone slave (single-cycle ack).
 *
 * Holds a tiny boot stub image (placeholder words until S-3 supplies a real
 * flash->PSRAM copy loop). No SRAM macro — synthesized as logic/ROM (D-014).
 * Word-addressed via adr[ (ROM_AW+1) : 2 ]. Writes are ignored (ACKed).
 */
`default_nettype none

module boot_rom #(
    parameter integer ROM_WORDS = 16,
    parameter integer ROM_AW    = 4        // clog2(ROM_WORDS)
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
    reg [31:0] rom [0:ROM_WORDS-1];
    integer i;
    initial begin
        // Placeholder boot stub: a recognizable signature + NOPs. The real
        // flash->PSRAM copy loop arrives with Arc S-3.
        rom[0]  = 32'hB007_C0DE;   // signature
        rom[1]  = 32'h0000_0000;
        rom[2]  = 32'hDEAD_BEEF;
        rom[3]  = 32'h1234_5678;
        for (i = 4; i < ROM_WORDS; i = i + 1) rom[i] = 32'h0000_0013; // RV32 NOP
    end

    wire [ROM_AW-1:0] idx = wb_adr[ROM_AW+1:2];

    always @(posedge clk) begin
        if (rst) begin
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
        end else begin
            wb_ack   <= wb_cyc & wb_stb & ~wb_ack;
            wb_dat_r <= rom[idx];
        end
    end

    wire _unused = &{wb_dat_w, wb_sel, wb_we, wb_adr[31:ROM_AW+2], 1'b0};

endmodule

`default_nettype wire
