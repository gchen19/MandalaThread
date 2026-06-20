/*
 * pwrmgt — power-management register block, Wishbone slave (SoC Arc S-6).
 *
 * The software-visible side of the clock-domain power states (D-013). The RTOS
 * uses these to gate idle peripherals and to request deep sleep; the core's own
 * WFI gating is automatic (see clkgate.v + the trap wrapper), independent of this
 * block.
 *
 * Register map (base 0x1003_0000):
 *   +0x00  CLKEN   per-peripheral clock-enable bits (1=clocked, 0=gated off)
 *                    bit0 GPIO  bit1 TIMER  bit2 UART
 *                  (reset = all enabled, so nothing is accidentally dark)
 *   +0x04  SLEEP   bit0 DEEPSLEEP request: write 1 to stop the core clock until a
 *                  timer/GPIO/UART interrupt wakes it. Hardware self-clears the
 *                  request when the core is re-clocked. (The core also clock-gates
 *                  on WFI automatically; DEEPSLEEP is the explicit, deeper state.)
 *
 * No mutant logic; the S-6 (clean,mutant) faults live in clkgate.v.
 */
`default_nettype none

module pwrmgt (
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

    output reg  [2:0]  clk_en,        // [0]=gpio [1]=timer [2]=uart
    output reg         deepsleep_req, // software deep-sleep request
    input  wire        wake           // any wake IRQ -> clear the request
);
    wire [7:0] off = wb_adr[7:0];
    wire access = wb_cyc & wb_stb & ~wb_ack;

    always @(posedge clk) begin
        if (rst) begin
            clk_en <= 3'b111;        // all peripherals clocked at reset
            deepsleep_req <= 1'b0;
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
        end else begin
            // a wake event self-clears the deep-sleep request
            if (wake) deepsleep_req <= 1'b0;

            wb_ack <= access;
            if (access & wb_we) begin
                case (off)
                    8'h00: clk_en <= wb_dat_w[2:0];
                    8'h04: deepsleep_req <= wb_dat_w[0];
                    default: ;
                endcase
            end
            case (off)
                8'h00: wb_dat_r <= {29'd0, clk_en};
                8'h04: wb_dat_r <= {31'd0, deepsleep_req};
                default: wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:8], wb_sel, wb_dat_w[31:3], 1'b0};

endmodule

`default_nettype wire
