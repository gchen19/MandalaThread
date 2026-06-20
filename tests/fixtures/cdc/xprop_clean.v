// X-PROP CLEAN twin: the same FSM, now with a proper async reset that
// initializes `state` to a known value. Under X-init / randomized-reset
// simulation the reg resolves to 2'd0 as soon as reset deasserts, so no output
// ever depends on an uninitialized value.
//
// Oracle: the X-prop pass must report NO finding (every state reg has a reset
// path).
module xprop_top (
    input  wire clk,
    input  wire rst_n,
    input  wire ev,
    output wire active
);
    reg [1:0] state;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) state <= 2'd0;        // reset initializes the reg
        else case (state)
            2'd0: state <= ev ? 2'd1 : 2'd0;
            2'd1: state <= 2'd2;
            2'd2: state <= 2'd0;
            default: state <= 2'd0;
        endcase

    assign active = (state != 2'd0);
endmodule
