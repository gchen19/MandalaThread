/*
 * qspi_psram_ctrl — Wishbone slave fronting an external QSPI PSRAM part.
 *
 * Single-lane (SPI-mode) command engine, MSB-first, mode-0 (CPOL=0/CPHA=0):
 * data on MOSI changes after the SCLK falling edge and is sampled by the part on
 * the rising edge; the part presents read data which we sample on the falling
 * edge. One Wishbone access transfers one 32-bit word at byte address adr[23:0]
 * (word-granular; sel/byte-enables documented as TODO — full word only for now).
 *
 *   WRITE: send opcode 0x02, 24-bit address, 32-bit data.        (no dummy)
 *   READ : send opcode 0x03, 24-bit address, DUMMY dummy cycles, recv 32 bits.
 *
 * The dummy-cycle count for the slow read opcode 0x03 is 0 on a real part, but
 * the behavioral model and controller agree on a parameter so the timing bug
 * mutant can perturb it. Quad-lane (0xEB) is deferred (single/dual first, D-014).
 *
 * MUTANT_QSPI_TIMING (compile-time `define): emit the WRONG read opcode (0xBB
 * instead of 0x03) so the part returns garbage / never drives → the read is
 * caught as a checked mismatch (and the model's timeout guards against a hang).
 */
`default_nettype none

module qspi_psram_ctrl #(
    parameter [7:0] CMD_READ  = 8'h03,
    parameter [7:0] CMD_WRITE = 8'h02,
    parameter integer READ_DUMMY = 0      // dummy SCLK cycles after addr on read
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

    // QSPI pins to the external part (single-lane subset)
    output reg         sclk,
    output reg         cs_n,     // active low
    output reg         mosi,     // io0 (controller -> part)
    output reg         mosi_oe,  // 1 = drive mosi
    input  wire        miso      // io1 (part -> controller)
);

    localparam ST_IDLE = 3'd0, ST_CMD = 3'd1, ST_ADDR = 3'd2,
               ST_DUMMY = 3'd3, ST_DATA = 3'd4, ST_DONE = 3'd5;

`ifdef MUTANT_QSPI_TIMING
    wire [7:0] rd_opcode = 8'hBB;   // BUG: wrong read opcode
`else
    wire [7:0] rd_opcode = CMD_READ;
`endif

    reg [2:0]  state;
    reg [5:0]  bitcnt;       // counts SCLK cycles within a phase
    reg        we_r;
    reg [7:0]  cmd_sr;
    reg [23:0] addr_sr;
    reg [31:0] data_sr;      // tx (write) / rx (read) shift register
    reg [31:0] rx_acc;
    reg        phase;        // 0 = drive MOSI / first half (sclk low), 1 = sclk high (sample)

    // Two clk cycles per SCLK period: sclk low half then sclk high half.
    // MOSI set while sclk low; part samples on our rising edge (phase 0->1);
    // we sample MISO on our falling edge (phase 1->0, end of bit).

    always @(posedge clk) begin
        if (rst) begin
            state <= ST_IDLE; bitcnt <= 0; we_r <= 0;
            cmd_sr <= 0; addr_sr <= 0; data_sr <= 0; rx_acc <= 0; phase <= 0;
            sclk <= 0; cs_n <= 1; mosi <= 0; mosi_oe <= 0;
            wb_ack <= 0; wb_dat_r <= 0;
        end else begin
            wb_ack <= 1'b0;

            case (state)
                ST_IDLE: begin
                    sclk <= 0; cs_n <= 1; mosi_oe <= 0; phase <= 0;
                    if (wb_cyc & wb_stb & ~wb_ack) begin
                        we_r    <= wb_we;
                        cmd_sr  <= wb_we ? CMD_WRITE : rd_opcode;
                        addr_sr <= wb_adr[23:0];
                        data_sr <= wb_dat_w;
                        bitcnt  <= 6'd0;
                        cs_n    <= 1'b0;           // assert CS
                        mosi_oe <= 1'b1;
                        sclk    <= 1'b0;
                        mosi    <= wb_we ? 1'b0 : 1'b0; // will be set below at CMD entry
                        state   <= ST_CMD;
                        // pre-load first command bit
                        mosi    <= (wb_we ? CMD_WRITE : rd_opcode) >> 7;
                    end
                end

                // ---- generic shift phases: drive MOSI when sclk low, toggle sclk ----
                ST_CMD, ST_ADDR, ST_DUMMY, ST_DATA: begin
                    if (phase == 1'b0) begin
                        // sclk currently low; raise it (part samples MOSI now / we present read clk)
                        sclk  <= 1'b1;
                        phase <= 1'b1;
                    end else begin
                        // sclk currently high; sample MISO, lower sclk, advance bit
                        sclk  <= 1'b0;
                        phase <= 1'b0;

                        case (state)
                            ST_CMD: begin
                                cmd_sr <= {cmd_sr[6:0], 1'b0};
                                if (bitcnt == 6'd7) begin
                                    bitcnt <= 6'd0;
                                    state  <= ST_ADDR;
                                    mosi   <= addr_sr[23];
                                    addr_sr <= {addr_sr[22:0], 1'b0};
                                end else begin
                                    bitcnt <= bitcnt + 6'd1;
                                    mosi   <= cmd_sr[6];   // next bit (post-shift MSB)
                                end
                            end
                            ST_ADDR: begin
                                if (bitcnt == 6'd23) begin
                                    bitcnt <= 6'd0;
                                    if (we_r) begin
                                        state <= ST_DATA;
                                        mosi  <= data_sr[31];
                                        data_sr <= {data_sr[30:0], 1'b0};
                                    end else if (READ_DUMMY != 0) begin
                                        state   <= ST_DUMMY;
                                        mosi_oe <= 1'b0;
                                    end else begin
                                        state   <= ST_DATA;
                                        mosi_oe <= 1'b0;   // turn bus around for read
                                    end
                                end else begin
                                    bitcnt  <= bitcnt + 6'd1;
                                    mosi    <= addr_sr[23];
                                    addr_sr <= {addr_sr[22:0], 1'b0};
                                end
                            end
                            ST_DUMMY: begin
                                if (bitcnt == READ_DUMMY[5:0] - 6'd1) begin
                                    bitcnt <= 6'd0;
                                    state  <= ST_DATA;
                                end else begin
                                    bitcnt <= bitcnt + 6'd1;
                                end
                            end
                            ST_DATA: begin
                                if (we_r) begin
                                    if (bitcnt == 6'd31) begin
                                        bitcnt <= 6'd0;
                                        state  <= ST_DONE;
                                    end else begin
                                        bitcnt  <= bitcnt + 6'd1;
                                        mosi    <= data_sr[31];
                                        data_sr <= {data_sr[30:0], 1'b0};
                                    end
                                end else begin
                                    // read: sample MISO at this falling edge
                                    rx_acc <= {rx_acc[30:0], miso};
                                    if (bitcnt == 6'd31) begin
                                        bitcnt <= 6'd0;
                                        state  <= ST_DONE;
                                    end else begin
                                        bitcnt <= bitcnt + 6'd1;
                                    end
                                end
                            end
                            default: ;
                        endcase
                    end
                end

                ST_DONE: begin
                    cs_n    <= 1'b1;
                    sclk    <= 1'b0;
                    mosi_oe <= 1'b0;
                    wb_dat_r <= we_r ? 32'd0 : rx_acc;
                    wb_ack  <= 1'b1;
                    state   <= ST_IDLE;
                end

                default: state <= ST_IDLE;
            endcase
        end
    end

    wire _unused = &{wb_sel, wb_adr[31:24], 1'b0};

endmodule

`default_nettype wire
