/*
 * tt_um_uart — a configurable-baud 8N1 UART (independent TX + RX) on the Tiny
 * Tapeout tile interface (work order docs/work/01-uart.md). Fully digital.
 *
 *   ui_in [7:0] : tx_data — byte loaded into TX when tx_start strobes
 *   uio_in[0]   : tx_start — 1-cycle pulse begins a TX frame
 *   uio_in[1]   : uart_rx  — serial RX input (wire externally to uart_tx for loopback)
 *   uo_out[0]   : uart_tx  — serial TX output (idle high)
 *   uo_out[1]   : rx_valid — 1-cycle pulse when a byte has been received
 *   uo_out[2]   : frame_err— high when the last RX frame had a bad stop bit
 *   uo_out[7:3] : rx_data[4:0]   — low 5 bits of the last received byte
 *   uio_out[2]  : tx_busy  — high while a TX frame is in flight
 *   uio_out[5:3]: rx_data[7:5]   — high 3 bits of the last received byte
 *
 * Baud: BAUD_DIV divides the 50 MHz (CLOCK_PERIOD 20 ns) clk to a 16x oversample
 * tick. BAUD_DIV = 50_000_000 / (115200*16) ~= 27 -> ~115740 baud 8N1 (≈115200).
 * RX recovers bytes with 16x oversampling: start-bit (falling) detection, mid-bit
 * sampling at 8 ticks, then every 16 ticks for 8 data bits LSB-first, stop check.
 */
`default_nettype none

module tt_um_uart (
    input  wire [7:0] ui_in,    // dedicated inputs:  tx_data
    output wire [7:0] uo_out,   // dedicated outputs: {rx_data[4:0], frame_err, rx_valid, uart_tx}
    input  wire [7:0] uio_in,   // bidirectional in:  [0]=tx_start, [1]=uart_rx
    output wire [7:0] uio_out,  // bidirectional out: {-, rx_data[7:5], tx_busy, -, -}
    output wire [7:0] uio_oe,   // bidirectional oe:  per-bit (1=output)
    input  wire       ena,      // design selected (unused)
    input  wire       clk,      // clock (50 MHz)
    input  wire       rst_n     // active-low reset
);

    // BAUD_DIV = 50_000_000 / (115200 * 16) ≈ 27 clk per 16x-oversample tick,
    // i.e. 16*27 = 432 clk per bit -> ~115740 baud (≈ 115200 8N1). Compile-time.
    localparam integer BAUD_DIV = 27;

    // ------------------------------------------------------------------ //
    // 16x oversample tick: one-clk pulse every BAUD_DIV clocks.
    // ------------------------------------------------------------------ //
    reg  [4:0] os_div;                       // counts 0..BAUD_DIV-1 (27 fits in 5 bits)
    wire       os_tick = (os_div == BAUD_DIV[4:0] - 5'd1);
    always @(posedge clk) begin
        if (!rst_n)        os_div <= 5'd0;
        else if (os_tick)  os_div <= 5'd0;
        else               os_div <= os_div + 5'd1;
    end

    // ------------------------------------------------------------------ //
    // Transmitter: shift a 10-bit frame {stop=1, data[7:0], start=0} LSB-first.
    // ------------------------------------------------------------------ //
    localparam TX_IDLE = 1'b0, TX_RUN = 1'b1;
    reg        tx_state;
    reg  [9:0] tx_frame;                     // bit0 sent first
    reg  [3:0] tx_os;                        // oversample phase within current bit
    reg  [3:0] tx_cnt;                       // index of bit currently driven (0..9)

    wire tx_busy = (tx_state == TX_RUN);
    wire uart_tx = (tx_state == TX_RUN) ? tx_frame[0] : 1'b1;   // idle high

    always @(posedge clk) begin
        if (!rst_n) begin
            tx_state <= TX_IDLE;
            tx_frame <= 10'h3FF;
            tx_os    <= 4'd0;
            tx_cnt   <= 4'd0;
        end else begin
            case (tx_state)
                TX_IDLE: begin
                    if (uio_in[0]) begin                 // tx_start strobe
                        tx_frame <= {1'b1, ui_in, 1'b0}; // stop, data, start
                        tx_os    <= 4'd0;
                        tx_cnt   <= 4'd0;
                        tx_state <= TX_RUN;
                    end
                end
                TX_RUN: begin
                    if (os_tick) begin
                        if (tx_os == 4'd15) begin        // one bit period elapsed
                            tx_os <= 4'd0;
                            if (tx_cnt == 4'd9) begin     // all 10 bits driven full-period
                                tx_state <= TX_IDLE;
                            end else begin
                                tx_cnt   <= tx_cnt + 4'd1;
                                tx_frame <= {1'b1, tx_frame[9:1]}; // shift, fill idle
                            end
                        end else begin
                            tx_os <= tx_os + 4'd1;
                        end
                    end
                end
            endcase
        end
    end

    // ------------------------------------------------------------------ //
    // Receiver: double-FF synchronizer + 16x-oversampling recovery FSM.
    // ------------------------------------------------------------------ //
    reg rx_meta, rx_sync;
    always @(posedge clk) begin
        if (!rst_n) {rx_sync, rx_meta} <= 2'b11;          // idle high
        else        {rx_sync, rx_meta} <= {rx_meta, uio_in[1]};
    end

    localparam [1:0] RX_IDLE = 2'd0, RX_START = 2'd1, RX_DATA = 2'd2, RX_STOP = 2'd3;
    reg [1:0] rx_state;
    reg [3:0] rx_os;                         // oversample phase within current bit
    reg [2:0] rx_bit;                        // data-bit index 0..7
    reg [7:0] rx_shift;
    reg [7:0] rx_data;
    reg       rx_valid;
    reg       frame_err;

    always @(posedge clk) begin
        rx_valid <= 1'b0;                    // default: 1-clk pulse only at frame end
        if (!rst_n) begin
            rx_state  <= RX_IDLE;
            rx_os     <= 4'd0;
            rx_bit    <= 3'd0;
            rx_shift  <= 8'd0;
            rx_data   <= 8'd0;
            frame_err <= 1'b0;
        end else begin
            case (rx_state)
                RX_IDLE: begin
                    if (os_tick && (rx_sync == 1'b0)) begin // start bit seen
                        rx_state <= RX_START;
                        rx_os    <= 4'd0;
                    end
                end
                RX_START: begin
                    if (os_tick) begin
                        if (rx_os == 4'd7) begin            // mid of start bit
                            if (rx_sync == 1'b0) begin       // genuine start
                                rx_state <= RX_DATA;
                                rx_os    <= 4'd0;
                                rx_bit   <= 3'd0;
                            end else begin
                                rx_state <= RX_IDLE;         // glitch — abort
                            end
                        end else begin
                            rx_os <= rx_os + 4'd1;
                        end
                    end
                end
                RX_DATA: begin
                    if (os_tick) begin
                        if (rx_os == 4'd15) begin            // mid of each data bit
                            rx_shift <= {rx_sync, rx_shift[7:1]}; // LSB-first
                            rx_os    <= 4'd0;
                            if (rx_bit == 3'd7) rx_state <= RX_STOP;
                            else                rx_bit   <= rx_bit + 3'd1;
                        end else begin
                            rx_os <= rx_os + 4'd1;
                        end
                    end
                end
                RX_STOP: begin
                    if (os_tick) begin
                        if (rx_os == 4'd15) begin            // mid of stop bit
                            rx_data   <= rx_shift;
                            frame_err <= ~rx_sync;           // stop must be high
                            rx_valid  <= 1'b1;               // byte ready (1-clk pulse)
                            rx_state  <= RX_IDLE;
                        end else begin
                            rx_os <= rx_os + 4'd1;
                        end
                    end
                end
            endcase
        end
    end

    // ------------------------------------------------------------------ //
    // Output packing (see header / info.yaml).
    // ------------------------------------------------------------------ //
    assign uo_out  = {rx_data[4:0], frame_err, rx_valid, uart_tx};
    assign uio_out = {2'b00, rx_data[7:5], tx_busy, 2'b00};
    assign uio_oe  = 8'b0011_1100;           // [5:3]=rx_data[7:5], [2]=tx_busy are outputs

    // Tie off genuinely unused inputs.
    wire _unused = &{ena, uio_in[7:2], 1'b0};

endmodule

`default_nettype wire
