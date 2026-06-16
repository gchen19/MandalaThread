/*
 * tt_um_spi — a runtime-configurable 8-bit SPI block supporting BOTH roles
 * (master and slave), MSB-first, all four CPOL/CPHA modes. Work order
 * docs/work/02-spi.md. Single 1x1 Tiny Tapeout tile.
 *
 *   ui_in[0]   : role  (0 = master, 1 = slave)
 *   ui_in[1]   : cpol
 *   ui_in[2]   : cpha
 *   ui_in[3]   : start (master: pulse to begin a transfer; ignored in slave)
 *   ui_in[7:0] : tx_byte — the full ui_in byte is LATCHED as the byte to send,
 *                at the START pulse (master) or at CS-assert (slave). Its low
 *                bits therefore carry the role/cpol/cpha/start config; that is
 *                intentional (pin-limited tile) and the testbench accounts for it.
 *   uo_out[7:0]: rx_byte — last received byte (stable after `done`).
 *
 * uio pins (direction flips with role — the dynamic-uio_oe capability under test):
 *   uio[0] SCLK : master drives, slave reads (external clock domain)
 *   uio[1] MOSI : master drives, slave reads
 *   uio[2] MISO : master reads, slave drives — but ONLY while CS is asserted
 *   uio[3] CS   : master drives (active-low), slave reads
 *   uio[4] done : transfer-complete strobe (always an output, 1-clk pulse)
 *
 * The slave runs entirely in the `clk` domain: SCLK/MOSI/CS are 2-FF
 * synchronized and SCLK edges are detected, so there is no second clock for STA.
 */
`default_nettype none

module tt_um_spi (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

    localparam integer SCLK_DIV = 8;         // master SCLK half-period in clk cycles
    localparam M_IDLE = 1'b0, M_ACTIVE = 1'b1;

    wire role = ui_in[0];

    // ---- input synchronizers (2-FF) for the slave's external bus ----------
    reg [1:0] s_sclk, s_mosi, s_miso, s_cs;
    wire sclk_ext = s_sclk[1];
    wire mosi_ext = s_mosi[1];
    wire miso_ext = s_miso[1];
    wire cs_ext   = s_cs[1];

    // ---- latched config + shared datapath ---------------------------------
    reg        cpol_r, cpha_r;
    reg  [7:0] shifter;                      // TX shift register (MSB = shifter[7])
    reg  [7:0] rx_shift, rx_byte;
    reg  [3:0] sample_count;                 // 0..8
    reg        first_shift;                  // CPHA=1: skip the first shift edge
    reg        done;

    // ---- master clock/CS generation ---------------------------------------
    reg        m_state;
    reg        cs_reg, sclk_reg;
    reg  [3:0] div_cnt;
    reg  [4:0] toggle_count;                 // 0..16

    // ---- edge detection on the active SCLK source --------------------------
    wire sclk_i    = role ? sclk_ext : sclk_reg;
    reg  sclk_prev, cs_prev;
    wire rising    =  sclk_i & ~sclk_prev;
    wire falling   = ~sclk_i &  sclk_prev;

    wire sample_on_rising = (cpol_r == cpha_r);
    wire cs_active = role ? ~cs_ext : ~cs_reg;
    wire active    = role ? cs_active : (m_state == M_ACTIVE);
    wire in_bit    = role ? mosi_ext : miso_ext;

    wire sample_edge = active & ((rising & sample_on_rising) | (falling & ~sample_on_rising));
    wire shift_edge  = active & ((rising & ~sample_on_rising) | (falling & sample_on_rising));

    always @(posedge clk) begin
        if (!rst_n) begin
            s_sclk <= 2'b00; s_mosi <= 2'b00; s_miso <= 2'b00; s_cs <= 2'b11;
            cpol_r <= 1'b0; cpha_r <= 1'b0;
            shifter <= 8'd0; rx_shift <= 8'd0; rx_byte <= 8'd0;
            sample_count <= 4'd0; first_shift <= 1'b0; done <= 1'b0;
            m_state <= M_IDLE; cs_reg <= 1'b1; sclk_reg <= 1'b0;
            div_cnt <= 4'd0; toggle_count <= 5'd0;
            sclk_prev <= 1'b0; cs_prev <= 1'b1;
        end else begin
            done <= 1'b0;                    // default: 1-clk strobe

            // synchronizers + edge memories
            s_sclk <= {s_sclk[0], uio_in[0]};
            s_mosi <= {s_mosi[0], uio_in[1]};
            s_miso <= {s_miso[0], uio_in[2]};
            s_cs   <= {s_cs[0],   uio_in[3]};
            sclk_prev <= sclk_i;
            cs_prev   <= cs_ext;

            // ---- master clock / CS framing ----
            case (m_state)
                M_IDLE: begin
                    if (!role && ui_in[3]) begin            // master start strobe
                        cpol_r       <= ui_in[1];
                        cpha_r       <= ui_in[2];
                        shifter      <= ui_in[7:0];          // latch tx_byte
                        rx_shift     <= 8'd0;
                        first_shift  <= ui_in[2];            // CPHA=1 → skip first shift
                        sample_count <= 4'd0;
                        cs_reg       <= 1'b0;                // assert CS
                        sclk_reg     <= ui_in[1];            // idle = CPOL
                        div_cnt      <= 4'd0;
                        toggle_count <= 5'd0;
                        m_state      <= M_ACTIVE;
                    end else begin
                        cs_reg   <= 1'b1;                    // deasserted
                        sclk_reg <= ui_in[1];                // hold idle = current CPOL
                    end                                      // (no glitch when CS asserts)
                end
                M_ACTIVE: begin
                    if (div_cnt == SCLK_DIV[3:0] - 4'd1) begin
                        div_cnt <= 4'd0;
                        if (toggle_count < 5'd16) begin
                            sclk_reg     <= ~sclk_reg;
                            toggle_count <= toggle_count + 5'd1;
                        end
                    end else begin
                        div_cnt <= div_cnt + 4'd1;
                    end
                end
            endcase

            // ---- slave: latch config + tx_byte on CS assert (falling CS) ----
            if (role && cs_prev && ~cs_ext) begin
                cpol_r       <= ui_in[1];
                cpha_r       <= ui_in[2];
                shifter      <= ui_in[7:0];
                rx_shift     <= 8'd0;
                first_shift  <= ui_in[2];
                sample_count <= 4'd0;
            end

            // ---- shared sample / shift on detected SCLK edges ----
            if (active) begin
                if (sample_edge && (sample_count < 4'd8)) begin
                    rx_shift     <= {rx_shift[6:0], in_bit};
                    sample_count <= sample_count + 4'd1;
                    if (sample_count == 4'd7) begin          // 8th (last) bit
                        rx_byte <= {rx_shift[6:0], in_bit};
                        done    <= 1'b1;
                        if (!role) begin                     // master: end the frame
                            cs_reg   <= 1'b1;
                            sclk_reg <= cpol_r;              // restore idle level
                            m_state  <= M_IDLE;
                        end
                    end
                end
                if (shift_edge) begin
                    if (first_shift) first_shift <= 1'b0;    // CPHA=1: hold MSB present
                    else             shifter     <= {shifter[6:0], 1'b0};
                end
            end
        end
    end

    // ---- output muxing (role-dependent; uio_oe is the capability under test) ----
    assign uo_out  = rx_byte;

    // master: [4]=done [3]=CS [1]=MOSI [0]=SCLK ;  slave: [4]=done [2]=MISO
    assign uio_out = role ? {3'b000, done, 1'b0,   shifter[7], 2'b00}
                          : {3'b000, done, cs_reg, 1'b0, shifter[7], sclk_reg};

    // master: drive SCLK/MOSI/CS/done, read MISO.  slave: drive done always,
    // drive MISO only while CS is asserted, read SCLK/MOSI/CS.
    assign uio_oe  = role ? {3'b000, 1'b1, 1'b0, cs_active, 2'b00}
                          : 8'b0001_1011;

    wire _unused = &{ena, uio_in[7:4], 1'b0};

endmodule

`default_nettype wire
