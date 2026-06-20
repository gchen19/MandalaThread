/*
 * tt_um_rv32_core — SoC Arc S-2 (+ S-6): a PicoRV32 RV32IM core with privileged
 * interrupt infrastructure (CLINT + minimal PLIC), GPIO / system-timer / UART-RX
 * peripherals on a Wishbone fabric, and WFI/deep-sleep clock gating, on a TT
 * multi-tile. The core runs firmware preloaded into the on-chip RAM (no SRAM
 * macro, D-014; on the silicon path code/RAM move to external QSPI, Arc S-3/S-5).
 *
 * TT pin map:
 *   ui_in[0]   uart_rx          (in)  UART serial receive line
 *   ui_in[7:1] gpio_in[6:0]     (in)  7 GPIO input pins
 *   uo_out[7:0] gpio_out[7:0]   (out) 8 GPIO output values (driven per gpio_oe)
 *   uio[0]     core_asleep      (out) S-6 status: core clock gated off
 *   uio[1]     trap             (out) core trapped (illegal insn / fault)
 *   uio[2]     gpio_in[7]       (in)  8th GPIO input
 *   uio[7:3]   gpio_oe mirror   (out) low 5 gpio_oe bits (observability)
 *
 * Firmware image: RAM_INIT is set by config.yaml (harden) / the cocotb Makefile
 * (sim) to a $readmemh hex built by the riscv32 toolchain. With RAM_INIT="" the
 * RAM is zero and the core traps immediately (a deliberate, observable state).
 */
`default_nettype none

module tt_um_rv32_core #(
    parameter         RAM_INIT  = "",
    parameter integer RAM_WORDS = 512,
    parameter integer RAM_AW    = 9,
    parameter integer CLINT_TICK_DIV = 1,
    parameter integer UART_BAUD_DIV  = 16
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

    wire        uart_rx_pin = ui_in[0];
    wire [7:0]  gpio_in  = {uio_in[2], ui_in[7:1]};
    wire [7:0]  gpio_out, gpio_oe;
    wire        core_asleep, trap;

    rv32_soc #(
        .RAM_WORDS(RAM_WORDS),
        .RAM_AW(RAM_AW),
        .RAM_INIT(RAM_INIT),
        .CLINT_TICK_DIV(CLINT_TICK_DIV),
        .UART_BAUD_DIV(UART_BAUD_DIV)
    ) u_soc (
        .clk(clk), .rst(rst),
        .gpio_in(gpio_in), .gpio_out(gpio_out), .gpio_oe(gpio_oe),
        .uart_rx_pin(uart_rx_pin),
        .core_asleep(core_asleep), .trap(trap)
    );

    assign uo_out = gpio_out;

    // uio: [0]=asleep [1]=trap [2]=gpio_in[7](in) [7:3]=gpio_oe[4:0]
    assign uio_out = {gpio_oe[4:0], 1'b0, trap, core_asleep};
    assign uio_oe  = 8'b1111_1011;     // bit2 is an input (gpio_in[7]); rest out

    wire _unused = &{ena, uio_in[7:3], uio_in[1:0], gpio_oe[7:5], 1'b0};

endmodule

`default_nettype wire
