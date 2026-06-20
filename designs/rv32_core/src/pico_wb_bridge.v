/*
 * pico_wb_bridge — adapt the PicoRV32 native memory interface to a Wishbone B4
 * (classic) master (SoC Arc S-2).
 *
 * PicoRV32's native bus is a simple valid/ready handshake: the core raises
 * mem_valid with mem_addr/mem_wdata/mem_wstrb and waits for mem_ready+mem_rdata.
 * We translate one native access into one Wishbone single-cycle:
 *   - mem_valid && !in_flight  ->  assert CYC+STB, WE=|wstrb, SEL=wstrb (or 1111)
 *   - on m_ack: capture dat_r, pulse mem_ready for exactly one cycle, drop CYC/STB.
 *
 * This makes the core a clean single-master on the Wishbone fabric the S-1
 * subsystem (designs/qspi_mem) established, so the core, CLINT, PLIC, GPIO,
 * timer and memory all hang off one documented memory map.
 */
`default_nettype none

module pico_wb_bridge (
    input  wire        clk,
    input  wire        rst,

    // ---- PicoRV32 native memory interface ----
    input  wire        mem_valid,
    input  wire        mem_instr,
    output wire        mem_ready,
    input  wire [31:0] mem_addr,
    input  wire [31:0] mem_wdata,
    input  wire [3:0]  mem_wstrb,
    output wire [31:0] mem_rdata,

    // ---- Wishbone master ----
    output reg  [31:0] m_adr,
    output reg  [31:0] m_dat_w,
    output reg  [3:0]  m_sel,
    output reg         m_we,
    output reg         m_stb,
    output reg         m_cyc,
    input  wire [31:0] m_dat_r,
    input  wire        m_ack
);
    reg        in_flight;
    reg        ack_done;     // 1-cycle mem_ready pulse
    reg [31:0] rdata_cap;

    assign mem_ready = ack_done;
    assign mem_rdata = rdata_cap;

    always @(posedge clk) begin
        if (rst) begin
            in_flight <= 1'b0;
            ack_done  <= 1'b0;
            rdata_cap <= 32'd0;
            m_adr <= 0; m_dat_w <= 0; m_sel <= 0; m_we <= 0; m_stb <= 0; m_cyc <= 0;
        end else begin
            ack_done <= 1'b0;   // default: deassert the ready pulse

            if (!in_flight) begin
                if (mem_valid && !ack_done) begin
                    // launch a Wishbone single-cycle
                    m_adr   <= mem_addr;
                    m_dat_w <= mem_wdata;
                    m_we    <= |mem_wstrb;
                    m_sel   <= (|mem_wstrb) ? mem_wstrb : 4'b1111;
                    m_stb   <= 1'b1;
                    m_cyc   <= 1'b1;
                    in_flight <= 1'b1;
                end
            end else begin
                if (m_ack) begin
                    m_stb <= 1'b0;
                    m_cyc <= 1'b0;
                    in_flight <= 1'b0;
                    rdata_cap <= m_dat_r;
                    ack_done  <= 1'b1;   // one-cycle pulse to the core
                end
            end
        end
    end

    wire _unused = &{mem_instr, 1'b0};

endmodule

`default_nettype wire
