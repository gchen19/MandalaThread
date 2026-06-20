/*
 * host_port — the core-stub Wishbone master for the QSPI memory subsystem.
 *
 * Stands in for the S-2 CPU until it lands: a byte-serial command port (driven by
 * the testbench over the TT pins) that issues single-word Wishbone reads/writes
 * to the fabric and exposes the read result.
 *
 * Protocol (all strobes sampled in the clk domain, 1-clk pulses):
 *   - To build a transaction the host pushes 8 bytes via the `load` strobe,
 *     each `load` latches `data_in` into the next slot:
 *       byte 0..3 = address  [7:0],[15:8],[23:16],[31:24]
 *       byte 4..7 = wdata    [7:0],[15:8],[23:16],[31:24]
 *     (an internal counter advances per load; `go` resets it for the next txn)
 *   - `go` with `we` launches the Wishbone cycle (we=1 write, we=0 read).
 *   - `busy` is high while the cycle is outstanding; it falls when done.
 *   - After a read, the 32-bit result is held in rdata; the host reads it back
 *     one byte at a time, byte index = `rd_byte_sel[1:0]`, on `dout`.
 */
`default_nettype none

module host_port (
    input  wire        clk,
    input  wire        rst,

    // host-side control (from TT pins)
    input  wire [7:0]  data_in,
    input  wire        load,        // strobe: latch data_in into next slot
    input  wire        go,          // strobe: launch the transaction
    input  wire        we,          // 1 = write, 0 = read (sampled at go)
    input  wire [1:0]  rd_byte_sel, // which byte of rdata to present on dout
    output wire [7:0]  dout,        // selected rdata byte
    output reg         busy,

    // Wishbone master
    output reg  [31:0] m_adr,
    output reg  [31:0] m_dat_w,
    output wire [3:0]  m_sel,
    output reg         m_we,
    output reg         m_stb,
    output reg         m_cyc,
    input  wire [31:0] m_dat_r,
    input  wire        m_ack
);
    assign m_sel = 4'b1111;          // word transfers only (byte-enables: TODO)

    reg [2:0]  slot;                 // 0..7 load index
    reg [31:0] adr_acc, dat_acc;
    reg [31:0] rdata;

    // edge detect on strobes (defensive: treat as level-then-clear pulses)
    reg load_d, go_d;
    wire load_pulse = load & ~load_d;
    wire go_pulse   = go   & ~go_d;

    assign dout = rd_byte_sel == 2'd0 ? rdata[7:0]   :
                  rd_byte_sel == 2'd1 ? rdata[15:8]  :
                  rd_byte_sel == 2'd2 ? rdata[23:16] :
                                        rdata[31:24];

    always @(posedge clk) begin
        if (rst) begin
            slot <= 0; adr_acc <= 0; dat_acc <= 0; rdata <= 0;
            busy <= 0; load_d <= 0; go_d <= 0;
            m_adr <= 0; m_dat_w <= 0; m_we <= 0; m_stb <= 0; m_cyc <= 0;
        end else begin
            load_d <= load;
            go_d   <= go;

            if (load_pulse & ~busy) begin
                case (slot)
                    3'd0: adr_acc[7:0]   <= data_in;
                    3'd1: adr_acc[15:8]  <= data_in;
                    3'd2: adr_acc[23:16] <= data_in;
                    3'd3: adr_acc[31:24] <= data_in;
                    3'd4: dat_acc[7:0]   <= data_in;
                    3'd5: dat_acc[15:8]  <= data_in;
                    3'd6: dat_acc[23:16] <= data_in;
                    3'd7: dat_acc[31:24] <= data_in;
                endcase
                slot <= slot + 3'd1;
            end

            if (go_pulse & ~busy) begin
                m_adr   <= adr_acc;
                m_dat_w <= dat_acc;
                m_we    <= we;
                m_stb   <= 1'b1;
                m_cyc   <= 1'b1;
                busy    <= 1'b1;
                slot    <= 3'd0;       // reset slot for next txn
            end

            if (busy & m_ack) begin
                m_stb <= 1'b0;
                m_cyc <= 1'b0;
                busy  <= 1'b0;
                if (~m_we) rdata <= m_dat_r;
            end
        end
    end

endmodule

`default_nettype wire
