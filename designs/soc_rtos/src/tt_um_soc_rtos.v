/*
 * tt_um_soc_rtos — SoC Arc S-4 top: a PicoRV32 SoC that boots from external QSPI
 * flash into external QSPI PSRAM (the S-3 copy-boot flow) and then runs a
 * preemptive RTOS (FreeRTOS, PicoRV32 IRQ-ABI port) scheduling multiple tasks via
 * the on-chip CLINT machine-timer tick.
 *
 * TT pin map (identical to tt_um_qspi_boot so it drops into the same harness):
 *   ui_in[7:0]   unused (reserved; future console RX)
 *   uo_out[7:0]  gpio_out  -> bit0 blink heartbeat, bit3 RTOS-up, bit[7:4] worker
 *   uio[0] sclk        (out)   QSPI clock, shared by both controllers
 *   uio[1] io0/mosi    (out*)  controller -> part   (*oe drops during read)
 *   uio[2] io1/miso    (in)    part -> controller
 *   uio[3] cs_flash_n  (out)   flash chip select, active low
 *   uio[4] cs_psram_n  (out)   psram chip select, active low
 *   uio[5] uart_tx     (out)   UART banner / console line (idle high)
 *   uio[6] trap        (out)   core trapped (observability)
 *   uio[7] (out, 0)    reserved
 */
`default_nettype none

module tt_um_soc_rtos #(
    parameter         ROM_INIT  = "",
    parameter integer ROM_WORDS = 256,
    parameter integer ROM_AW    = 8,
    parameter integer UART_BAUD_DIV  = 16,
    parameter integer CLINT_TICK_DIV = 1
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
    wire        qspi_miso = uio_in[2];
    wire [7:0]  gpio_out, gpio_oe;
    wire        uart_tx, trap;

    soc_rtos #(
        .ROM_INIT(ROM_INIT),
        .ROM_WORDS(ROM_WORDS),
        .ROM_AW(ROM_AW),
        .UART_BAUD_DIV(UART_BAUD_DIV),
        .CLINT_TICK_DIV(CLINT_TICK_DIV)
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
    assign uio_oe  = {1'b1, 1'b1, 1'b1, 1'b1, 1'b1, 1'b0, qspi_mosi_oe, 1'b1};

    wire _unused = &{ena, ui_in, uio_in[7:3], uio_in[1:0], gpio_oe, 1'b0};

endmodule

`default_nettype wire
