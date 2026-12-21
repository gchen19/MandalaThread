/*
 * uart_tx — UART transmitter, Wishbone slave (SoC Arc S-3).
 *
 * A standard 8N1 transmitter so the booted application can print a banner. The
 * banner-at-the-expected-cycle is the S-3 clean oracle: the testbench decodes the
 * serial line and checks the bytes appear at/after the expected boot cycle.
 *
 * Register map (base 0x1002_0000):
 *   +0x00  DATA    write a byte -> queued/transmitted; read low8 = last byte
 *   +0x04  STATUS  bit0 BUSY (transmitter active), bit1 = TX-done pulse-sticky
 *
 * BAUD_DIV = clk cycles per bit (set small in sim). Writing DATA while not BUSY
 * starts a frame: start bit (0), 8 data bits LSB-first, stop bit (1). tx idles
 * high.
 *
 * Provenance: original to MandalaThread; the 8N1 framing mirrors the receiver in
 * designs/rv32_core/src/uart_rx.v.
 */
`default_nettype none

module uart_tx #(
    parameter integer BAUD_DIV = 16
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

    output reg         tx        // serial output line (idle high)
);
    localparam [1:0] IDLE = 2'd0, START = 2'd1, DATA = 2'd2, STOP = 2'd3;

    reg [1:0]  state;
    reg [15:0] baud_cnt;
    reg [2:0]  bit_idx;
    reg [7:0]  shifter, lastbyte;
    reg        start_req;
    reg [7:0]  start_byte;

    wire busy = (state != IDLE) | start_req;
    wire full = (baud_cnt == (BAUD_DIV-1));
    wire access = wb_cyc & wb_stb & ~wb_ack;

    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE; baud_cnt <= 0; bit_idx <= 0;
            shifter <= 0; lastbyte <= 0; tx <= 1'b1;
            start_req <= 1'b0; start_byte <= 0;
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
        end else begin
            // ---- transmitter FSM ----
            case (state)
                IDLE: begin
                    tx <= 1'b1; baud_cnt <= 0; bit_idx <= 0;
                    if (start_req) begin
                        shifter   <= start_byte;
                        lastbyte  <= start_byte;
                        start_req <= 1'b0;
                        tx        <= 1'b0;       // start bit
                        state     <= START;
                    end
                end
                START: begin
                    if (full) begin baud_cnt <= 0; state <= DATA; tx <= shifter[0]; end
                    else baud_cnt <= baud_cnt + 1'b1;
                end
                DATA: begin
                    if (full) begin
                        baud_cnt <= 0;
                        shifter  <= {1'b0, shifter[7:1]};
                        if (bit_idx == 3'd7) begin state <= STOP; tx <= 1'b1; end
                        else begin bit_idx <= bit_idx + 1'b1; tx <= shifter[1]; end
                    end else baud_cnt <= baud_cnt + 1'b1;
                end
                STOP: begin
                    if (full) begin baud_cnt <= 0; tx <= 1'b1; state <= IDLE; end
                    else baud_cnt <= baud_cnt + 1'b1;
                end
                default: state <= IDLE;
            endcase

            // ---- register access ----
            wb_ack <= access;
            if (access & wb_we) begin
                if (wb_adr[7:0] == 8'h00 && !busy) begin
                    start_byte <= wb_dat_w[7:0];
                    start_req  <= 1'b1;
                end
            end
            case (wb_adr[7:0])
                8'h00: wb_dat_r <= {24'd0, lastbyte};
                8'h04: wb_dat_r <= {30'd0, 1'b0, busy};
                default: wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:8], wb_sel, wb_dat_w[31:8], 1'b0};

endmodule

`default_nettype wire
