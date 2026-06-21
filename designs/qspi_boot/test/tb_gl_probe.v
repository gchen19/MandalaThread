// Standalone GL probe TB for tt_um_qspi_boot: drive reset, tie inputs, and
// $display the CPU first-fetch internals each cycle via hierarchical refs into
// the flattened netlist. iverilog; FUNCTIONAL cells, no power pins. Diagnostic.
`timescale 1ns/1ps
`default_nettype none

module tb_gl_probe;
    reg clk = 0, rst_n = 0, ena = 1;
    reg [7:0] ui_in = 0, uio_in = 0;
    wire [7:0] uo_out, uio_out, uio_oe;

    always #10 clk = ~clk;

    tt_um_qspi_boot dut (
        .ui_in(ui_in), .uo_out(uo_out),
        .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
        .ena(ena), .clk(clk), .rst_n(rst_n)
    );

    // reconstruct vectors from flat escaped netlist wire names (single flat module)
    wire [6:0] state = {
        dut.\u_soc.u_cpu.cpu_state[6] ,
        dut.\u_soc.u_cpu.cpu_state[5] , dut.\u_soc.u_cpu.cpu_state[4] ,
        dut.\u_soc.u_cpu.cpu_state[3] , dut.\u_soc.u_cpu.cpu_state[2] ,
        dut.\u_soc.u_cpu.cpu_state[1] , dut.\u_soc.u_cpu.cpu_state[0] };
    wire [31:0] insn = {dut.\u_soc.u_cpu.mem_rdata_q[31] ,dut.\u_soc.u_cpu.mem_rdata_q[30] ,dut.\u_soc.u_cpu.mem_rdata_q[29] ,dut.\u_soc.u_cpu.mem_rdata_q[28] ,dut.\u_soc.u_cpu.mem_rdata_q[27] ,dut.\u_soc.u_cpu.mem_rdata_q[26] ,dut.\u_soc.u_cpu.mem_rdata_q[25] ,dut.\u_soc.u_cpu.mem_rdata_q[24] ,dut.\u_soc.u_cpu.mem_rdata_q[23] ,dut.\u_soc.u_cpu.mem_rdata_q[22] ,dut.\u_soc.u_cpu.mem_rdata_q[21] ,dut.\u_soc.u_cpu.mem_rdata_q[20] ,dut.\u_soc.u_cpu.mem_rdata_q[19] ,dut.\u_soc.u_cpu.mem_rdata_q[18] ,dut.\u_soc.u_cpu.mem_rdata_q[17] ,dut.\u_soc.u_cpu.mem_rdata_q[16] ,dut.\u_soc.u_cpu.mem_rdata_q[15] ,dut.\u_soc.u_cpu.mem_rdata_q[14] ,dut.\u_soc.u_cpu.mem_rdata_q[13] ,dut.\u_soc.u_cpu.mem_rdata_q[12] ,dut.\u_soc.u_cpu.mem_rdata_q[11] ,dut.\u_soc.u_cpu.mem_rdata_q[10] ,dut.\u_soc.u_cpu.mem_rdata_q[9] ,dut.\u_soc.u_cpu.mem_rdata_q[8] ,dut.\u_soc.u_cpu.mem_rdata_q[7] ,dut.\u_soc.u_cpu.mem_rdata_q[6] ,dut.\u_soc.u_cpu.mem_rdata_q[5] ,dut.\u_soc.u_cpu.mem_rdata_q[4] ,dut.\u_soc.u_cpu.mem_rdata_q[3] ,dut.\u_soc.u_cpu.mem_rdata_q[2] ,dut.\u_soc.u_cpu.mem_rdata_q[1] ,dut.\u_soc.u_cpu.mem_rdata_q[0] };
    wire dtrig   = dut.\u_soc.u_cpu.decoder_trigger ;
    wire lstore  = dut.\u_soc.u_cpu.latched_store ;
    wire lbranch = dut.\u_soc.u_cpu.latched_branch ;

    // reg_pc[31:1] (bit0 is constant 0); reg_next_pc[31:0]
    wire [31:0] pc = {
      dut.\u_soc.u_cpu.reg_pc[31] ,dut.\u_soc.u_cpu.reg_pc[30] ,dut.\u_soc.u_cpu.reg_pc[29] ,dut.\u_soc.u_cpu.reg_pc[28] ,
      dut.\u_soc.u_cpu.reg_pc[27] ,dut.\u_soc.u_cpu.reg_pc[26] ,dut.\u_soc.u_cpu.reg_pc[25] ,dut.\u_soc.u_cpu.reg_pc[24] ,
      dut.\u_soc.u_cpu.reg_pc[23] ,dut.\u_soc.u_cpu.reg_pc[22] ,dut.\u_soc.u_cpu.reg_pc[21] ,dut.\u_soc.u_cpu.reg_pc[20] ,
      dut.\u_soc.u_cpu.reg_pc[19] ,dut.\u_soc.u_cpu.reg_pc[18] ,dut.\u_soc.u_cpu.reg_pc[17] ,dut.\u_soc.u_cpu.reg_pc[16] ,
      dut.\u_soc.u_cpu.reg_pc[15] ,dut.\u_soc.u_cpu.reg_pc[14] ,dut.\u_soc.u_cpu.reg_pc[13] ,dut.\u_soc.u_cpu.reg_pc[12] ,
      dut.\u_soc.u_cpu.reg_pc[11] ,dut.\u_soc.u_cpu.reg_pc[10] ,dut.\u_soc.u_cpu.reg_pc[9] ,dut.\u_soc.u_cpu.reg_pc[8] ,
      dut.\u_soc.u_cpu.reg_pc[7] ,dut.\u_soc.u_cpu.reg_pc[6] ,dut.\u_soc.u_cpu.reg_pc[5] ,dut.\u_soc.u_cpu.reg_pc[4] ,
      dut.\u_soc.u_cpu.reg_pc[3] ,dut.\u_soc.u_cpu.reg_pc[2] ,dut.\u_soc.u_cpu.reg_pc[1] , 1'b0 };
    wire [31:0] npc = {
      dut.\u_soc.u_cpu.reg_next_pc[31] ,dut.\u_soc.u_cpu.reg_next_pc[30] ,dut.\u_soc.u_cpu.reg_next_pc[29] ,dut.\u_soc.u_cpu.reg_next_pc[28] ,
      dut.\u_soc.u_cpu.reg_next_pc[27] ,dut.\u_soc.u_cpu.reg_next_pc[26] ,dut.\u_soc.u_cpu.reg_next_pc[25] ,dut.\u_soc.u_cpu.reg_next_pc[24] ,
      dut.\u_soc.u_cpu.reg_next_pc[23] ,dut.\u_soc.u_cpu.reg_next_pc[22] ,dut.\u_soc.u_cpu.reg_next_pc[21] ,dut.\u_soc.u_cpu.reg_next_pc[20] ,
      dut.\u_soc.u_cpu.reg_next_pc[19] ,dut.\u_soc.u_cpu.reg_next_pc[18] ,dut.\u_soc.u_cpu.reg_next_pc[17] ,dut.\u_soc.u_cpu.reg_next_pc[16] ,
      dut.\u_soc.u_cpu.reg_next_pc[15] ,dut.\u_soc.u_cpu.reg_next_pc[14] ,dut.\u_soc.u_cpu.reg_next_pc[13] ,dut.\u_soc.u_cpu.reg_next_pc[12] ,
      dut.\u_soc.u_cpu.reg_next_pc[11] ,dut.\u_soc.u_cpu.reg_next_pc[10] ,dut.\u_soc.u_cpu.reg_next_pc[9] ,dut.\u_soc.u_cpu.reg_next_pc[8] ,
      dut.\u_soc.u_cpu.reg_next_pc[7] ,dut.\u_soc.u_cpu.reg_next_pc[6] ,dut.\u_soc.u_cpu.reg_next_pc[5] ,dut.\u_soc.u_cpu.reg_next_pc[4] ,
      dut.\u_soc.u_cpu.reg_next_pc[3] ,dut.\u_soc.u_cpu.reg_next_pc[2] ,dut.\u_soc.u_cpu.reg_next_pc[1] ,dut.\u_soc.u_cpu.reg_next_pc[0] };

    integer c;
    initial begin
        $dumpfile("gl_probe.vcd");
        $dumpvars(0, tb_gl_probe);
        // 6 cycles reset
        repeat (6) @(posedge clk);
        rst_n = 1;
        @(posedge clk);
        for (c = 0; c < 45; c = c + 1) begin
            @(posedge clk);
            #1;
            $display("cyc=%0d state=%b pc=%h npc=%h insn=%h dtrig=%b trap=%b",
                c, state, pc, npc, insn, dtrig, uio_out[6]);
        end
        $finish;
    end
endmodule
`default_nettype wire
