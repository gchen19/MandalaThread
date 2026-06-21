/*
 * qspi_flash_ctrl — Wishbone slave fronting an external SPI/QSPI NOR flash part.
 *
 * Read-only (code memory). Single-lane (SPI-mode) FAST READ engine, MSB-first,
 * mode-0. Uses opcode 0x0B (FAST READ) with READ_DUMMY dummy SCLK cycles between
 * the 24-bit address and the returned data — exercising the dummy-cycle path
 * that a plain 0x03 read does not. One Wishbone read returns one 32-bit word.
 *
 *   READ : opcode 0x0B, 24-bit addr, READ_DUMMY dummy cycles, recv 32 bits.
 *
 * Writes are ignored (flash is programmed out-of-band); a write access still
 * ACKs so the bus never hangs, but performs no flash operation.
 *
 * MUTANT_QSPI_TIMING (compile-time `define): drops the dummy cycles (READ_DUMMY
 * forced to 0) so data is sampled one byte early → the model's data lands
 * misaligned / the model never reaches its data phase → checked mismatch/timeout,
 * not a hang.
 */
`default_nettype none

module qspi_flash_ctrl #(
    parameter [7:0]   CMD_FAST_READ = 8'h0B,
    parameter integer READ_DUMMY    = 8
) (
    input  wire        clk,
    input  wire        rst,

    // Wishbone slave
    input  wire [31:0] wb_adr,
    input  wire [31:0] wb_dat_w,
    input  wire [3:0]  wb_sel,
    input  wire        wb_we,
    input  wire        wb_stb,
    input  wire        wb_cyc,
    output reg  [31:0] wb_dat_r,
    output reg         wb_ack,

    // QSPI pins to the external part
    output reg         sclk,
    output reg         cs_n,
    output reg         mosi,
    output reg         mosi_oe,
    input  wire        miso
);

`ifdef MUTANT_QSPI_TIMING
    localparam integer DUMMY = 0;            // BUG: skip dummy cycles
`else
    localparam integer DUMMY = READ_DUMMY;
`endif

    localparam ST_IDLE = 3'd0, ST_CMD = 3'd1, ST_ADDR = 3'd2,
               ST_DUMMY = 3'd3, ST_DATA = 3'd4, ST_DONE = 3'd5;

    reg [2:0]  state;
    reg [5:0]  bitcnt;
    reg        we_r;
    reg [7:0]  cmd_sr;
    reg [23:0] addr_sr;
    reg [31:0] rx_acc;
    reg        phase;

    always @(posedge clk) begin
        if (rst) begin
            state <= ST_IDLE; bitcnt <= 0; we_r <= 0;
            cmd_sr <= 0; addr_sr <= 0; rx_acc <= 0; phase <= 0;
            sclk <= 0; cs_n <= 1; mosi <= 0; mosi_oe <= 0;
            wb_ack <= 0; wb_dat_r <= 0;
        end else begin
            wb_ack <= 1'b0;
            case (state)
                ST_IDLE: begin
                    sclk <= 0; cs_n <= 1; mosi_oe <= 0; phase <= 0;
                    if (wb_cyc & wb_stb & ~wb_ack) begin
                        we_r <= wb_we;
                        if (wb_we) begin
                            // flash is read-only: ACK the write, do nothing.
                            wb_ack   <= 1'b1;
                            wb_dat_r <= 32'd0;
                        end else begin
                            cmd_sr  <= CMD_FAST_READ;
                            addr_sr <= wb_adr[23:0];
                            bitcnt  <= 6'd0;
                            cs_n    <= 1'b0;
                            mosi_oe <= 1'b1;
                            sclk    <= 1'b0;
                            mosi    <= CMD_FAST_READ[7];
                            state   <= ST_CMD;
                        end
                    end
                end

                ST_CMD, ST_ADDR, ST_DUMMY, ST_DATA: begin
                    if (phase == 1'b0) begin
                        sclk  <= 1'b1;
                        phase <= 1'b1;
                    end else begin
                        sclk  <= 1'b0;
                        phase <= 1'b0;
                        case (state)
                            ST_CMD: begin
                                cmd_sr <= {cmd_sr[6:0], 1'b0};
                                if (bitcnt == 6'd7) begin
                                    bitcnt  <= 6'd0;
                                    state   <= ST_ADDR;
                                    mosi    <= addr_sr[23];
                                    addr_sr <= {addr_sr[22:0], 1'b0};
                                end else begin
                                    bitcnt <= bitcnt + 6'd1;
                                    mosi   <= cmd_sr[6];
                                end
                            end
                            ST_ADDR: begin
                                if (bitcnt == 6'd23) begin
                                    bitcnt  <= 6'd0;
                                    mosi_oe <= 1'b0;       // turn bus around
                                    if (DUMMY != 0) state <= ST_DUMMY;
                                    else            state <= ST_DATA;
                                end else begin
                                    bitcnt  <= bitcnt + 6'd1;
                                    mosi    <= addr_sr[23];
                                    addr_sr <= {addr_sr[22:0], 1'b0};
                                end
                            end
                            ST_DUMMY: begin
                                if (bitcnt == DUMMY[5:0] - 6'd1) begin
                                    bitcnt <= 6'd0;
                                    state  <= ST_DATA;
                                end else begin
                                    bitcnt <= bitcnt + 6'd1;
                                end
                            end
                            ST_DATA: begin
                                rx_acc <= {rx_acc[30:0], miso};
                                if (bitcnt == 6'd31) begin
                                    bitcnt <= 6'd0;
                                    state  <= ST_DONE;
                                end else begin
                                    bitcnt <= bitcnt + 6'd1;
                                end
                            end
                            default: ;
                        endcase
                    end
                end

                ST_DONE: begin
                    cs_n     <= 1'b1;
                    sclk     <= 1'b0;
                    mosi_oe  <= 1'b0;
                    wb_dat_r <= rx_acc;
                    wb_ack   <= 1'b1;
                    state    <= ST_IDLE;
                end
                default: state <= ST_IDLE;
            endcase
        end
    end

    wire _unused = &{wb_sel, wb_dat_w, wb_adr[31:24], 1'b0};

endmodule

`default_nettype wire
