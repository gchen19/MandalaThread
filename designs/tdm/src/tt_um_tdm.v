/*
 * tt_um_tdm — a parameterized N-slot TDM serial framer/deframer (clock master)
 * on the Tiny Tapeout tile. Work order docs/work/05-tdm.md. 1x1 tile.
 *
 * SINGLE-CLOCK DESIGN (reuses the 04-i2s clock-gen pattern). BCLK and FSYNC are
 * produced by COUNTER DIVISION of the system clock and emitted as output
 * waveforms, but NO sequential element is clocked by a divided signal: every
 * flop is clocked by `clk` and gated on one-cycle enables (bclk_rise/bclk_fall).
 * No second clock tree, no CTS/CDC. FSYNC is LRCLK generalized — instead of
 * toggling every WIDTH BCLKs (2 slots), it pulses once per frame of
 * NUM_SLOTS*SLOT_WIDTH BCLKs, marking the first bit of slot 0.
 *
 * NUM_SLOTS and SLOT_WIDTH are compile-time parameters (overridable for the
 * area-vs-slots sweep — there is no register bus to change them at runtime).
 * TX muxes NUM_SLOTS per-slot registers onto one serial line (slot 0 first,
 * MSB-first within each slot); RX demuxes the stream back into per-slot regs.
 *
 *   ui_in[7:0]  : slot_val (value to load into TX slot slot_idx)
 *   uio_in[1:0] : slot_idx (TX load target / RX readout select)
 *   uio_in[2]   : load (1-cycle strobe)   uio_in[3] : sd_in (RX serial in)
 *   uo_out[0]=bclk [1]=fsync [2]=sd_out [3]=rx_frame_done [7:4]=rx_slot_val[7:4]
 *   uio_out[7:4]=rx_slot_val[3:0]   (recovered value packed across uo+uio nibbles)
 */
`default_nettype none

module tt_um_tdm #(
    parameter integer NUM_SLOTS  = 4,
    parameter integer SLOT_WIDTH = 8
) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam integer BCLK_DIV   = 4;                    // clk cycles per BCLK period
    localparam integer HALF       = BCLK_DIV / 2;
    localparam integer FRAME_BITS = NUM_SLOTS * SLOT_WIDTH;

    wire [1:0] slot_idx = uio_in[1:0];
    wire       load     = uio_in[2];
    wire       sd_in    = uio_in[3];

    // ---- BCLK generation (counter-divided enable + output waveform) ----
    reg [3:0] hcnt;
    reg       bclk;
    wire half_tick = (hcnt == HALF[3:0] - 4'd1);
    wire bclk_rise = half_tick & ~bclk;
    wire bclk_fall = half_tick &  bclk;

    // ---- frame bit position 0..FRAME_BITS-1 ----
    reg [7:0]  pos;
    wire [7:0] next_pos  = (pos == FRAME_BITS[7:0] - 8'd1) ? 8'd0 : pos + 8'd1;
    // slot index / bit-in-slot for a given position (SLOT_WIDTH is a constant)
    wire [7:0] tx_slot_i = next_pos / SLOT_WIDTH[7:0];
    wire [7:0] tx_bit_i  = next_pos % SLOT_WIDTH[7:0];
    wire [7:0] rx_slot_i = pos / SLOT_WIDTH[7:0];
    wire [7:0] rx_bit_i  = pos % SLOT_WIDTH[7:0];

    // ---- per-slot registers ----
    reg [SLOT_WIDTH-1:0] tx_slot [0:NUM_SLOTS-1];
    reg [SLOT_WIDTH-1:0] rx_slot [0:NUM_SLOTS-1];

    reg       fsync, sd_out, rx_frame_done;
    integer   k;

    always @(posedge clk) begin
        if (!rst_n) begin
            hcnt <= 4'd0; bclk <= 1'b0; pos <= 8'd0;
            fsync <= 1'b0; sd_out <= 1'b0; rx_frame_done <= 1'b0;
            for (k = 0; k < NUM_SLOTS; k = k + 1) begin
                tx_slot[k] <= {SLOT_WIDTH{1'b0}};
                rx_slot[k] <= {SLOT_WIDTH{1'b0}};
            end
        end else begin
            rx_frame_done <= 1'b0;                         // default: 1-cycle pulse

            // BCLK divider
            if (half_tick) begin hcnt <= 4'd0; bclk <= ~bclk; end
            else           hcnt <= hcnt + 4'd1;

            // TX slot load (host write)
            if (load) tx_slot[slot_idx] <= ui_in[SLOT_WIDTH-1:0];

            // ---- TX: serialize MSB-first, slot 0 -> NUM_SLOTS-1 ----
            if (bclk_fall) begin
                sd_out <= tx_slot[tx_slot_i[$clog2(NUM_SLOTS)-1:0]]
                                 [SLOT_WIDTH-1 - tx_bit_i[$clog2(SLOT_WIDTH)-1:0]];
                fsync  <= (next_pos == 8'd0);             // pulse at slot 0 bit 0
                pos    <= next_pos;
            end

            // ---- RX: demux MSB-first into per-slot registers ----
            if (bclk_rise) begin
                rx_slot[rx_slot_i[$clog2(NUM_SLOTS)-1:0]]
                       [SLOT_WIDTH-1 - rx_bit_i[$clog2(SLOT_WIDTH)-1:0]] <= sd_in;
                if (pos == FRAME_BITS[7:0] - 8'd1) rx_frame_done <= 1'b1;
            end
        end
    end

    wire [SLOT_WIDTH-1:0] rx_sel = rx_slot[slot_idx];

    assign uo_out  = {rx_sel[7:4], rx_frame_done, sd_out, fsync, bclk};
    assign uio_out = {rx_sel[3:0], 4'b0000};              // [7:4]=rx_slot_val[3:0]
    assign uio_oe  = 8'b1111_0000;                        // uio[7:4] out, uio[3:0] in

    wire _unused = &{ena, uio_in[7:4], 1'b0};

endmodule

`default_nettype wire
