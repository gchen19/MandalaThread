/*
 * tt_um_i2s — a Philips-standard I2S transmitter + receiver (clock master) on
 * the Tiny Tapeout tile interface. Work order docs/work/04-i2s.md. 1x1 tile.
 *
 * SINGLE-CLOCK DESIGN. BCLK and LRCLK are produced by COUNTER DIVISION of the
 * 50 MHz system clock and are emitted as *output waveforms*, but NO sequential
 * element is clocked by a divided signal. Every flop is clocked by `clk` and
 * gated on one-cycle enables (`bclk_rise` / `bclk_fall`). This keeps the design
 * in a single clock domain (clk) — synthesis/STA friendly, no second clock
 * tree, no CDC — while still driving BCLK/LRCLK pins. This block is the I2S
 * clock master (it generates BCLK and LRCLK); slave mode is future work.
 *
 * Philips I2S framing: data is MSB-first and delayed ONE BCLK after the WS
 * (LRCLK) edge; WS low = left channel, WS high = right channel.
 *   LRCLK = BCLK / (2*WIDTH);  BCLK = clk / BCLK_DIV.
 *
 * Demo load scheme: a full WIDTH-bit sample is wider than ui_in, so an 8-bit
 * demo sample on ui_in is zero-extended (left-justified) into the WIDTH-bit
 * slot: sample[WIDTH-1:WIDTH-8] = ui_in, low bits 0.
 *
 *   ui_in[7:0] : sample_in (8-bit demo), latched on `load`
 *   uio_in[0]  : load (1-cycle strobe)   uio_in[1] : chan_sel (0=L,1=R)
 *   uio_in[2]  : sd_in (RX serial in; wire to sd_out for loopback)
 *   uo_out[0]=bclk uo[1]=lrclk uo[2]=sd_out uo[3]=rx_valid uo[4]=rx_chan
 *   uo_out[7:5]=rx_data[10:8]   uio_out[7:3]=rx_data[15:11]  (top 8 recovered bits)
 */
`default_nettype none

module tt_um_i2s (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam integer WIDTH    = 16;            // sample width (24 as a config)
    localparam integer BCLK_DIV = 4;             // clk cycles per BCLK period
    localparam integer HALF     = BCLK_DIV / 2;  // clk cycles per BCLK half-period
    localparam integer FRAME    = 2 * WIDTH;     // BCLK periods per LRCLK period

    // ---- BCLK generation: divided counter, emitted as a waveform ----
    reg [3:0] hcnt;
    reg       bclk;
    wire half_tick = (hcnt == HALF[3:0] - 4'd1);
    wire bclk_rise = half_tick & ~bclk;          // one-cycle enable: BCLK going high
    wire bclk_fall = half_tick &  bclk;          // one-cycle enable: BCLK going low

    // ---- frame position (BCLK period index within the LRCLK frame) ----
    reg [4:0] pos;                               // 0..FRAME-1
    reg       lrclk;

    // ---- TX ----
    reg [WIDTH-1:0] left_word, right_word;       // L/R holding registers
    reg [WIDTH-1:0] tx_shift;
    reg             sd_out;

    // ---- RX ----
    reg [WIDTH-1:0] rx_shift, rx_data;
    reg [4:0]       rx_cnt;
    reg             rx_cur_chan, rx_chan, rx_valid;

    wire        sd_in    = uio_in[2];
    wire [4:0]  next_pos = (pos == FRAME[4:0] - 5'd1) ? 5'd0 : pos + 5'd1;
    wire        ws_edge  = (next_pos == 5'd0) || (next_pos == WIDTH[4:0]);
    wire        next_ch  = (next_pos >= WIDTH[4:0]);
    wire [WIDTH-1:0] load_word = {ui_in, {(WIDTH-8){1'b0}}};   // zero-extended demo sample

    always @(posedge clk) begin
        if (!rst_n) begin
            hcnt <= 4'd0; bclk <= 1'b0; pos <= 5'd0; lrclk <= 1'b0;
            left_word <= {WIDTH{1'b0}}; right_word <= {WIDTH{1'b0}};
            tx_shift <= {WIDTH{1'b0}}; sd_out <= 1'b0;
            rx_shift <= {WIDTH{1'b0}}; rx_data <= {WIDTH{1'b0}};
            rx_cnt <= 5'd0; rx_cur_chan <= 1'b0; rx_chan <= 1'b0; rx_valid <= 1'b0;
        end else begin
            rx_valid <= 1'b0;                    // default: 1-cycle pulse

            // BCLK divider
            if (half_tick) begin hcnt <= 4'd0; bclk <= ~bclk; end
            else           hcnt <= hcnt + 4'd1;

            // host loads of the L/R holding registers
            if (uio_in[0]) begin                 // load strobe
                if (uio_in[1]) right_word <= load_word;
                else           left_word  <= load_word;
            end

            // ---- TX: shift MSB-first, one-BCLK delay after WS edge ----
            if (bclk_fall) begin
                if (ws_edge) tx_shift <= next_ch ? right_word : left_word;
                else         tx_shift <= {tx_shift[WIDTH-2:0], 1'b0};
                sd_out <= tx_shift[WIDTH-1];     // (old shift MSB) => 1-BCLK delay
                lrclk  <= next_ch;
                pos    <= next_pos;
            end

            // ---- RX: sample MSB-first on the rising edge, matching delay ----
            if (bclk_rise) begin
                rx_shift <= {rx_shift[WIDTH-2:0], sd_in};
                if (pos == 5'd1 || pos == WIDTH[4:0] + 5'd1) begin
                    rx_cnt      <= 5'd1;                       // MSB of a new word
                    rx_cur_chan <= (pos != 5'd1);             // pos==1 => left
                end else begin
                    rx_cnt <= rx_cnt + 5'd1;
                    if (rx_cnt == WIDTH[4:0] - 5'd1) begin     // WIDTH bits collected
                        rx_data  <= {rx_shift[WIDTH-2:0], sd_in};
                        rx_chan  <= rx_cur_chan;
                        rx_valid <= 1'b1;
                        rx_cnt   <= 5'd0;
                    end
                end
            end
        end
    end

    assign uo_out  = {rx_data[10:8], rx_chan, rx_valid, sd_out, lrclk, bclk};
    assign uio_out = {rx_data[WIDTH-1:WIDTH-5], 3'b000};       // [7:3]=rx_data top 5 bits
    assign uio_oe  = 8'b1111_1000;                            // uio[7:3] out, uio[2:0] in

    wire _unused = &{ena, uio_in[7:3], 1'b0};

endmodule

`default_nettype wire
