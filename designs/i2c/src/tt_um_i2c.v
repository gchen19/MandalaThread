/*
 * tt_um_i2c — a 7-bit-address I2C block implementing BOTH master and slave
 * roles with TRUE OPEN-DRAIN SDA and SCL on the Tiny Tapeout uio pins.
 * Work order docs/work/03-i2c.md. Single 1x1 tile.
 *
 * OPEN-DRAIN CONTRACT (the point of this order): the RTL NEVER drives a bus
 * line high. Each line is only ever driven low or released:
 *   drive low : uio_oe[line] = 1, uio_out[line] = 0  (actively pull to 0)
 *   release   : uio_oe[line] = 0                      (high-Z; external pull-up = 1)
 * uio_out[1:0] are hardwired 0; the line is steered entirely by uio_oe.
 * The RTL senses the *resolved* bus from uio_in[1:0] (needed for clock-stretch
 * and ACK sensing) — it samples the bus, not its own output.
 *
 *   uio[0] SCL : open-drain clock   uio[1] SDA : open-drain data
 *   uio[2] done (push-pull out)     uio[3] ack (push-pull out)
 *   uio[4] bus_busy (push-pull out) uio[7:5] unused
 *
 *   ui[0] role (1=master,0=slave)  ui[1] start (master strobe)  ui[2] rw (0=wr,1=rd)
 *   tx_byte = ui_in[7:0] latched at start (master) / address-match (slave).
 *   uo_out[7:0] = rx_byte (last received byte).
 *
 * The 7-bit address is a localparam (I2C_ADDR) — no address pins on this tile;
 * the master targets it and the slave answers to it. See info.yaml.
 */
`default_nettype none

module tt_um_i2c (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam [6:0] I2C_ADDR = 7'h42;
    localparam integer DIV = 10;             // clk cycles per quarter-bit (master)

    wire role  = ui_in[0];
    wire start = ui_in[1];
    wire rw_in = ui_in[2];

    // ---- synchronize + edge-detect the resolved bus ----
    reg [1:0] scl_s, sda_s;
    wire scl_in = scl_s[1];
    wire sda_in = sda_s[1];
    reg  scl_prev, sda_prev;
    wire scl_rise =  scl_in & ~scl_prev;
    wire sda_fall = ~sda_in &  sda_prev;
    wire sda_rise =  sda_in & ~sda_prev;
    wire start_cond = sda_fall & scl_in;     // SDA falls while SCL high
    wire stop_cond  = sda_rise & scl_in;     // SDA rises while SCL high

    // ---- shared status / latched bytes ----
    reg [7:0] rx_byte, tx_byte;
    reg       ack_flag, done, bus_busy;

    // ---- master ----
    localparam M_IDLE=0, M_START1=1, M_START2=2, M_BIT=3, M_STOP1=4, M_STOP2=5, M_STOP3=6;
    reg [2:0] m_state;
    reg [1:0] mphase;
    reg [3:0] mbit;
    reg       m_bytesel;                     // 0=addr,1=data
    reg [7:0] m_shift;
    reg       m_rw;
    reg [7:0] m_qcnt;
    reg       m_scl_low, m_sda_low;
    wire q_tick = (m_qcnt == DIV[7:0] - 8'd1);
    wire m_md   = (m_bytesel == 1'b0) || (m_bytesel == 1'b1 && m_rw == 1'b0); // master drives data
    wire m_bit_sda_low = (mbit < 4'd8 && m_md) ? ~m_shift[7] : 1'b0;
    wire m_ack_sample  = (mbit == 4'd8) && (m_bytesel == 1'b0 || (m_bytesel == 1'b1 && m_rw == 1'b0));

    // ---- slave ----
    localparam S_IDLE=0, S_ADDR=1, S_WRITE=2, S_READ=3, S_WAITSTOP=4;
    reg [2:0] s_state;
    reg [3:0] sbit;
    reg [7:0] s_shift;
    reg       s_rw;
    reg       s_sda_low;
    wire s_match = (s_shift[7:1] == I2C_ADDR);
    // SDA the slave drives low for the *upcoming* SCL-high, by phase:
    //   data bits, receiving -> release; transmitting -> drive bit
    //   ack bit  : receiver drives ACK (low) if accepting, transmitter releases
    wire s_drive_low =
        (sbit < 4'd8)
          ? ((s_state == S_READ) ? ~s_shift[7] : 1'b0)
          : ((s_state == S_ADDR)  ? s_match
           : (s_state == S_WRITE) ? 1'b1
           :                        1'b0);

    always @(posedge clk) begin
        if (!rst_n) begin
            scl_s <= 2'b11; sda_s <= 2'b11; scl_prev <= 1'b1; sda_prev <= 1'b1;
            rx_byte <= 8'd0; tx_byte <= 8'd0; ack_flag <= 1'b0; done <= 1'b0; bus_busy <= 1'b0;
            m_state <= M_IDLE; mphase <= 2'd0; mbit <= 4'd0; m_bytesel <= 1'b0;
            m_shift <= 8'd0; m_rw <= 1'b0; m_qcnt <= 8'd0; m_scl_low <= 1'b0; m_sda_low <= 1'b0;
            s_state <= S_IDLE; sbit <= 4'd0; s_shift <= 8'd0; s_rw <= 1'b0; s_sda_low <= 1'b0;
        end else begin
            scl_s <= {scl_s[0], uio_in[0]};
            sda_s <= {sda_s[0], uio_in[1]};
            scl_prev <= scl_in;
            sda_prev <= sda_in;
            m_qcnt <= q_tick ? 8'd0 : m_qcnt + 8'd1;

            if (role) begin
                // ============================ MASTER ============================
                case (m_state)
                    M_IDLE: begin
                        m_scl_low <= 1'b0; m_sda_low <= 1'b0;     // bus released (idle high)
                        if (start) begin
                            m_rw     <= rw_in;
                            tx_byte  <= ui_in;                    // latch byte to write
                            m_shift  <= {I2C_ADDR, rw_in};        // first byte = addr+rw
                            m_bytesel<= 1'b0;
                            mbit     <= 4'd0;
                            mphase   <= 2'd0;
                            m_qcnt   <= 8'd0;
                            done     <= 1'b0;
                            bus_busy <= 1'b1;
                            m_state  <= M_START1;
                        end
                    end
                    M_START1: begin                               // SDA low while SCL high = START
                        m_sda_low <= 1'b1; m_scl_low <= 1'b0;
                        if (q_tick) m_state <= M_START2;
                    end
                    M_START2: begin
                        m_scl_low <= 1'b1;                        // pull SCL low, begin bits
                        if (q_tick) begin m_state <= M_BIT; mphase <= 2'd0; end
                    end
                    M_BIT: begin
                        case (mphase)
                            2'd0: begin                           // SCL low, set SDA for this bit
                                m_scl_low <= 1'b1;
                                m_sda_low <= m_bit_sda_low;
                                if (q_tick) mphase <= 2'd1;
                            end
                            2'd1: begin                           // release SCL; stretch-wait
                                m_scl_low <= 1'b0;
                                if (q_tick && scl_in) mphase <= 2'd2;
                            end
                            2'd2: begin                           // SCL high: sample
                                if (q_tick) begin
                                    if (mbit < 4'd8 && !m_md)
                                        m_shift <= {m_shift[6:0], sda_in};   // read data bit
                                    if (m_ack_sample)
                                        ack_flag <= ~sda_in;                 // ACK = SDA low
                                    mphase <= 2'd3;
                                end
                            end
                            2'd3: begin                           // SCL low; advance
                                m_scl_low <= 1'b1;
                                if (q_tick) begin
                                    if (mbit < 4'd8) begin
                                        if (m_md) m_shift <= {m_shift[6:0], 1'b0};
                                        mbit   <= mbit + 4'd1;
                                        mphase <= 2'd0;
                                    end else begin                // byte complete (after ack bit)
                                        if (m_bytesel == 1'b0) begin
                                            if (ack_flag) begin   // addr ACKed -> data byte
                                                m_bytesel <= 1'b1;
                                                mbit      <= 4'd0;
                                                mphase    <= 2'd0;
                                                m_shift   <= m_rw ? 8'd0 : tx_byte;
                                            end else m_state <= M_STOP1;   // NACK -> abort
                                        end else begin
                                            if (m_rw) rx_byte <= m_shift;  // read: capture
                                            m_state <= M_STOP1;
                                        end
                                    end
                                end
                            end
                        endcase
                    end
                    M_STOP1: begin                                // SCL low, SDA low (prep rise)
                        m_scl_low <= 1'b1; m_sda_low <= 1'b1;
                        if (q_tick) m_state <= M_STOP2;
                    end
                    M_STOP2: begin                                // release SCL; stretch-wait
                        m_scl_low <= 1'b0;
                        if (q_tick && scl_in) m_state <= M_STOP3;
                    end
                    M_STOP3: begin                                // release SDA while SCL high = STOP
                        m_sda_low <= 1'b0;
                        if (q_tick) begin
                            bus_busy <= 1'b0; done <= 1'b1; m_state <= M_IDLE;
                        end
                    end
                    default: m_state <= M_IDLE;
                endcase
            end else begin
                // ============================ SLAVE =============================
                // START/STOP take priority (they only occur on SDA edges @ SCL high)
                if (start_cond) begin
                    s_state <= S_ADDR; sbit <= 4'd0; s_sda_low <= 1'b0;
                    bus_busy <= 1'b1; done <= 1'b0;
                end else if (stop_cond) begin
                    s_state <= S_IDLE; sbit <= 4'd0; s_sda_low <= 1'b0;
                    bus_busy <= 1'b0; done <= 1'b1;
                end else begin
                    // drive SDA for the upcoming SCL-high (changes occur while SCL low)
                    if (!scl_in) s_sda_low <= s_drive_low;

                    if (scl_rise && s_state != S_IDLE && s_state != S_WAITSTOP) begin
                        if (sbit < 4'd8) begin
                            if (s_state != S_READ)
                                s_shift <= {s_shift[6:0], sda_in};  // receive bit
                            else
                                s_shift <= {s_shift[6:0], 1'b0};    // transmit: shift out MSB-first
                            if (sbit == 4'd7 && s_state == S_WRITE)
                                rx_byte <= {s_shift[6:0], sda_in};  // capture written byte
                            sbit <= sbit + 4'd1;
                        end else begin                              // ack clock (sbit==8)
                            case (s_state)
                                S_ADDR: begin
                                    if (s_match) begin
                                        s_rw <= s_shift[0];
                                        if (s_shift[0]) begin       // master reads -> we transmit
                                            s_state <= S_READ;
                                            s_shift <= ui_in;       // latch byte to return
                                            tx_byte <= ui_in;
                                        end else s_state <= S_WRITE;
                                    end else s_state <= S_WAITSTOP; // NACK
                                    ack_flag <= s_match;
                                end
                                S_WRITE: begin                      // ready for next byte
                                    s_shift <= 8'd0;
                                end
                                S_READ: begin
                                    ack_flag <= ~sda_in;            // master's ACK/NACK
                                    s_state  <= S_WAITSTOP;
                                end
                                default: ;
                            endcase
                            sbit <= 4'd0;
                        end
                    end
                end
            end
        end
    end

    // ---- open-drain mux + status outputs ----
    wire scl_low = role ? m_scl_low : 1'b0;          // slave does not stretch here
    wire sda_low = role ? m_sda_low : s_sda_low;

    assign uo_out  = rx_byte;
    assign uio_out = {3'b000, bus_busy, ack_flag, done, 2'b00};
    assign uio_oe  = {3'b000, 1'b1, 1'b1, 1'b1, sda_low, scl_low};

    wire _unused = &{ena, uio_in[7:2], 1'b0};

endmodule

`default_nettype wire
