/*
 * gpio — 8-bit general-purpose IO, Wishbone slave (SoC Arc S-2).
 *
 * Register map (base 0x1000_0000):
 *   +0x00  DIR    bit i: 1=output 0=input
 *   +0x04  OUT    output value driven on pins configured as outputs
 *   +0x08  IN     live input pin value (read-only)
 *   +0x0C  IEN    per-pin input-change interrupt enable
 *   +0x10  ISTAT  interrupt status (read-only); write-1-to-clear
 *
 * irq asserts when an enabled input pin changes level (rising or falling). This
 * is one of the PLIC's external sources (wakes the core from deep sleep, S-6).
 */
`default_nettype none

module gpio (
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

    input  wire [7:0]  gpio_in,
    output wire [7:0]  gpio_out,
    output wire [7:0]  gpio_oe,

    output wire        irq
);
    reg [7:0] dir, outv, ien, istat;
    reg [7:0] in_sync, in_prev;

    assign gpio_out = outv;
    assign gpio_oe  = dir;
    assign irq      = |(istat & ien);

    wire [7:0] off = wb_adr[7:0];
    wire access = wb_cyc & wb_stb & ~wb_ack;

    wire [7:0] changed = in_sync ^ in_prev;

    always @(posedge clk) begin
        if (rst) begin
            dir <= 8'd0; outv <= 8'd0; ien <= 8'd0; istat <= 8'd0;
            in_sync <= 8'd0; in_prev <= 8'd0;
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
        end else begin
            // 1-FF capture (a synchronizer FF chain would be 2; one is enough for
            // this functional model — the input here is testbench-driven)
            in_sync <= gpio_in;
            in_prev <= in_sync;
            // latch change events into istat for enabled-or-not pins; mask at irq
            istat <= istat | changed;

            wb_ack <= access;
            if (access & wb_we) begin
                case (off)
                    8'h00: dir  <= wb_dat_w[7:0];
                    8'h04: outv <= wb_dat_w[7:0];
                    8'h0C: ien  <= wb_dat_w[7:0];
                    8'h10: istat <= (istat | changed) & ~wb_dat_w[7:0]; // W1C
                    default: ;
                endcase
            end
            case (off)
                8'h00: wb_dat_r <= {24'd0, dir};
                8'h04: wb_dat_r <= {24'd0, outv};
                8'h08: wb_dat_r <= {24'd0, in_sync};
                8'h0C: wb_dat_r <= {24'd0, ien};
                8'h10: wb_dat_r <= {24'd0, istat};
                default: wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:8], wb_sel, wb_dat_w[31:8], 1'b0};

endmodule

`default_nettype wire
