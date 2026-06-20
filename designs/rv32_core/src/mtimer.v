/*
 * mtimer — a simple system timer block, Wishbone slave (SoC Arc S-2).
 *
 * Distinct from the CLINT mtime (which is the RTOS preemption tick). This is a
 * general-purpose down-counter peripheral whose terminal-count raises a PLIC
 * external interrupt — used to demonstrate the PLIC external-IRQ path and as a
 * GPIO/timer deep-sleep wake source (S-6).
 *
 * Register map (base 0x1001_0000):
 *   +0x00  CTRL    bit0 ENABLE, bit1 RELOAD(auto), bit2 IEN
 *   +0x04  RELOAD  reload value (count starts here)
 *   +0x08  COUNT   live counter (read-only)
 *   +0x0C  STATUS  bit0 expired (W1C)
 */
`default_nettype none

module mtimer (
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

    output wire        irq
);
    reg        en, reload_en, ien;
    reg [31:0] reload, count;
    reg        expired;

    assign irq = expired & ien;

    wire [7:0] off = wb_adr[7:0];
    wire access = wb_cyc & wb_stb & ~wb_ack;
    wire tick = en & (count != 32'd0);
    wire fire = en & (count == 32'd0);

    always @(posedge clk) begin
        if (rst) begin
            en <= 1'b0; reload_en <= 1'b0; ien <= 1'b0;
            reload <= 32'd0; count <= 32'd0; expired <= 1'b0;
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
        end else begin
            // counter
            if (tick) begin
                count <= count - 32'd1;
            end else if (fire) begin
                expired <= 1'b1;
                if (reload_en) count <= reload;  // auto-reload
                else           en    <= 1'b0;     // one-shot stops
            end

            wb_ack <= access;
            if (access & wb_we) begin
                case (off)
                    8'h00: begin
                        en        <= wb_dat_w[0];
                        reload_en <= wb_dat_w[1];
                        ien       <= wb_dat_w[2];
                        if (wb_dat_w[0] && !en) count <= reload; // start: load
                    end
                    8'h04: reload <= wb_dat_w;
                    8'h0C: if (wb_dat_w[0]) expired <= 1'b0;      // W1C
                    default: ;
                endcase
            end
            case (off)
                8'h00: wb_dat_r <= {29'd0, ien, reload_en, en};
                8'h04: wb_dat_r <= reload;
                8'h08: wb_dat_r <= count;
                8'h0C: wb_dat_r <= {31'd0, expired};
                default: wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:8], wb_sel, wb_dat_w[31:3], 1'b0};

endmodule

`default_nettype wire
