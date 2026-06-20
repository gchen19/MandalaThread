/*
 * uart_rx — UART receiver, Wishbone slave (SoC Arc S-2).
 *
 * A standard 8N1 receiver: oversamples the serial line, deserializes a byte,
 * sets RX-ready, and raises a PLIC external interrupt so an ISR can drain it.
 * This is the "external (UART) interrupt wakes the handler" gate source.
 *
 * Register map (base 0x1002_0000):
 *   +0x00  DATA    [7:0] received byte; reading clears RX-ready
 *   +0x04  STATUS  bit0 RX-ready (data available)
 *   +0x08  CTRL    bit0 IEN (RX interrupt enable)
 *
 * BAUD_DIV = clk cycles per bit (set small in sim). irq = ready & ien.
 */
`default_nettype none

module uart_rx #(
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

    input  wire        rx,       // serial input line (idle high)
    output wire        irq
);
    localparam [1:0] IDLE = 2'd0, START = 2'd1, DATA = 2'd2, STOP = 2'd3;

    reg [1:0]  state;
    reg [15:0] baud_cnt;
    reg [2:0]  bit_idx;
    reg [7:0]  shifter, rxbyte;
    reg        ready, ien;
    reg        rx_d;

    assign irq = ready & ien;

    wire half  = (baud_cnt == (BAUD_DIV/2));
    wire full  = (baud_cnt == (BAUD_DIV-1));

    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE; baud_cnt <= 0; bit_idx <= 0;
            shifter <= 0; rxbyte <= 0; ready <= 0; rx_d <= 1'b1;
        end else begin
            rx_d <= rx;
            case (state)
                IDLE: begin
                    baud_cnt <= 0; bit_idx <= 0;
                    if (rx_d == 1'b0) state <= START;     // start-bit edge
                end
                START: begin
                    // confirm the start bit at its MIDPOINT (half a bit period),
                    // then realign baud_cnt so each data bit is sampled at its own
                    // midpoint a full bit period later.
                    if (half) begin
                        baud_cnt <= 0;
                        if (rx_d == 1'b0) state <= DATA;  // confirmed start
                        else              state <= IDLE;  // glitch
                    end else baud_cnt <= baud_cnt + 1'b1;
                end
                DATA: begin
                    if (full) begin
                        shifter  <= {rx_d, shifter[7:1]};  // sample at bit midpoint
                        baud_cnt <= 0;
                        if (bit_idx == 3'd7) state <= STOP;
                        else bit_idx <= bit_idx + 1'b1;
                    end else baud_cnt <= baud_cnt + 1'b1;
                end
                STOP: begin
                    if (full) begin
                        baud_cnt <= 0;
                        rxbyte <= shifter;
                        ready  <= 1'b1;
                        state  <= IDLE;
                    end else baud_cnt <= baud_cnt + 1'b1;
                end
                default: state <= IDLE;
            endcase

            // register access (combine carefully with ready clear-on-read)
            wb_ack <= wb_cyc & wb_stb & ~wb_ack;
            if (wb_cyc & wb_stb & ~wb_ack) begin
                if (wb_we) begin
                    case (wb_adr[7:0])
                        8'h08: ien <= wb_dat_w[0];
                        default: ;
                    endcase
                end else begin
                    if (wb_adr[7:0] == 8'h00) ready <= 1'b0;  // read DATA clears
                end
            end
            case (wb_adr[7:0])
                8'h00: wb_dat_r <= {24'd0, rxbyte};
                8'h04: wb_dat_r <= {31'd0, ready};
                8'h08: wb_dat_r <= {31'd0, ien};
                default: wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:8], wb_sel, wb_dat_w[31:1], 1'b0};

endmodule

`default_nettype wire
