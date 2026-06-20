/*
 * wb_fabric — a minimal single-master Wishbone B4 (classic) interconnect with a
 * documented memory map for the QSPI memory subsystem (SoC Arc S-1).
 *
 * One master (the host/core-stub) talks to four slaves selected by the top
 * address bits. The decode is purely combinational; exactly one slave's STB is
 * asserted per cycle. ACK/DAT are muxed back from the selected slave.
 *
 * Memory map (32-bit byte addresses; windows are 16 MiB each, decoded on adr[25:24]):
 *   0x0000_0000 .. 0x00FF_FFFF   BOOT ROM      (read-only, on-chip)
 *   0x0100_0000 .. 0x01FF_FFFF   SCRATCH RF    (read/write, on-chip register file)
 *   0x0200_0000 .. 0x02FF_FFFF   QSPI FLASH    (read-only, external part via flash ctrl)
 *   0x0300_0000 .. 0x03FF_FFFF   QSPI PSRAM    (read/write, external part via psram ctrl)
 *
 * MUTANT_ADDR_DECODE (compile-time `define): collapses the PSRAM select onto the
 * FLASH window so the two windows ALIAS — the (clean,mutant) address-decode bug.
 */
`default_nettype none

module wb_fabric (
    input  wire        clk,
    input  wire        rst,

    // ---- master side ----
    input  wire [31:0] m_adr,
    input  wire [31:0] m_dat_w,
    input  wire [3:0]  m_sel,
    input  wire        m_we,
    input  wire        m_stb,
    input  wire        m_cyc,
    output wire [31:0] m_dat_r,
    output wire        m_ack,

    // ---- slave 0: boot ROM ----
    output wire [31:0] s0_adr,
    output wire [31:0] s0_dat_w,
    output wire [3:0]  s0_sel,
    output wire        s0_we,
    output wire        s0_stb,
    output wire        s0_cyc,
    input  wire [31:0] s0_dat_r,
    input  wire        s0_ack,

    // ---- slave 1: scratch RF ----
    output wire [31:0] s1_adr,
    output wire [31:0] s1_dat_w,
    output wire [3:0]  s1_sel,
    output wire        s1_we,
    output wire        s1_stb,
    output wire        s1_cyc,
    input  wire [31:0] s1_dat_r,
    input  wire        s1_ack,

    // ---- slave 2: QSPI flash ctrl ----
    output wire [31:0] s2_adr,
    output wire [31:0] s2_dat_w,
    output wire [3:0]  s2_sel,
    output wire        s2_we,
    output wire        s2_stb,
    output wire        s2_cyc,
    input  wire [31:0] s2_dat_r,
    input  wire        s2_ack,

    // ---- slave 3: QSPI PSRAM ctrl ----
    output wire [31:0] s3_adr,
    output wire [31:0] s3_dat_w,
    output wire [3:0]  s3_sel,
    output wire        s3_we,
    output wire        s3_stb,
    output wire        s3_cyc,
    input  wire [31:0] s3_dat_r,
    input  wire        s3_ack
);

    // Decode on adr[25:24]: 00=ROM 01=SCRATCH 10=FLASH 11=PSRAM.
    wire [1:0] win = m_adr[25:24];

    wire sel0 = (win == 2'b00);
    wire sel1 = (win == 2'b01);
`ifdef MUTANT_ADDR_DECODE
    // BUG: PSRAM window aliases onto the FLASH window. A write to PSRAM never
    // reaches the PSRAM slave (sel3 is dead); a read of "PSRAM" hits FLASH.
    wire sel2 = (win == 2'b10) || (win == 2'b11);
    wire sel3 = 1'b0;
`else
    wire sel2 = (win == 2'b10);
    wire sel3 = (win == 2'b11);
`endif

    // Broadcast the master bus to every slave; gate STB/CYC by the select.
    assign s0_adr = m_adr; assign s0_dat_w = m_dat_w; assign s0_sel = m_sel; assign s0_we = m_we;
    assign s1_adr = m_adr; assign s1_dat_w = m_dat_w; assign s1_sel = m_sel; assign s1_we = m_we;
    assign s2_adr = m_adr; assign s2_dat_w = m_dat_w; assign s2_sel = m_sel; assign s2_we = m_we;
    assign s3_adr = m_adr; assign s3_dat_w = m_dat_w; assign s3_sel = m_sel; assign s3_we = m_we;

    assign s0_stb = m_stb & sel0; assign s0_cyc = m_cyc & sel0;
    assign s1_stb = m_stb & sel1; assign s1_cyc = m_cyc & sel1;
    assign s2_stb = m_stb & sel2; assign s2_cyc = m_cyc & sel2;
    assign s3_stb = m_stb & sel3; assign s3_cyc = m_cyc & sel3;

    // Mux ack/read-data back to the master.
    assign m_ack = (sel0 & s0_ack) | (sel1 & s1_ack) | (sel2 & s2_ack) | (sel3 & s3_ack);
    assign m_dat_r = sel0 ? s0_dat_r :
                     sel1 ? s1_dat_r :
                     sel2 ? s2_dat_r :
                            s3_dat_r;

    wire _unused = &{clk, rst, 1'b0};

endmodule

`default_nettype wire
