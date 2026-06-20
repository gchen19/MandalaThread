/*
 * rv32_bus — single-master Wishbone-classic interconnect + memory map for the
 * RV32 core SoC (SoC Arc S-2). One master (the PicoRV32 via pico_wb_bridge)
 * talks to six slaves selected by the top address bits.
 *
 * Memory map (32-bit byte addresses):
 *   0x0000_0000 .. 0x0FFF_FFFF   RAM        firmware code+data (on-chip, no SRAM macro)
 *   0x1000_0000 .. 0x1000_FFFF   GPIO       direction/out/in + IRQ
 *   0x1001_0000 .. 0x1001_FFFF   TIMER      system timer (period + IRQ)
 *   0x1002_0000 .. 0x1002_FFFF   UART_RX    receiver + RX-ready IRQ
 *   0x1003_0000 .. 0x1003_FFFF   PWRMGT     per-peripheral clock enables (S-6)
 *   0x0C00_0000 .. 0x0C3F_FFFF   PLIC       interrupt aggregator (priority/claim)
 *   0x1100_0000 .. 0x1100_FFFF   CLINT      mtime/mtimecmp + msip (machine timer/soft IRQ)
 *
 * Decode is purely combinational; exactly one slave's STB is asserted per cycle.
 * Unmapped addresses ACK immediately (read 0) so a stray access never hangs the
 * core (the firmware never does this; it is a safety valve, not a feature).
 *
 * MUTANT_PLIC_BUG and MUTANT_MTVEC are handled in the PLIC and the core wrapper,
 * not here; this fabric is mutation-free so the bus is a fixed reference.
 */
`default_nettype none

module rv32_bus (
    // ---- master side (from pico_wb_bridge) ----
    input  wire [31:0] m_adr,
    input  wire [31:0] m_dat_w,
    input  wire [3:0]  m_sel,
    input  wire        m_we,
    input  wire        m_stb,
    input  wire        m_cyc,
    output wire [31:0] m_dat_r,
    output wire        m_ack,

    // ---- slave 0: RAM ----
    output wire [31:0] s_ram_adr, output wire [31:0] s_ram_dw, output wire [3:0] s_ram_sel,
    output wire s_ram_we, output wire s_ram_stb, output wire s_ram_cyc,
    input  wire [31:0] s_ram_dr, input wire s_ram_ack,

    // ---- slave 1: GPIO ----
    output wire [31:0] s_gpio_adr, output wire [31:0] s_gpio_dw, output wire [3:0] s_gpio_sel,
    output wire s_gpio_we, output wire s_gpio_stb, output wire s_gpio_cyc,
    input  wire [31:0] s_gpio_dr, input wire s_gpio_ack,

    // ---- slave 2: TIMER ----
    output wire [31:0] s_tmr_adr, output wire [31:0] s_tmr_dw, output wire [3:0] s_tmr_sel,
    output wire s_tmr_we, output wire s_tmr_stb, output wire s_tmr_cyc,
    input  wire [31:0] s_tmr_dr, input wire s_tmr_ack,

    // ---- slave 3: UART_RX ----
    output wire [31:0] s_uart_adr, output wire [31:0] s_uart_dw, output wire [3:0] s_uart_sel,
    output wire s_uart_we, output wire s_uart_stb, output wire s_uart_cyc,
    input  wire [31:0] s_uart_dr, input wire s_uart_ack,

    // ---- slave 4: PWRMGT (S-6 clock enables) ----
    output wire [31:0] s_pwr_adr, output wire [31:0] s_pwr_dw, output wire [3:0] s_pwr_sel,
    output wire s_pwr_we, output wire s_pwr_stb, output wire s_pwr_cyc,
    input  wire [31:0] s_pwr_dr, input wire s_pwr_ack,

    // ---- slave 5: PLIC ----
    output wire [31:0] s_plic_adr, output wire [31:0] s_plic_dw, output wire [3:0] s_plic_sel,
    output wire s_plic_we, output wire s_plic_stb, output wire s_plic_cyc,
    input  wire [31:0] s_plic_dr, input wire s_plic_ack,

    // ---- slave 6: CLINT ----
    output wire [31:0] s_clint_adr, output wire [31:0] s_clint_dw, output wire [3:0] s_clint_sel,
    output wire s_clint_we, output wire s_clint_stb, output wire s_clint_cyc,
    input  wire [31:0] s_clint_dr, input wire s_clint_ack
);
    // Window decode.
    wire [3:0] nyb = m_adr[31:28];        // top nibble: 0=RAM/PLIC, 1=MMIO block
    wire is_ram   = (nyb == 4'h0);
    // PLIC at 0x0C00_0000: top nibble 0, next nibble C.
    wire plic_win = (m_adr[31:24] == 8'h0C);
    // CLINT at 0x1100_0000.
    wire clint_win = (m_adr[31:24] == 8'h11);
    // MMIO peripherals at 0x1000_0000 + sub-window adr[19:16].
    wire mmio_win  = (m_adr[31:24] == 8'h10);
    wire [3:0] sub = m_adr[19:16];
    wire gpio_win = mmio_win & (sub == 4'h0);
    wire tmr_win  = mmio_win & (sub == 4'h1);
    wire uart_win = mmio_win & (sub == 4'h2);
    wire pwr_win  = mmio_win & (sub == 4'h3);

    // RAM is the catch-all so an unmapped low address still acks (read 0).
    wire ram_win = is_ram & ~plic_win;

    wire sel_ram   = ram_win;
    wire sel_gpio  = gpio_win;
    wire sel_tmr   = tmr_win;
    wire sel_uart  = uart_win;
    wire sel_pwr   = pwr_win;
    wire sel_plic  = plic_win;
    wire sel_clint = clint_win;

    // Broadcast bus to all slaves; gate stb/cyc by select.
    assign s_ram_adr=m_adr;   assign s_ram_dw=m_dat_w;   assign s_ram_sel=m_sel;   assign s_ram_we=m_we;
    assign s_gpio_adr=m_adr;  assign s_gpio_dw=m_dat_w;  assign s_gpio_sel=m_sel;  assign s_gpio_we=m_we;
    assign s_tmr_adr=m_adr;   assign s_tmr_dw=m_dat_w;   assign s_tmr_sel=m_sel;   assign s_tmr_we=m_we;
    assign s_uart_adr=m_adr;  assign s_uart_dw=m_dat_w;  assign s_uart_sel=m_sel;  assign s_uart_we=m_we;
    assign s_pwr_adr=m_adr;   assign s_pwr_dw=m_dat_w;   assign s_pwr_sel=m_sel;   assign s_pwr_we=m_we;
    assign s_plic_adr=m_adr;  assign s_plic_dw=m_dat_w;  assign s_plic_sel=m_sel;  assign s_plic_we=m_we;
    assign s_clint_adr=m_adr; assign s_clint_dw=m_dat_w; assign s_clint_sel=m_sel; assign s_clint_we=m_we;

    assign s_ram_stb   = m_stb & sel_ram;   assign s_ram_cyc   = m_cyc & sel_ram;
    assign s_gpio_stb  = m_stb & sel_gpio;  assign s_gpio_cyc  = m_cyc & sel_gpio;
    assign s_tmr_stb   = m_stb & sel_tmr;   assign s_tmr_cyc   = m_cyc & sel_tmr;
    assign s_uart_stb  = m_stb & sel_uart;  assign s_uart_cyc  = m_cyc & sel_uart;
    assign s_pwr_stb   = m_stb & sel_pwr;   assign s_pwr_cyc   = m_cyc & sel_pwr;
    assign s_plic_stb  = m_stb & sel_plic;  assign s_plic_cyc  = m_cyc & sel_plic;
    assign s_clint_stb = m_stb & sel_clint; assign s_clint_cyc = m_cyc & sel_clint;

    // Any address that matched no real slave: ack immediately, read 0.
    wire none = ~(sel_ram|sel_gpio|sel_tmr|sel_uart|sel_pwr|sel_plic|sel_clint);

    assign m_ack = (sel_ram   & s_ram_ack)   | (sel_gpio  & s_gpio_ack)  |
                   (sel_tmr   & s_tmr_ack)   | (sel_uart  & s_uart_ack)  |
                   (sel_pwr   & s_pwr_ack)   | (sel_plic  & s_plic_ack)  |
                   (sel_clint & s_clint_ack) | (none & m_stb);

    assign m_dat_r = sel_ram   ? s_ram_dr   :
                     sel_gpio  ? s_gpio_dr  :
                     sel_tmr   ? s_tmr_dr   :
                     sel_uart  ? s_uart_dr  :
                     sel_pwr   ? s_pwr_dr   :
                     sel_plic  ? s_plic_dr  :
                     sel_clint ? s_clint_dr : 32'd0;

endmodule

`default_nettype wire
