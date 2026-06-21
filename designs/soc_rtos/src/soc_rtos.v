/*
 * soc_rtos — SoC Arc S-4 integration: a PicoRV32 RV32IM core that boots from
 * external QSPI flash into external QSPI PSRAM (the S-3 copy-boot flow, reused
 * verbatim) AND carries a CLINT so a real RTOS (FreeRTOS, PicoRV32 IRQ-ABI port)
 * can take a periodic machine-timer tick (preemption) and a software-interrupt
 * yield doorbell.
 *
 *   PicoRV32 --native--> pico_wb_bridge --WB master--> soc_rtos_bus
 *      |  irq[31:0]                                         |
 *      | irq[3]=mti  irq[5]=msi                             +-- boot_rom (bootloader, RO)
 *      |     ^           ^                                  +-- qspi_flash_ctrl --+
 *      |     |           |                                  +-- qspi_psram_ctrl --+ shared QSPI bus
 *      |     +-----------+--- CLINT (mtime/mtimecmp/msip)   +-- gpio  (task pins)
 *      |                                                    +-- uart_tx (banner/console)
 *      |                                                    +-- clint
 *
 * Trap model = PicoRV32 IRQ ABI (ADR D-015): PROGADDR_IRQ is the fixed interrupt
 * entry (the FreeRTOS port's irq_entry trampoline), the pending bitmap arrives in
 * q1, retirq returns. The RTOS image is linked to run from PSRAM at 0x0300_0000
 * and lays irq_entry's vector at 0x0300_0010, so PROGADDR_IRQ defaults there.
 *
 * Mutants:
 *   MUTANT_SCHED  (S-4 Mutant A): the CLINT machine-timer interrupt is dropped
 *       from the core's irq bus (mti never reaches irq[3]) -> the FreeRTOS tick
 *       never fires -> the periodic blink task never preempts -> the GPIO-toggle
 *       gate fails. Catches a CLINT/timer interrupt-integration bug a unit test
 *       (which can poke the CLINT regs directly) would miss.
 */
`default_nettype none

module soc_rtos #(
    parameter         ROM_INIT  = "",
    parameter integer ROM_WORDS = 256,
    parameter integer ROM_AW    = 8,
    parameter integer UART_BAUD_DIV  = 16,
    parameter integer CLINT_TICK_DIV = 1,
    parameter [31:0]  PROGADDR_RESET = 32'h0000_0000,
    parameter [31:0]  PROGADDR_IRQ   = 32'h0300_0010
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

    // GPIO (task heartbeat / DONE) + UART banner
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
    wire [31:0] irq;
    wire [31:0] eoi;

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
        .ENABLE_IRQ_TIMER(0),     // CLINT is the timer source; disable the built-in
        .PROGADDR_RESET(PROGADDR_RESET),
        .PROGADDR_IRQ(PROGADDR_IRQ),
        .STACKADDR(32'h0303_0000)  // top of the PSRAM app window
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
        .irq(irq),
        .eoi(eoi),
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
    wire [31:0] cl_adr,cl_dw,cl_dr;    wire [3:0] cl_sel;  wire cl_we,cl_stb,cl_cyc,cl_ack;

    soc_rtos_bus u_bus (
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack),
        .s_rom_adr(rom_adr),.s_rom_dw(rom_dw),.s_rom_sel(rom_sel),.s_rom_we(rom_we),.s_rom_stb(rom_stb),.s_rom_cyc(rom_cyc),.s_rom_dr(rom_dr),.s_rom_ack(rom_ack),
        .s_fl_adr(fl_adr),.s_fl_dw(fl_dw),.s_fl_sel(fl_sel),.s_fl_we(fl_we),.s_fl_stb(fl_stb),.s_fl_cyc(fl_cyc),.s_fl_dr(fl_dr),.s_fl_ack(fl_ack),
        .s_ps_adr(ps_adr),.s_ps_dw(ps_dw),.s_ps_sel(ps_sel),.s_ps_we(ps_we),.s_ps_stb(ps_stb),.s_ps_cyc(ps_cyc),.s_ps_dr(ps_dr),.s_ps_ack(ps_ack),
        .s_gp_adr(gp_adr),.s_gp_dw(gp_dw),.s_gp_sel(gp_sel),.s_gp_we(gp_we),.s_gp_stb(gp_stb),.s_gp_cyc(gp_cyc),.s_gp_dr(gp_dr),.s_gp_ack(gp_ack),
        .s_ua_adr(ua_adr),.s_ua_dw(ua_dw),.s_ua_sel(ua_sel),.s_ua_we(ua_we),.s_ua_stb(ua_stb),.s_ua_cyc(ua_cyc),.s_ua_dr(ua_dr),.s_ua_ack(ua_ack),
        .s_cl_adr(cl_adr),.s_cl_dw(cl_dw),.s_cl_sel(cl_sel),.s_cl_we(cl_we),.s_cl_stb(cl_stb),.s_cl_cyc(cl_cyc),.s_cl_dr(cl_dr),.s_cl_ack(cl_ack)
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

    wire flash_active = ~f_cs_n;
    wire psram_active = ~p_cs_n;
    assign qspi_sclk    = flash_active ? f_sclk    : (psram_active ? p_sclk    : 1'b0);
    assign qspi_mosi    = flash_active ? f_mosi    : (psram_active ? p_mosi    : 1'b0);
    assign qspi_mosi_oe = flash_active ? f_mosi_oe : (psram_active ? p_mosi_oe : 1'b0);
    assign cs_flash_n   = f_cs_n;
    assign cs_psram_n   = p_cs_n;

    // ---- slave 3: GPIO (task heartbeat / DONE) ----
    wire gpio_irq_unused;
    gpio u_gpio (
        .clk(clk), .rst(rst),
        .wb_adr(gp_adr), .wb_dat_w(gp_dw), .wb_sel(gp_sel), .wb_we(gp_we),
        .wb_stb(gp_stb), .wb_cyc(gp_cyc), .wb_dat_r(gp_dr), .wb_ack(gp_ack),
        .gpio_in(8'd0), .gpio_out(gpio_out), .gpio_oe(gpio_oe), .irq(gpio_irq_unused)
    );

    // ---- slave 4: UART_TX (banner / console) ----
    uart_tx #(.BAUD_DIV(UART_BAUD_DIV)) u_uart (
        .clk(clk), .rst(rst),
        .wb_adr(ua_adr), .wb_dat_w(ua_dw), .wb_sel(ua_sel), .wb_we(ua_we),
        .wb_stb(ua_stb), .wb_cyc(ua_cyc), .wb_dat_r(ua_dr), .wb_ack(ua_ack),
        .tx(uart_tx)
    );

    // ---- slave 5: CLINT (machine timer + software interrupt) ----
    wire mti, msi;
    clint #(.TICK_DIV(CLINT_TICK_DIV)) u_clint (
        .clk(clk), .rst(rst),
        .wb_adr(cl_adr), .wb_dat_w(cl_dw), .wb_sel(cl_sel), .wb_we(cl_we),
        .wb_stb(cl_stb), .wb_cyc(cl_cyc), .wb_dat_r(cl_dr), .wb_ack(cl_ack),
        .mti(mti), .msi(msi)
    );

    // ---- IRQ assembly into PicoRV32's irq[31:0] (mirrors rv32_soc.v) ----
    //   irq[3] = CLINT machine timer (mti) -> the RTOS preemption tick
    //   irq[5] = CLINT software interrupt (msi) -> the yield doorbell
    //   irq[4] = external (PLIC) -- unused here (UART-TX is polled), tied 0
`ifdef MUTANT_SCHED
    // BUG: drop the machine-timer interrupt from the core's irq bus. The CLINT
    // still ticks and the regs still read back (a unit test poking the CLINT
    // passes), but mti never reaches irq[3] -> the FreeRTOS tick never fires ->
    // the periodic blink task never preempts -> the GPIO-toggle gate fails.
    assign irq = {26'd0, msi, 1'b0, 1'b0, 3'd0};
`else
    assign irq = {26'd0, msi, 1'b0, mti, 3'd0};
`endif

    wire _unused = &{eoi, mem_instr, gpio_irq_unused, 1'b0};

endmodule

`default_nettype wire
