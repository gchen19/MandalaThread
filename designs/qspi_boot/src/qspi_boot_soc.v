/*
 * qspi_boot_soc — SoC Arc S-3 integration: a PicoRV32 RV32IM core that boots from
 * external QSPI flash into external QSPI PSRAM via an on-chip boot ROM.
 *
 *   reset -> PROGADDR_RESET = 0x0000_0000 (boot ROM, on-chip bootloader)
 *   bootloader reads the flash header @ 0x0200_0000, copies the application's
 *   .text/.data from the QSPI FLASH window into the QSPI PSRAM window via the S-1
 *   memory-mapped controllers, then jumps to the entry in PSRAM (0x0300_0000).
 *   The application prints a UART banner (the S-3 clean oracle).
 *
 *   PicoRV32 --native--> pico_wb_bridge --WB master--> qspi_boot_bus
 *      |                                                    |
 *      |                                                    +-- boot_rom  (bootloader, RO)
 *      |                                                    +-- qspi_flash_ctrl --+
 *      |                                                    +-- qspi_psram_ctrl --+-- shared QSPI bus
 *      |                                                    +-- gpio  (done flag)
 *      |                                                    +-- uart_tx (banner)
 *
 * No on-chip SRAM macro (D-014): the app's RAM is the external QSPI PSRAM; the
 * boot ROM is synthesized as logic. This is the silicon-path boot flow (S-5).
 *
 * Mutants (compile-time `define): MUTANT_BOOT_COPY lives in the bootloader hex
 * (a wrong copy length built into boot_copybug.hex); MUTANT_QSPI_TIMING lives in
 * the QSPI controllers (flash drops its dummy cycles -> flash returns nothing ->
 * the testbench's bounded budget catches a timeout, not a hang).
 */
`default_nettype none

module qspi_boot_soc #(
    parameter         ROM_INIT  = "",
    parameter integer ROM_WORDS = 256,
    parameter integer ROM_AW    = 8,
    parameter integer UART_BAUD_DIV = 16,
    parameter [31:0]  PROGADDR_RESET = 32'h0000_0000,
    parameter [31:0]  PROGADDR_IRQ   = 32'h0000_0010
) (
    input  wire        clk,
    input  wire        rst,

    // shared QSPI bus to the external part models
    output wire        qspi_sclk,
    output wire        qspi_mosi,
    output wire        qspi_mosi_oe,
    input  wire        qspi_miso,
    output wire        cs_flash_n,
    output wire        cs_psram_n,

    // GPIO (done flag / heartbeat) + UART banner
    output wire [7:0]  gpio_out,
    output wire [7:0]  gpio_oe,
    output wire        uart_tx,

    // observability
    output wire        trap
);
    // ---- core <-> bridge native bus ----
    wire        mem_valid, mem_instr, mem_ready;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0]  mem_wstrb;

    picorv32 #(
        .ENABLE_COUNTERS(1),
        .ENABLE_COUNTERS64(0),
        .ENABLE_REGS_16_31(1),
        .ENABLE_REGS_DUALPORT(1),
        .TWO_STAGE_SHIFT(1),
        .BARREL_SHIFTER(0),
        .COMPRESSED_ISA(0),
        .CATCH_MISALIGN(1),
        .CATCH_ILLINSN(1),
        .ENABLE_MUL(1),
        .ENABLE_DIV(1),
        .ENABLE_IRQ(1),
        .ENABLE_IRQ_QREGS(1),
        .ENABLE_IRQ_TIMER(0),
        .PROGADDR_RESET(PROGADDR_RESET),
        .PROGADDR_IRQ(PROGADDR_IRQ),
        // stack lives at the top of PSRAM (the app runs from PSRAM after boot)
        .STACKADDR(32'h0300_4000)
    ) u_cpu (
        .clk(clk),
        .resetn(~rst),
        .trap(trap),
        .mem_valid(mem_valid),
        .mem_instr(mem_instr),
        .mem_ready(mem_ready),
        .mem_addr(mem_addr),
        .mem_wdata(mem_wdata),
        .mem_wstrb(mem_wstrb),
        .mem_rdata(mem_rdata),
        .mem_la_read(), .mem_la_write(), .mem_la_addr(),
        .mem_la_wdata(), .mem_la_wstrb(),
        .pcpi_valid(), .pcpi_insn(), .pcpi_rs1(), .pcpi_rs2(),
        .pcpi_wr(1'b0), .pcpi_rd(32'd0), .pcpi_wait(1'b0), .pcpi_ready(1'b0),
        .irq(32'd0),
        .eoi(),
        .trace_valid(), .trace_data()
    );

    // ---- bridge: native mem -> Wishbone master ----
    wire [31:0] m_adr, m_dat_w, m_dat_r;
    wire [3:0]  m_sel;
    wire        m_we, m_stb, m_cyc, m_ack;

    pico_wb_bridge u_bridge (
        .clk(clk), .rst(rst),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb),
        .mem_rdata(mem_rdata),
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack)
    );

    // ---- per-slave Wishbone wires ----
    wire [31:0] rom_adr,rom_dw,rom_dr; wire [3:0] rom_sel; wire rom_we,rom_stb,rom_cyc,rom_ack;
    wire [31:0] fl_adr,fl_dw,fl_dr;    wire [3:0] fl_sel;  wire fl_we,fl_stb,fl_cyc,fl_ack;
    wire [31:0] ps_adr,ps_dw,ps_dr;    wire [3:0] ps_sel;  wire ps_we,ps_stb,ps_cyc,ps_ack;
    wire [31:0] gp_adr,gp_dw,gp_dr;    wire [3:0] gp_sel;  wire gp_we,gp_stb,gp_cyc,gp_ack;
    wire [31:0] ua_adr,ua_dw,ua_dr;    wire [3:0] ua_sel;  wire ua_we,ua_stb,ua_cyc,ua_ack;

    qspi_boot_bus u_bus (
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack),
        .s_rom_adr(rom_adr),.s_rom_dw(rom_dw),.s_rom_sel(rom_sel),.s_rom_we(rom_we),.s_rom_stb(rom_stb),.s_rom_cyc(rom_cyc),.s_rom_dr(rom_dr),.s_rom_ack(rom_ack),
        .s_fl_adr(fl_adr),.s_fl_dw(fl_dw),.s_fl_sel(fl_sel),.s_fl_we(fl_we),.s_fl_stb(fl_stb),.s_fl_cyc(fl_cyc),.s_fl_dr(fl_dr),.s_fl_ack(fl_ack),
        .s_ps_adr(ps_adr),.s_ps_dw(ps_dw),.s_ps_sel(ps_sel),.s_ps_we(ps_we),.s_ps_stb(ps_stb),.s_ps_cyc(ps_cyc),.s_ps_dr(ps_dr),.s_ps_ack(ps_ack),
        .s_gp_adr(gp_adr),.s_gp_dw(gp_dw),.s_gp_sel(gp_sel),.s_gp_we(gp_we),.s_gp_stb(gp_stb),.s_gp_cyc(gp_cyc),.s_gp_dr(gp_dr),.s_gp_ack(gp_ack),
        .s_ua_adr(ua_adr),.s_ua_dw(ua_dw),.s_ua_sel(ua_sel),.s_ua_we(ua_we),.s_ua_stb(ua_stb),.s_ua_cyc(ua_cyc),.s_ua_dr(ua_dr),.s_ua_ack(ua_ack)
    );

    // ---- slave 0: boot ROM (on-chip bootloader, read-only) ----
    boot_rom #(.WORDS(ROM_WORDS), .AW(ROM_AW), .ROM_INIT(ROM_INIT)) u_rom (
        .clk(clk), .rst(rst),
        .wb_adr(rom_adr), .wb_dat_w(rom_dw), .wb_sel(rom_sel), .wb_we(rom_we),
        .wb_stb(rom_stb), .wb_cyc(rom_cyc), .wb_dat_r(rom_dr), .wb_ack(rom_ack)
    );

    // ---- shared QSPI bus: flash + psram controllers, muxed by chip-select ----
    wire f_sclk, f_cs_n, f_mosi, f_mosi_oe;
    wire p_sclk, p_cs_n, p_mosi, p_mosi_oe;

    qspi_flash_ctrl u_flash (
        .clk(clk), .rst(rst),
        .wb_adr(fl_adr), .wb_dat_w(fl_dw), .wb_sel(fl_sel), .wb_we(fl_we),
        .wb_stb(fl_stb), .wb_cyc(fl_cyc), .wb_dat_r(fl_dr), .wb_ack(fl_ack),
        .sclk(f_sclk), .cs_n(f_cs_n), .mosi(f_mosi), .mosi_oe(f_mosi_oe), .miso(qspi_miso)
    );

    qspi_psram_ctrl u_psram (
        .clk(clk), .rst(rst),
        .wb_adr(ps_adr), .wb_dat_w(ps_dw), .wb_sel(ps_sel), .wb_we(ps_we),
        .wb_stb(ps_stb), .wb_cyc(ps_cyc), .wb_dat_r(ps_dr), .wb_ack(ps_ack),
        .sclk(p_sclk), .cs_n(p_cs_n), .mosi(p_mosi), .mosi_oe(p_mosi_oe), .miso(qspi_miso)
    );

    // only one controller owns the bus at a time (its CS asserted); share lines.
    wire flash_active = ~f_cs_n;
    wire psram_active = ~p_cs_n;
    assign qspi_sclk    = flash_active ? f_sclk    : (psram_active ? p_sclk    : 1'b0);
    assign qspi_mosi    = flash_active ? f_mosi    : (psram_active ? p_mosi    : 1'b0);
    assign qspi_mosi_oe = flash_active ? f_mosi_oe : (psram_active ? p_mosi_oe : 1'b0);
    assign cs_flash_n   = f_cs_n;
    assign cs_psram_n   = p_cs_n;

    // ---- slave 3: GPIO (done flag / heartbeat) ----
    wire gpio_irq_unused;
    gpio u_gpio (
        .clk(clk), .rst(rst),
        .wb_adr(gp_adr), .wb_dat_w(gp_dw), .wb_sel(gp_sel), .wb_we(gp_we),
        .wb_stb(gp_stb), .wb_cyc(gp_cyc), .wb_dat_r(gp_dr), .wb_ack(gp_ack),
        .gpio_in(8'd0), .gpio_out(gpio_out), .gpio_oe(gpio_oe), .irq(gpio_irq_unused)
    );

    // ---- slave 4: UART_TX (banner) ----
    uart_tx #(.BAUD_DIV(UART_BAUD_DIV)) u_uart (
        .clk(clk), .rst(rst),
        .wb_adr(ua_adr), .wb_dat_w(ua_dw), .wb_sel(ua_sel), .wb_we(ua_we),
        .wb_stb(ua_stb), .wb_cyc(ua_cyc), .wb_dat_r(ua_dr), .wb_ack(ua_ack),
        .tx(uart_tx)
    );

    wire _unused = &{mem_instr, gpio_irq_unused, 1'b0};

endmodule

`default_nettype wire
