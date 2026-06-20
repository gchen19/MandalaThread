/*
 * rv32_soc — SoC Arc S-2 integration: a PicoRV32 RV32IM core + privileged
 * interrupt infrastructure (CLINT + minimal PLIC) + GPIO/timer/UART peripherals
 * on a Wishbone fabric, with S-6 clock-gating folded in.
 *
 *   PicoRV32 (RV32IM) --native mem--> pico_wb_bridge --WB master--> rv32_bus
 *      |                                                               |
 *      irq[31:0] <-- {msi, eip, mti, ...}                              +-- dp_ram (firmware)
 *                       ^    ^    ^                                    +-- gpio  --irq_gpio--+
 *                       |    |    +-- CLINT machine timer interrupt    +-- mtimer--irq_timer-+--> PLIC --eip
 *                       |    +------- PLIC external interrupt (eip)    +-- uart_rx--irq_uart-+
 *                       +------------ CLINT machine software interrupt +-- pwrmgt (S-6 clk en)
 *                                                                      +-- clint (mtime/cmp)
 *                                                                      +-- plic
 *
 * Trap model. PicoRV32 uses its own IRQ ABI (a fixed IRQ entry at PROGADDR_IRQ,
 * the pending-IRQ bitmap delivered in q1, retirq to return) rather than the
 * standard RISC-V CSR mtvec/mcause/mstatus path. It is functionally the trap
 * infrastructure an RTOS needs — vectored entry, a cause, masking, and return —
 * with PROGADDR_IRQ playing the role of mtvec. See docs/work/11-rv32-core.md and
 * ADR D-015 for the rationale and the standard-CSR caveat.
 *
 * IRQ line assignment into PicoRV32 irq[31:0]:
 *   irq[3] = CLINT machine timer (mti)          -- the RTOS preemption tick
 *   irq[4] = PLIC external interrupt (eip)       -- UART/timer/GPIO via PLIC
 *   irq[5] = CLINT machine software (msi)        -- yield/doorbell
 * (irq[2:0] are PicoRV32's internal timer/ebreak/buserror slots; left unused with
 *  ENABLE_IRQ_TIMER=0 so the CLINT is the sole timer source.)
 *
 * PROGADDR_IRQ is parameterised so MUTANT_MTVEC can point it at a wrong handler
 * address (the (clean,mutant) wrong-vector fault) without touching the core.
 */
`default_nettype none

module rv32_soc #(
    parameter integer RAM_WORDS = 512,
    parameter integer RAM_AW    = 9,
    parameter         RAM_INIT  = "",
    parameter integer CLINT_TICK_DIV = 1,
    parameter integer UART_BAUD_DIV  = 16,
    parameter [31:0]  PROGADDR_RESET = 32'h0000_0000,
`ifdef MUTANT_MTVEC
    // BUG: the IRQ vector points at a wrong address -> traps run garbage / the
    // wrong handler -> the ISR-counter test fails.
    parameter [31:0]  PROGADDR_IRQ = 32'h0000_0040
`else
    parameter [31:0]  PROGADDR_IRQ = 32'h0000_0010
`endif
) (
    input  wire        clk,
    input  wire        rst,

    // GPIO pins
    input  wire [7:0]  gpio_in,
    output wire [7:0]  gpio_out,
    output wire [7:0]  gpio_oe,

    // UART serial in
    input  wire        uart_rx_pin,

    // observability for the testbench / gate-level VCD
    output wire        core_asleep,
    output wire        trap
);
    // ---- core <-> bridge native bus ----
    wire        mem_valid, mem_instr, mem_ready;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0]  mem_wstrb;
    wire [31:0] irq;
    wire [31:0] eoi;

    // ---- clock gating (S-6) ----
    wire        core_clk;
    wire        sleep_req;
    wire        any_irq_pending = |irq;       // any pending IRQ wakes the core
    clkgate u_clkgate (
        .clk(clk), .rst(rst),
        .sleep_req(sleep_req),
        .irq_pending(any_irq_pending),
        .core_clk(core_clk),
        .asleep(core_asleep)
    );

    // ---- PicoRV32 (RV32IM) ----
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
        .ENABLE_MUL(1),         // RV32I -> RV32IM
        .ENABLE_DIV(1),
        .ENABLE_IRQ(1),
        .ENABLE_IRQ_QREGS(1),
        .ENABLE_IRQ_TIMER(0),   // CLINT is the timer; disable the built-in one
        .PROGADDR_RESET(PROGADDR_RESET),
        .PROGADDR_IRQ(PROGADDR_IRQ),
        .STACKADDR(32'h0000_0000 + (RAM_WORDS*4))  // top of RAM
    ) u_cpu (
        .clk(core_clk),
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
        .clk(core_clk), .rst(rst),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb),
        .mem_rdata(mem_rdata),
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack)
    );

    // ---- per-slave Wishbone wires ----
    wire [31:0] ram_adr,ram_dw,ram_dr; wire [3:0] ram_sel; wire ram_we,ram_stb,ram_cyc,ram_ack;
    wire [31:0] gp_adr,gp_dw,gp_dr;    wire [3:0] gp_sel;  wire gp_we,gp_stb,gp_cyc,gp_ack;
    wire [31:0] tm_adr,tm_dw,tm_dr;    wire [3:0] tm_sel;  wire tm_we,tm_stb,tm_cyc,tm_ack;
    wire [31:0] ua_adr,ua_dw,ua_dr;    wire [3:0] ua_sel;  wire ua_we,ua_stb,ua_cyc,ua_ack;
    wire [31:0] pw_adr,pw_dw,pw_dr;    wire [3:0] pw_sel;  wire pw_we,pw_stb,pw_cyc,pw_ack;
    wire [31:0] pl_adr,pl_dw,pl_dr;    wire [3:0] pl_sel;  wire pl_we,pl_stb,pl_cyc,pl_ack;
    wire [31:0] cl_adr,cl_dw,cl_dr;    wire [3:0] cl_sel;  wire cl_we,cl_stb,cl_cyc,cl_ack;

    rv32_bus u_bus (
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack),
        .s_ram_adr(ram_adr),.s_ram_dw(ram_dw),.s_ram_sel(ram_sel),.s_ram_we(ram_we),.s_ram_stb(ram_stb),.s_ram_cyc(ram_cyc),.s_ram_dr(ram_dr),.s_ram_ack(ram_ack),
        .s_gpio_adr(gp_adr),.s_gpio_dw(gp_dw),.s_gpio_sel(gp_sel),.s_gpio_we(gp_we),.s_gpio_stb(gp_stb),.s_gpio_cyc(gp_cyc),.s_gpio_dr(gp_dr),.s_gpio_ack(gp_ack),
        .s_tmr_adr(tm_adr),.s_tmr_dw(tm_dw),.s_tmr_sel(tm_sel),.s_tmr_we(tm_we),.s_tmr_stb(tm_stb),.s_tmr_cyc(tm_cyc),.s_tmr_dr(tm_dr),.s_tmr_ack(tm_ack),
        .s_uart_adr(ua_adr),.s_uart_dw(ua_dw),.s_uart_sel(ua_sel),.s_uart_we(ua_we),.s_uart_stb(ua_stb),.s_uart_cyc(ua_cyc),.s_uart_dr(ua_dr),.s_uart_ack(ua_ack),
        .s_pwr_adr(pw_adr),.s_pwr_dw(pw_dw),.s_pwr_sel(pw_sel),.s_pwr_we(pw_we),.s_pwr_stb(pw_stb),.s_pwr_cyc(pw_cyc),.s_pwr_dr(pw_dr),.s_pwr_ack(pw_ack),
        .s_plic_adr(pl_adr),.s_plic_dw(pl_dw),.s_plic_sel(pl_sel),.s_plic_we(pl_we),.s_plic_stb(pl_stb),.s_plic_cyc(pl_cyc),.s_plic_dr(pl_dr),.s_plic_ack(pl_ack),
        .s_clint_adr(cl_adr),.s_clint_dw(cl_dw),.s_clint_sel(cl_sel),.s_clint_we(cl_we),.s_clint_stb(cl_stb),.s_clint_cyc(cl_cyc),.s_clint_dr(cl_dr),.s_clint_ack(cl_ack)
    );

    // ---- RAM (firmware) ----
    // RAM and all peripherals/interrupt controllers run on the FREE-RUNNING clk,
    // not the gated core_clk: while the core is clock-gated asleep (S-6), the
    // CLINT/timer/UART/GPIO must keep running to raise the wake interrupt. Only
    // the core + its bridge are gated.
    dp_ram #(.WORDS(RAM_WORDS), .AW(RAM_AW), .RAM_INIT(RAM_INIT)) u_ram (
        .clk(clk), .rst(rst),
        .wb_adr(ram_adr), .wb_dat_w(ram_dw), .wb_sel(ram_sel), .wb_we(ram_we),
        .wb_stb(ram_stb), .wb_cyc(ram_cyc), .wb_dat_r(ram_dr), .wb_ack(ram_ack)
    );

    // ---- peripherals (clock-gateable via pwrmgt clk_en, S-6) ----
    wire [2:0] clk_en;
    wire       irq_gpio, irq_timer, irq_uart;

    gpio u_gpio (
        .clk(clk), .rst(rst),
        .wb_adr(gp_adr), .wb_dat_w(gp_dw), .wb_sel(gp_sel), .wb_we(gp_we),
        .wb_stb(gp_stb), .wb_cyc(gp_cyc), .wb_dat_r(gp_dr), .wb_ack(gp_ack),
        .gpio_in(gpio_in), .gpio_out(gpio_out), .gpio_oe(gpio_oe), .irq(irq_gpio)
    );

    mtimer u_mtimer (
        .clk(clk), .rst(rst),
        .wb_adr(tm_adr), .wb_dat_w(tm_dw), .wb_sel(tm_sel), .wb_we(tm_we),
        .wb_stb(tm_stb), .wb_cyc(tm_cyc), .wb_dat_r(tm_dr), .wb_ack(tm_ack),
        .irq(irq_timer)
    );

    uart_rx #(.BAUD_DIV(UART_BAUD_DIV)) u_uart (
        .clk(clk), .rst(rst),
        .wb_adr(ua_adr), .wb_dat_w(ua_dw), .wb_sel(ua_sel), .wb_we(ua_we),
        .wb_stb(ua_stb), .wb_cyc(ua_cyc), .wb_dat_r(ua_dr), .wb_ack(ua_ack),
        .rx(uart_rx_pin), .irq(irq_uart)
    );

    // ---- PLIC: aggregate peripheral IRQs into the external line ----
    wire eip;
    plic u_plic (
        .clk(clk), .rst(rst),
        .wb_adr(pl_adr), .wb_dat_w(pl_dw), .wb_sel(pl_sel), .wb_we(pl_we),
        .wb_stb(pl_stb), .wb_cyc(pl_cyc), .wb_dat_r(pl_dr), .wb_ack(pl_ack),
        .irq_uart(irq_uart), .irq_timer(irq_timer), .irq_gpio(irq_gpio),
        .eip(eip)
    );

    // ---- CLINT: machine timer + software interrupt ----
    wire mti, msi;
    clint #(.TICK_DIV(CLINT_TICK_DIV)) u_clint (
        .clk(clk), .rst(rst),
        .wb_adr(cl_adr), .wb_dat_w(cl_dw), .wb_sel(cl_sel), .wb_we(cl_we),
        .wb_stb(cl_stb), .wb_cyc(cl_cyc), .wb_dat_r(cl_dr), .wb_ack(cl_ack),
        .mti(mti), .msi(msi)
    );

    // ---- power management (S-6 software side) ----
    wire wake = mti | msi | eip;     // any interrupt wakes deep sleep
    pwrmgt u_pwr (
        .clk(clk), .rst(rst),
        .wb_adr(pw_adr), .wb_dat_w(pw_dw), .wb_sel(pw_sel), .wb_we(pw_we),
        .wb_stb(pw_stb), .wb_cyc(pw_cyc), .wb_dat_r(pw_dr), .wb_ack(pw_ack),
        .clk_en(clk_en), .deepsleep_req(sleep_req), .wake(wake)
    );

    // ---- IRQ assembly into PicoRV32's irq[31:0] ----
    assign irq = {26'd0, msi, eip, mti, 3'd0};
    //                    [5]  [4]  [3] [2:0]

    wire _unused = &{eoi, clk_en, mem_instr, 1'b0};

endmodule

`default_nettype wire
