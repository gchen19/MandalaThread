// CDC MUTANT: a clkA -> clkB crossing with NO synchronizer.
//
// `data_a` is launched by registers in the clkA domain and captured *directly*
// by a single flop in the clkB domain. A single capture flop on a signal that
// crosses clock domains is the classic metastability bug: there is no 2-FF
// synchronizer to let a metastable sample settle.
//
// Oracle: the CDC pass must report a CdcFinding for `crossed_q` with
// src_clock=clkA, dst_clock=clkB, synchronizer_present=False.
module cdc_top (
    input  wire clkA,
    input  wire clkB,
    input  wire rst_n,
    input  wire d,
    output wire q
);
    // --- clkA domain: launch ---
    reg data_a;
    always @(posedge clkA or negedge rst_n)
        if (!rst_n) data_a <= 1'b0;
        else        data_a <= d;

    // --- clkB domain: a single flop captures data_a directly (BUG) ---
    reg crossed_q;
    always @(posedge clkB or negedge rst_n)
        if (!rst_n) crossed_q <= 1'b0;
        else        crossed_q <= data_a;   // unsynchronized clkA->clkB crossing

    assign q = crossed_q;
endmodule
