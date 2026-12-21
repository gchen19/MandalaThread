/*
 * soc_rtos_bus — single-master Wishbone-classic interconnect + memory map for the
 * S-4 RTOS SoC. It extends the S-3 qspi_boot_bus map with a CLINT slave so the
 * RTOS has a machine-timer preemption tick + software-interrupt yield doorbell.
 *
 * Memory map (32-bit byte addresses):
 *   0x0000_0000 .. 0x00FF_FFFF   BOOT ROM    on-chip bootloader (reset vector, RO)
 *   0x0200_0000 .. 0x02FF_FFFF   QSPI FLASH  external NOR flash (RTOS image, RO)
 *   0x0300_0000 .. 0x03FF_FFFF   QSPI PSRAM  external PSRAM (RTOS runs here, R/W)
 *   0x1000_0000 .. 0x1000_FFFF   GPIO        task heartbeat / DONE
 *   0x1002_0000 .. 0x1002_FFFF   UART_TX     banner / console
 *   0x1100_0000 .. 0x11FF_FFFF   CLINT       mtime / mtimecmp / msip (SiFive)
 *
 * Decode is combinational; exactly one slave's STB is asserted per cycle. Any
 * unmapped address ACKs immediately (read 0) so a stray access never hangs.
 *
 * Provenance: original to MandalaThread; the ROM/flash/PSRAM/GPIO/UART decode is
 * copied from designs/qspi_boot/src/qspi_boot_bus.v (mutation-free reference),
 * with the CLINT window added for the RTOS tick.
 */
`default_nettype none

module soc_rtos_bus (
    // ---- master side (from pico_wb_bridge) ----
    input  wire [31:0] m_adr,
    input  wire [31:0] m_dat_w,
    input  wire [3:0]  m_sel,
    input  wire        m_we,
    input  wire        m_stb,
    input  wire        m_cyc,
    output wire [31:0] m_dat_r,
    output wire        m_ack,

    // ---- slave 0: boot ROM ----
    output wire [31:0] s_rom_adr, output wire [31:0] s_rom_dw, output wire [3:0] s_rom_sel,
    output wire s_rom_we, output wire s_rom_stb, output wire s_rom_cyc,
    input  wire [31:0] s_rom_dr, input wire s_rom_ack,

    // ---- slave 1: QSPI flash ctrl ----
    output wire [31:0] s_fl_adr, output wire [31:0] s_fl_dw, output wire [3:0] s_fl_sel,
    output wire s_fl_we, output wire s_fl_stb, output wire s_fl_cyc,
    input  wire [31:0] s_fl_dr, input wire s_fl_ack,

    // ---- slave 2: QSPI PSRAM ctrl ----
    output wire [31:0] s_ps_adr, output wire [31:0] s_ps_dw, output wire [3:0] s_ps_sel,
    output wire s_ps_we, output wire s_ps_stb, output wire s_ps_cyc,
    input  wire [31:0] s_ps_dr, input wire s_ps_ack,

    // ---- slave 3: GPIO ----
    output wire [31:0] s_gp_adr, output wire [31:0] s_gp_dw, output wire [3:0] s_gp_sel,
    output wire s_gp_we, output wire s_gp_stb, output wire s_gp_cyc,
    input  wire [31:0] s_gp_dr, input wire s_gp_ack,

    // ---- slave 4: UART_TX ----
    output wire [31:0] s_ua_adr, output wire [31:0] s_ua_dw, output wire [3:0] s_ua_sel,
    output wire s_ua_we, output wire s_ua_stb, output wire s_ua_cyc,
    input  wire [31:0] s_ua_dr, input wire s_ua_ack,

    // ---- slave 5: CLINT ----
    output wire [31:0] s_cl_adr, output wire [31:0] s_cl_dw, output wire [3:0] s_cl_sel,
    output wire s_cl_we, output wire s_cl_stb, output wire s_cl_cyc,
    input  wire [31:0] s_cl_dr, input wire s_cl_ack
);
    wire [7:0] hi = m_adr[31:24];

    wire rom_win   = (hi == 8'h00);
    wire flash_win = (hi == 8'h02);
    wire psram_win = (hi == 8'h03);
    wire clint_win = (hi == 8'h11);

    wire mmio_win  = (hi == 8'h10);
    wire [3:0] sub = m_adr[19:16];
    wire gpio_win  = mmio_win & (sub == 4'h0);
    wire uart_win  = mmio_win & (sub == 4'h2);

    wire sel_rom = rom_win;
    wire sel_fl  = flash_win;
    wire sel_ps  = psram_win;
    wire sel_gp  = gpio_win;
    wire sel_ua  = uart_win;
    wire sel_cl  = clint_win;

    // Broadcast bus to all slaves; gate stb/cyc by select.
    assign s_rom_adr=m_adr; assign s_rom_dw=m_dat_w; assign s_rom_sel=m_sel; assign s_rom_we=m_we;
    assign s_fl_adr =m_adr; assign s_fl_dw =m_dat_w; assign s_fl_sel =m_sel; assign s_fl_we =m_we;
    assign s_ps_adr =m_adr; assign s_ps_dw =m_dat_w; assign s_ps_sel =m_sel; assign s_ps_we =m_we;
    assign s_gp_adr =m_adr; assign s_gp_dw =m_dat_w; assign s_gp_sel =m_sel; assign s_gp_we =m_we;
    assign s_ua_adr =m_adr; assign s_ua_dw =m_dat_w; assign s_ua_sel =m_sel; assign s_ua_we =m_we;
    assign s_cl_adr =m_adr; assign s_cl_dw =m_dat_w; assign s_cl_sel =m_sel; assign s_cl_we =m_we;

    assign s_rom_stb = m_stb & sel_rom; assign s_rom_cyc = m_cyc & sel_rom;
    assign s_fl_stb  = m_stb & sel_fl;  assign s_fl_cyc  = m_cyc & sel_fl;
    assign s_ps_stb  = m_stb & sel_ps;  assign s_ps_cyc  = m_cyc & sel_ps;
    assign s_gp_stb  = m_stb & sel_gp;  assign s_gp_cyc  = m_cyc & sel_gp;
    assign s_ua_stb  = m_stb & sel_ua;  assign s_ua_cyc  = m_cyc & sel_ua;
    assign s_cl_stb  = m_stb & sel_cl;  assign s_cl_cyc  = m_cyc & sel_cl;

    wire none = ~(sel_rom|sel_fl|sel_ps|sel_gp|sel_ua|sel_cl);

    assign m_ack = (sel_rom & s_rom_ack) | (sel_fl & s_fl_ack) | (sel_ps & s_ps_ack) |
                   (sel_gp  & s_gp_ack)  | (sel_ua & s_ua_ack)  | (sel_cl & s_cl_ack) |
                   (none & m_stb);

    assign m_dat_r = sel_rom ? s_rom_dr :
                     sel_fl  ? s_fl_dr  :
                     sel_ps  ? s_ps_dr  :
                     sel_gp  ? s_gp_dr  :
                     sel_ua  ? s_ua_dr  :
                     sel_cl  ? s_cl_dr  : 32'd0;

endmodule

`default_nettype wire
