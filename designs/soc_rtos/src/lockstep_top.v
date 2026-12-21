/*
 * lockstep_top — minimal PicoRV32 + RAM harness for the S-4 (b) Spike lockstep
 * co-sim. The core runs the standard-RV32IM lockstep program from a flop RAM and
 * exposes each committed instruction-fetch PC so the cocotb harness can record
 * the core's PC trace and compare it retire-by-retire against Spike's commit log.
 *
 * pc_valid pulses for one cycle when the core RETIRES (launches) an instruction
 * (picorv32's launch_next_insn strobe); pc_addr is that instruction's address
 * (dbg_insn_addr). This is the committed-instruction stream at ISA granularity —
 * exactly what Spike's --log-commits reports (retires, NOT speculative fetches) —
 * so a mis-decoded/mis-executed instruction shows up as a control-flow divergence
 * (the first PC that differs). Using the retire strobe (not the raw mem_instr
 * fetch) is essential: PicoRV32 prefetches the sequential fall-through of a taken
 * branch, which is squashed and must NOT appear in the lockstep stream.
 *
 * MUTANT_ISA (compile-time `define): forces ENABLE_DIV=0 so the core lacks the
 * hardware M-extension divide/remainder. The lockstep program runs divu/remu, so
 * with the divider gone the core traps on the first divu (CATCH_ILLINSN=1) and
 * its committed-PC stream diverges from Spike's — an injected ISA divergence the
 * lockstep must catch and LOCALIZE as a first-divergence PC, not a vague fail.
 * (This proves the Spike sub-gate actually guards.) The constant multiply in the
 * program is strength-reduced to shifts by the compiler, so ENABLE_DIV — not
 * ENABLE_MUL — is the parameter the program actually exercises.
 *
 * Provenance: original to MandalaThread; reuses picorv32/pico_wb_bridge/dp_ram.
 */
`default_nettype none

module lockstep_top #(
    parameter         RAM_INIT  = "",
    parameter integer RAM_WORDS = 1024,
    parameter integer RAM_AW    = 10
) (
    input  wire        clk,
    input  wire        rst,
    output wire [31:0] pc_addr,
    output wire        pc_valid,
    output wire        trap
);
    wire        mem_valid, mem_instr, mem_ready;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0]  mem_wstrb;

`ifdef MUTANT_ISA
    localparam ENDIV = 0;     // BUG: drop hardware M-extension divide/remainder
`else
    localparam ENDIV = 1;
`endif

    picorv32 #(
        .ENABLE_COUNTERS(1),
        .ENABLE_COUNTERS64(0),
        .ENABLE_REGS_16_31(1),
        .ENABLE_REGS_DUALPORT(1),
        .TWO_STAGE_SHIFT(1),
        .BARREL_SHIFTER(0),
        .COMPRESSED_ISA(0),
        .CATCH_MISALIGN(1),
        .CATCH_ILLINSN(1),
        .ENABLE_MUL(1),
        .ENABLE_DIV(ENDIV),
        .ENABLE_IRQ(0),
        // reset at 0x8000_0000 (Spike's DRAM base) so the core's executed-PC
        // stream matches Spike's commit log address-for-address. dp_ram ignores
        // the high address bits (it word-indexes the low bits), so the single RAM
        // responds to the whole 0x8000_0000 window.
        .PROGADDR_RESET(32'h8000_0000),
        .STACKADDR(32'h8000_1000)
    ) u_cpu (
        .clk(clk), .resetn(~rst), .trap(trap),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb),
        .mem_rdata(mem_rdata),
        .mem_la_read(), .mem_la_write(), .mem_la_addr(),
        .mem_la_wdata(), .mem_la_wstrb(),
        .pcpi_valid(), .pcpi_insn(), .pcpi_rs1(), .pcpi_rs2(),
        .pcpi_wr(1'b0), .pcpi_rd(32'd0), .pcpi_wait(1'b0), .pcpi_ready(1'b0),
        .irq(32'd0), .eoi(),
        .trace_valid(), .trace_data()
    );

    wire [31:0] m_adr, m_dat_w, m_dat_r;
    wire [3:0]  m_sel;
    wire        m_we, m_stb, m_cyc, m_ack;

    pico_wb_bridge u_bridge (
        .clk(clk), .rst(rst),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb),
        .mem_rdata(mem_rdata),
        .m_adr(m_adr), .m_dat_w(m_dat_w), .m_sel(m_sel), .m_we(m_we),
        .m_stb(m_stb), .m_cyc(m_cyc), .m_dat_r(m_dat_r), .m_ack(m_ack)
    );

    dp_ram #(.WORDS(RAM_WORDS), .AW(RAM_AW), .RAM_INIT(RAM_INIT)) u_ram (
        .clk(clk), .rst(rst),
        .wb_adr(m_adr), .wb_dat_w(m_dat_w), .wb_sel(m_sel), .wb_we(m_we),
        .wb_stb(m_stb), .wb_cyc(m_cyc), .wb_dat_r(m_dat_r), .wb_ack(m_ack)
    );

    // an instruction "retires" (its fetch completes) when the core accepts the
    // fetched word: mem_valid & mem_instr held with mem_ready pulsed.
    assign pc_addr  = mem_addr;
    assign pc_valid = mem_valid & mem_instr & mem_ready;

endmodule

`default_nettype wire
