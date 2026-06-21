/*
 * dbg_soc — FAST debug harness for the RTOS scheduler (NOT a silicon target).
 *
 * It is the soc_rtos peripheral set (GPIO + UART-TX + CLINT) but with the RTOS
 * image in a flop RAM at 0x0000_0000 instead of behind the ~1.6M-cycle QSPI boot
 * copy, so the FreeRTOS port (context switch + tick) can be iterated in thousands
 * of cycles. The silicon/acceptance path stays the QSPI-boot tt_um_soc_rtos; this
 * harness exists only to develop/debug the port quickly and is excluded from the
 * acceptance gate.
 */
`default_nettype none

module dbg_soc #(
    parameter         RAM_INIT  = "",
    parameter integer RAM_WORDS = 4096,
    parameter integer RAM_AW    = 12,
    parameter integer UART_BAUD_DIV  = 16,
    parameter [31:0]  PROGADDR_RESET = 32'h0000_0000,
    parameter [31:0]  PROGADDR_IRQ   = 32'h0000_0010
) (
    input  wire        clk,
    input  wire        rst,
    output wire [7:0]  gpio_out,
    output wire        uart_tx,
    output wire        trap
);
    wire        mem_valid, mem_instr, mem_ready;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0]  mem_wstrb;
    wire [31:0] irq;

    wire mti, msi;
    assign irq = {26'd0, msi, 1'b0, mti, 3'd0};

    picorv32 #(
        .ENABLE_COUNTERS(1), .ENABLE_REGS_16_31(1), .ENABLE_REGS_DUALPORT(1),
        .TWO_STAGE_SHIFT(1), .BARREL_SHIFTER(0), .COMPRESSED_ISA(0),
        .CATCH_MISALIGN(1), .CATCH_ILLINSN(1), .ENABLE_MUL(1), .ENABLE_DIV(1),
        .ENABLE_IRQ(1), .ENABLE_IRQ_QREGS(1), .ENABLE_IRQ_TIMER(0),
        .PROGADDR_RESET(PROGADDR_RESET), .PROGADDR_IRQ(PROGADDR_IRQ),
        .STACKADDR(32'h0000_4000)
    ) u_cpu (
        .clk(clk), .resetn(~rst), .trap(trap),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb),
        .mem_rdata(mem_rdata),
        .mem_la_read(), .mem_la_write(), .mem_la_addr(), .mem_la_wdata(), .mem_la_wstrb(),
        .pcpi_valid(), .pcpi_insn(), .pcpi_rs1(), .pcpi_rs2(),
        .pcpi_wr(1'b0), .pcpi_rd(32'd0), .pcpi_wait(1'b0), .pcpi_ready(1'b0),
        .irq(irq), .eoi(), .trace_valid(), .trace_data()
    );

    wire [31:0] m_adr, m_dat_w, m_dat_r;
    wire [3:0]  m_sel;
    wire        m_we, m_stb, m_cyc, m_ack;
    pico_wb_bridge u_bridge (
        .clk(clk), .rst(rst),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata),
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack)
    );

    // decode: RAM @ 0x0 (hi==0), GPIO @ 0x10000000, UART @ 0x10020000, CLINT @ 0x11000000
    wire [7:0] hi = m_adr[31:24];
    wire ram_s = (hi == 8'h00);
    wire gp_s  = (hi == 8'h10) && (m_adr[19:16]==4'h0);
    wire ua_s  = (hi == 8'h10) && (m_adr[19:16]==4'h2);
    wire cl_s  = (hi == 8'h11);

    wire [31:0] ram_dr, gp_dr, ua_dr, cl_dr;
    wire ram_ack, gp_ack, ua_ack, cl_ack;

    dp_ram #(.WORDS(RAM_WORDS), .AW(RAM_AW), .RAM_INIT(RAM_INIT)) u_ram (
        .clk(clk), .rst(rst), .wb_adr(m_adr), .wb_dat_w(m_dat_w), .wb_sel(m_sel),
        .wb_we(m_we), .wb_stb(m_stb & ram_s), .wb_cyc(m_cyc & ram_s),
        .wb_dat_r(ram_dr), .wb_ack(ram_ack)
    );
    wire gpio_irq_u;
    gpio u_gpio (
        .clk(clk), .rst(rst), .wb_adr(m_adr), .wb_dat_w(m_dat_w), .wb_sel(m_sel),
        .wb_we(m_we), .wb_stb(m_stb & gp_s), .wb_cyc(m_cyc & gp_s),
        .wb_dat_r(gp_dr), .wb_ack(gp_ack),
        .gpio_in(8'd0), .gpio_out(gpio_out), .gpio_oe(), .irq(gpio_irq_u)
    );
    uart_tx #(.BAUD_DIV(UART_BAUD_DIV)) u_uart (
        .clk(clk), .rst(rst), .wb_adr(m_adr), .wb_dat_w(m_dat_w), .wb_sel(m_sel),
        .wb_we(m_we), .wb_stb(m_stb & ua_s), .wb_cyc(m_cyc & ua_s),
        .wb_dat_r(ua_dr), .wb_ack(ua_ack), .tx(uart_tx)
    );
    clint #(.TICK_DIV(1)) u_clint (
        .clk(clk), .rst(rst), .wb_adr(m_adr), .wb_dat_w(m_dat_w), .wb_sel(m_sel),
        .wb_we(m_we), .wb_stb(m_stb & cl_s), .wb_cyc(m_cyc & cl_s),
        .wb_dat_r(cl_dr), .wb_ack(cl_ack), .mti(mti), .msi(msi)
    );

    wire none = ~(ram_s|gp_s|ua_s|cl_s);
    assign m_ack = (ram_s&ram_ack)|(gp_s&gp_ack)|(ua_s&ua_ack)|(cl_s&cl_ack)|(none&m_stb);
    assign m_dat_r = ram_s?ram_dr : gp_s?gp_dr : ua_s?ua_dr : cl_s?cl_dr : 32'd0;

    wire _u = &{mem_instr, gpio_irq_u, 1'b0};
endmodule

`default_nettype wire
