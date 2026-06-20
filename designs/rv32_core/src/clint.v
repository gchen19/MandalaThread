/*
 * clint — Core-Local Interruptor (SoC Arc S-2). Memory-mapped machine timer and
 * software interrupt, SiFive register layout (base 0x1100_0000):
 *
 *   +0x0000  msip       (bit0) machine software interrupt pending (R/W)
 *   +0x4000  mtimecmp   [31:0] low word of the 64-bit compare
 *   +0x4004  mtimecmp   [63:32] high word
 *   +0xBFF8  mtime      [31:0] low word of the free-running 64-bit counter
 *   +0xBFFC  mtime      [63:32] high word
 *
 * mtime increments every clk when its tick enable is high (TICK_DIV lets the
 * test run a fast clock); the machine TIMER interrupt mti asserts while
 * mtime >= mtimecmp (the standard CLINT semantics — software clears it by
 * advancing mtimecmp). msi mirrors msip bit0. Both outputs drive the core's IRQ
 * lines (mti is the RTOS preemption tick, msi the inter-core/yield doorbell).
 *
 * No mutant logic here — the (clean,mutant) faults live in the PLIC and the core
 * trap-vector wrapper; CLINT is a fixed reference so the timer-tick rate the ISR
 * test checks is deterministic.
 */
`default_nettype none

module clint #(
    parameter integer TICK_DIV = 1   // mtime += 1 every TICK_DIV clocks
) (
    input  wire        clk,
    input  wire        rst,

    input  wire [31:0] wb_adr,
    input  wire [31:0] wb_dat_w,
    input  wire [3:0]  wb_sel,
    input  wire        wb_we,
    input  wire        wb_stb,
    input  wire        wb_cyc,
    output reg  [31:0] wb_dat_r,
    output reg         wb_ack,

    output wire        mti,   // machine timer interrupt
    output wire        msi    // machine software interrupt
);
    reg [63:0] mtime;
    reg [63:0] mtimecmp;
    reg        msip;
    reg [$clog2(TICK_DIV+1)-1:0] tickcnt;

    assign mti = (mtime >= mtimecmp) && (mtimecmp != 64'd0);
    assign msi = msip;

    wire [15:0] off = wb_adr[15:0];
    wire access = wb_cyc & wb_stb & ~wb_ack;

    // tick: does mtime advance this cycle? (TICK_DIV>1 => prescale)
    wire tick = (TICK_DIV <= 1) ||
                (tickcnt == TICK_DIV[$clog2(TICK_DIV+1)-1:0] - 1);

    // ONE always block drives all state (mtime, mtimecmp, msip, tickcnt) — no
    // multiple-driver conflict (a bus write to mtime takes priority over the
    // free-running increment that cycle).
    always @(posedge clk) begin
        if (rst) begin
            mtime    <= 64'd0;
            tickcnt  <= 0;
            mtimecmp <= 64'd0;     // 0 => timer IRQ masked until firmware arms it
            msip     <= 1'b0;
            wb_ack   <= 1'b0;
            wb_dat_r <= 32'd0;
        end else begin
            // free-running time base (prescaled)
            if (TICK_DIV > 1) tickcnt <= tick ? 0 : (tickcnt + 1'b1);
            if (tick) mtime <= mtime + 64'd1;

            wb_ack <= access;
            if (access & wb_we) begin
                case (off)
                    16'h0000: msip <= wb_dat_w[0];
                    16'h4000: mtimecmp[31:0]  <= wb_dat_w;
                    16'h4004: mtimecmp[63:32] <= wb_dat_w;
                    // mtime is writable too (spec allows); overrides the tick.
                    16'hBFF8: mtime[31:0]  <= wb_dat_w;
                    16'hBFFC: mtime[63:32] <= wb_dat_w;
                    default: ;
                endcase
            end

            case (off)
                16'h0000: wb_dat_r <= {31'd0, msip};
                16'h4000: wb_dat_r <= mtimecmp[31:0];
                16'h4004: wb_dat_r <= mtimecmp[63:32];
                16'hBFF8: wb_dat_r <= mtime[31:0];
                16'hBFFC: wb_dat_r <= mtime[63:32];
                default:  wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:16], wb_sel, 1'b0};

endmodule

`default_nettype wire
