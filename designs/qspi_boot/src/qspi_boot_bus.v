/*
 * qspi_boot_bus — single-master Wishbone-classic interconnect + memory map for
 * the QSPI-boot SoC (SoC Arc S-3). One master (the PicoRV32 via pico_wb_bridge)
 * talks to five slaves selected by the top address bits.
 *
 * Memory map (32-bit byte addresses):
 *   0x0000_0000 .. 0x00FF_FFFF   BOOT ROM    on-chip bootloader code (reset vector, RO)
 *   0x0200_0000 .. 0x02FF_FFFF   QSPI FLASH  external NOR flash (app image, RO)  via flash ctrl
 *   0x0300_0000 .. 0x03FF_FFFF   QSPI PSRAM  external PSRAM (app runs here, R/W) via psram ctrl
 *   0x1000_0000 .. 0x1000_FFFF   GPIO        done flag / heartbeat
 *   0x1002_0000 .. 0x1002_FFFF   UART_TX     banner transmitter
 *
 * Decode is purely combinational; exactly one slave's STB is asserted per cycle.
 * Unmapped addresses ACK immediately (read 0) so a stray access never hangs the
 * core (a safety valve, not a feature).
 *
 * The boot ROM / flash / PSRAM windows reuse the S-1 adr[25:24] decode precedent
 * (designs/qspi_mem/src/wb_fabric.v): 00=ROM, 10=FLASH, 11=PSRAM. GPIO/UART live
 * in the 0x1000_0000 MMIO block like the S-2 fabric (designs/rv32_core).
 *
 * This fabric is mutation-free so the bus stays a fixed reference; the S-3
 * mutants live in the bootloader (copy bug) and the QSPI controller (timing bug).
 */
`default_nettype none

module qspi_boot_bus (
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
    input  wire [31:0] s_ua_dr, input wire s_ua_ack
);
    // Memory-window decode.
    wire [7:0] hi = m_adr[31:24];
    wire [1:0] mem_win = m_adr[25:24];      // within the low (0x00..0x03) memory space

    wire rom_win   = (hi == 8'h00);
    wire flash_win = (hi == 8'h02);
    wire psram_win = (hi == 8'h03);

    // MMIO peripherals at 0x1000_0000 + sub-window adr[19:16].
    wire mmio_win  = (hi == 8'h10);
    wire [3:0] sub = m_adr[19:16];
    wire gpio_win  = mmio_win & (sub == 4'h0);
    wire uart_win  = mmio_win & (sub == 4'h2);

    wire sel_rom  = rom_win;
    wire sel_fl   = flash_win;
    wire sel_ps   = psram_win;
    wire sel_gp   = gpio_win;
    wire sel_ua   = uart_win;

    // Broadcast bus to all slaves; gate stb/cyc by select.
    assign s_rom_adr=m_adr; assign s_rom_dw=m_dat_w; assign s_rom_sel=m_sel; assign s_rom_we=m_we;
    assign s_fl_adr =m_adr; assign s_fl_dw =m_dat_w; assign s_fl_sel =m_sel; assign s_fl_we =m_we;
    assign s_ps_adr =m_adr; assign s_ps_dw =m_dat_w; assign s_ps_sel =m_sel; assign s_ps_we =m_we;
    assign s_gp_adr =m_adr; assign s_gp_dw =m_dat_w; assign s_gp_sel =m_sel; assign s_gp_we =m_we;
    assign s_ua_adr =m_adr; assign s_ua_dw =m_dat_w; assign s_ua_sel =m_sel; assign s_ua_we =m_we;

    assign s_rom_stb = m_stb & sel_rom; assign s_rom_cyc = m_cyc & sel_rom;
    assign s_fl_stb  = m_stb & sel_fl;  assign s_fl_cyc  = m_cyc & sel_fl;
    assign s_ps_stb  = m_stb & sel_ps;  assign s_ps_cyc  = m_cyc & sel_ps;
    assign s_gp_stb  = m_stb & sel_gp;  assign s_gp_cyc  = m_cyc & sel_gp;
    assign s_ua_stb  = m_stb & sel_ua;  assign s_ua_cyc  = m_cyc & sel_ua;

    // Any address that matched no real slave: ack immediately, read 0.
    wire none = ~(sel_rom|sel_fl|sel_ps|sel_gp|sel_ua);

    assign m_ack = (sel_rom & s_rom_ack) | (sel_fl & s_fl_ack) | (sel_ps & s_ps_ack) |
                   (sel_gp  & s_gp_ack)  | (sel_ua & s_ua_ack)  | (none & m_stb);

    assign m_dat_r = sel_rom ? s_rom_dr :
                     sel_fl  ? s_fl_dr  :
                     sel_ps  ? s_ps_dr  :
                     sel_gp  ? s_gp_dr  :
                     sel_ua  ? s_ua_dr  : 32'd0;

    wire _unused = &{mem_win, 1'b0};

endmodule

`default_nettype wire
