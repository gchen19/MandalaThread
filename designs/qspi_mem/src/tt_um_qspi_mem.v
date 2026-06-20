/*
 * tt_um_qspi_mem — SoC Arc S-1: external QSPI memory subsystem on a TT tile.
 *
 * A Wishbone-classic fabric ties together four memory-mapped slaves and a
 * core-stub host master:
 *
 *   Memory map (decoded on adr[25:24], 16 MiB windows):
 *     0x0000_0000  BOOT ROM    (on-chip, read-only)
 *     0x0100_0000  SCRATCH RF  (on-chip, read/write)
 *     0x0200_0000  QSPI FLASH  (external part, read-only, fast-read + dummy)
 *     0x0300_0000  QSPI PSRAM  (external part, read/write)
 *
 * No on-chip SRAM macro (D-014): code/RAM live off-chip on QSPI; boot ROM and
 * scratch are synthesized as logic. Single-/dual-lane QSPI (quad deferred).
 *
 * TT pin map:
 *   ui_in[7:0]   host command data byte (address/wdata bytes, see host_port).
 *                ui_in[1:0] doubles as the read-byte select after a read.
 *                ui_in[7:2]==6'b111111 is the STATUS escape (see uo_out).
 *   uo_out[7:0]  selected read-data byte; OR, when the STATUS escape is set on
 *                ui_in, uo_out = {7'b0, busy} so the host can poll completion.
 *   uio[0] sclk        (out)   QSPI clock, shared by both controllers
 *   uio[1] io0/mosi    (out*)  controller -> part   (*oe drops during read)
 *   uio[2] io1/miso    (in)    part -> controller
 *   uio[3] cs_flash_n  (out)   flash chip select, active low
 *   uio[4] cs_psram_n  (out)   psram chip select, active low
 *   uio[5] load        (in)    host: latch ui_in into next slot
 *   uio[6] go          (in)    host: launch transaction
 *   uio[7] we          (in)    host: 1=write 0=read (sampled at go)
 *
 * Only one controller drives the shared sclk/io0 lines at a time — whichever
 * has its chip-select asserted (both idle high otherwise).
 */
`default_nettype none

module tt_um_qspi_mem (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire rst = ~rst_n;

    // ---- host control inputs (synchronize the async-ish strobes) ----
    wire host_load = uio_in[5];
    wire host_go   = uio_in[6];
    wire host_we   = uio_in[7];

    // ---- Wishbone master <-> fabric ----
    wire [31:0] m_adr, m_dat_w, m_dat_r;
    wire [3:0]  m_sel;
    wire        m_we, m_stb, m_cyc, m_ack;
    wire        busy;
    wire [7:0]  host_dout;

    host_port u_host (
        .clk(clk), .rst(rst),
        .data_in(ui_in),
        .load(host_load), .go(host_go), .we(host_we),
        .rd_byte_sel(ui_in[1:0]),
        .dout(host_dout), .busy(busy),
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel),
        .m_we(m_we), .m_stb(m_stb), .m_cyc(m_cyc),
        .m_dat_r(m_dat_r), .m_ack(m_ack)
    );

    // ---- per-slave Wishbone wires ----
    wire [31:0] s0_adr,s0_dw,s0_dr, s1_adr,s1_dw,s1_dr, s2_adr,s2_dw,s2_dr, s3_adr,s3_dw,s3_dr;
    wire [3:0]  s0_sel,s1_sel,s2_sel,s3_sel;
    wire        s0_we,s0_stb,s0_cyc,s0_ack, s1_we,s1_stb,s1_cyc,s1_ack;
    wire        s2_we,s2_stb,s2_cyc,s2_ack, s3_we,s3_stb,s3_cyc,s3_ack;

    wb_fabric u_fab (
        .clk(clk), .rst(rst),
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack),
        .s0_adr(s0_adr),.s0_dat_w(s0_dw),.s0_sel(s0_sel),.s0_we(s0_we),.s0_stb(s0_stb),.s0_cyc(s0_cyc),.s0_dat_r(s0_dr),.s0_ack(s0_ack),
        .s1_adr(s1_adr),.s1_dat_w(s1_dw),.s1_sel(s1_sel),.s1_we(s1_we),.s1_stb(s1_stb),.s1_cyc(s1_cyc),.s1_dat_r(s1_dr),.s1_ack(s1_ack),
        .s2_adr(s2_adr),.s2_dat_w(s2_dw),.s2_sel(s2_sel),.s2_we(s2_we),.s2_stb(s2_stb),.s2_cyc(s2_cyc),.s2_dat_r(s2_dr),.s2_ack(s2_ack),
        .s3_adr(s3_adr),.s3_dat_w(s3_dw),.s3_sel(s3_sel),.s3_we(s3_we),.s3_stb(s3_stb),.s3_cyc(s3_cyc),.s3_dat_r(s3_dr),.s3_ack(s3_ack)
    );

    // ---- slave 0: boot ROM ----
    boot_rom u_rom (
        .clk(clk), .rst(rst),
        .wb_adr(s0_adr), .wb_dat_w(s0_dw), .wb_sel(s0_sel), .wb_we(s0_we),
        .wb_stb(s0_stb), .wb_cyc(s0_cyc), .wb_dat_r(s0_dr), .wb_ack(s0_ack)
    );

    // ---- slave 1: scratch register file ----
    scratch_rf u_rf (
        .clk(clk), .rst(rst),
        .wb_adr(s1_adr), .wb_dat_w(s1_dw), .wb_sel(s1_sel), .wb_we(s1_we),
        .wb_stb(s1_stb), .wb_cyc(s1_cyc), .wb_dat_r(s1_dr), .wb_ack(s1_ack)
    );

    // ---- shared QSPI bus: sclk + io0(mosi) + io1(miso) + two chip selects ----
    wire f_sclk, f_cs_n, f_mosi, f_mosi_oe;
    wire p_sclk, p_cs_n, p_mosi, p_mosi_oe;
    wire io1_in = uio_in[2];

    // ---- slave 2: QSPI flash controller (read-only, fast-read + dummy) ----
    qspi_flash_ctrl u_flash (
        .clk(clk), .rst(rst),
        .wb_adr(s2_adr), .wb_dat_w(s2_dw), .wb_sel(s2_sel), .wb_we(s2_we),
        .wb_stb(s2_stb), .wb_cyc(s2_cyc), .wb_dat_r(s2_dr), .wb_ack(s2_ack),
        .sclk(f_sclk), .cs_n(f_cs_n), .mosi(f_mosi), .mosi_oe(f_mosi_oe), .miso(io1_in)
    );

    // ---- slave 3: QSPI PSRAM controller (read/write) ----
    qspi_psram_ctrl u_psram (
        .clk(clk), .rst(rst),
        .wb_adr(s3_adr), .wb_dat_w(s3_dw), .wb_sel(s3_sel), .wb_we(s3_we),
        .wb_stb(s3_stb), .wb_cyc(s3_cyc), .wb_dat_r(s3_dr), .wb_ack(s3_ack),
        .sclk(p_sclk), .cs_n(p_cs_n), .mosi(p_mosi), .mosi_oe(p_mosi_oe), .miso(io1_in)
    );

    // Only one controller is ever active at a time (its CS asserted). Share the
    // sclk/mosi lines: drive from whichever controller currently owns the bus
    // (CS low). When idle both CS are high and the lines park.
    wire flash_active = ~f_cs_n;
    wire psram_active = ~p_cs_n;

    wire sclk    = flash_active ? f_sclk    : (psram_active ? p_sclk    : 1'b0);
    wire mosi    = flash_active ? f_mosi    : (psram_active ? p_mosi    : 1'b0);
    wire mosi_oe = flash_active ? f_mosi_oe : (psram_active ? p_mosi_oe : 1'b0);

    // ---- uio assembly ----
    // [0]=sclk [1]=io0/mosi [2]=io1/miso(in) [3]=cs_flash [4]=cs_psram
    // [5]=load(in) [6]=go(in) [7]=we(in)
    assign uio_out = {3'b000,          // [7:5] host control inputs -> drive 0
                      p_cs_n,          // [4]   cs_psram (idle high)
                      f_cs_n,          // [3]   cs_flash (idle high)
                      1'b0,            // [2]   io1/miso is an input
                      mosi,            // [1]   io0/mosi
                      sclk};           // [0]   sclk

    // uio_oe: 1=drive. sclk/io0/cs_flash/cs_psram are outputs; io1 + host
    // controls are inputs. io0 is released (input) during a read turnaround.
    assign uio_oe = {3'b000,           // [7:5] host controls = inputs
                     1'b1,             // [4] cs_psram out
                     1'b1,             // [3] cs_flash out
                     1'b0,             // [2] io1/miso in
                     mosi_oe,          // [1] io0 out except during read
                     1'b1};            // [0] sclk out

    // ---- uo_out: read-data byte; surface busy on a status-select escape ----
    wire status_sel = (ui_in[7:2] == 6'h3F);   // ui_in[7:2]=111111 -> status
    assign uo_out = status_sel ? {7'b0, busy} : host_dout;

    wire _unused = &{ena, uio_in[4:3], uio_in[1:0], 1'b0};

endmodule

`default_nettype wire
