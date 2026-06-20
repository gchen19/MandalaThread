// X-PROP MUTANT: a state register read before it is ever reset.
//
// `state` has NO reset branch, so at power-up (and in a randomized-reset / X-init
// simulation) it holds X. That X is read by the output logic and by the next-state
// decode on the very first cycles, so behavior depends on an uninitialized reg.
// This is the reset-init bug class: it simulates fine when the sim happens to
// 2-state-init the reg to 0, and bites on silicon / under X-init.
//
// Oracle: the X-prop pass must flag `state` as reset-uninitialized
// (no reset path drives it) while it feeds combinational/output logic.
module xprop_top (
    input  wire clk,
    input  wire rst_n,
    input  wire ev,
    output wire active
);
    reg [1:0] state;   // BUG: never reset -> X at power-up

    always @(posedge clk)            // no `posedge ... or negedge rst_n`, no rst_n use
        case (state)
            2'd0: state <= ev ? 2'd1 : 2'd0;
            2'd1: state <= 2'd2;
            2'd2: state <= 2'd0;
            default: state <= 2'd0;
        endcase

    assign active = (state != 2'd0);  // reads the uninitialized reg
endmodule
