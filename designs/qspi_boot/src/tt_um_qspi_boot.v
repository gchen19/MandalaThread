/*
 * tt_um_qspi_boot — SoC Arc S-3: a PicoRV32 SoC that boots from external QSPI
 * flash into external QSPI PSRAM via an on-chip boot ROM, then runs the booted
 * application (which prints a UART banner).
 *
 * This assembles the S-1 QSPI flash + PSRAM controllers (designs/qspi_mem) and an
 * S-2-class PicoRV32 core (designs/rv32_core) behind an on-chip boot ROM. The
 * boot ROM holds a first-stage bootloader (built by the riscv32 toolchain,
 * $readmemh'd in) that copies the application from flash to PSRAM and jumps.
 *
 * TT pin map:
 *   ui_in[7:0]   unused (reserved; future console RX)
 *   uo_out[7:0]  gpio_out  -> bit7 = boot/run DONE flag, bit[6:0] heartbeat
 *   uio[0] sclk        (out)   QSPI clock, shared by both controllers
 *   uio[1] io0/mosi    (out*)  controller -> part   (*oe drops during read)
 *   uio[2] io1/miso    (in)    part -> controller
 *   uio[3] cs_flash_n  (out)   flash chip select, active low
 *   uio[4] cs_psram_n  (out)   psram chip select, active low
 *   uio[5] uart_tx     (out)   UART banner transmit line (idle high)
 *   uio[6] trap        (out)   core trapped (observability)
 *   uio[7] (out, 0)    reserved
 *
 * ROM_INIT (the bootloader hex) is set by the cocotb Makefile / config.yaml via
 * $readmemh; with ROM_INIT="" the ROM is zero and the core traps immediately (a
 * deliberate, observable state).
 */
`default_nettype none

module tt_um_qspi_boot #(
    parameter         ROM_INIT  = "",
    parameter integer ROM_WORDS = 256,
    parameter integer ROM_AW    = 8,
    parameter integer UART_BAUD_DIV = 16
) (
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

    wire        qspi_sclk, qspi_mosi, qspi_mosi_oe;
    wire        cs_flash_n, cs_psram_n;
    // QSPI MISO (io1) is wired to uio[2] per the pin map below. MUTANT_PINMUX is
    // the S-5 Mutant B gate: a deliberate pin-mux misroute that reads MISO off the
    // wrong uio pin (uio[1], the MOSI line) so the controllers never see the flash
    // part's read data -> the boot copy can never fetch the image -> the GL/RTL
    // boot oracle catches it as a bounded timeout *before* submission. Default
    // (no define) is the correct route.
`ifdef MUTANT_PINMUX
    wire        qspi_miso = uio_in[1];
`else
    wire        qspi_miso = uio_in[2];
`endif
    wire [7:0]  gpio_out, gpio_oe;
    wire        uart_tx, trap;

    qspi_boot_soc #(
        .ROM_INIT(ROM_INIT),
        .ROM_WORDS(ROM_WORDS),
        .ROM_AW(ROM_AW),
        .UART_BAUD_DIV(UART_BAUD_DIV)
    ) u_soc (
        .clk(clk), .rst(rst),
        .qspi_sclk(qspi_sclk), .qspi_mosi(qspi_mosi), .qspi_mosi_oe(qspi_mosi_oe),
        .qspi_miso(qspi_miso), .cs_flash_n(cs_flash_n), .cs_psram_n(cs_psram_n),
        .gpio_out(gpio_out), .gpio_oe(gpio_oe), .uart_tx(uart_tx), .trap(trap)
    );

    assign uo_out = gpio_out;

    // uio: [0]=sclk [1]=io0 [2]=io1(in) [3]=cs_flash [4]=cs_psram
    //      [5]=uart_tx [6]=trap [7]=0
    assign uio_out = {1'b0, trap, uart_tx, cs_psram_n, cs_flash_n, 1'b0, qspi_mosi, qspi_sclk};

    // uio_oe: 1 = drive. io1 is the only input; io0 released during read turnaround.
    assign uio_oe  = {1'b1, 1'b1, 1'b1, 1'b1, 1'b1, 1'b0, qspi_mosi_oe, 1'b1};

    // uio_in: only the MISO line is consumed (uio[2] normally, uio[1] under
    // MUTANT_PINMUX). Tie off every other input bit so lint stays clean in both modes.
`ifdef MUTANT_PINMUX
    wire _unused = &{ena, ui_in, uio_in[7:2], uio_in[0], gpio_oe, 1'b0};
`else
    wire _unused = &{ena, ui_in, uio_in[7:3], uio_in[1:0], gpio_oe, 1'b0};
`endif

endmodule

`default_nettype wire
