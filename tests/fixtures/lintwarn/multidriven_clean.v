// CLEAN twin: a single driver for `q` -> no multiple-driver conflict.
module multidriven_clean (
    input  wire       clk,
    input  wire [3:0] d,
    output reg  [3:0] q
);
    always @(posedge clk)
        q <= d ^ ~d;
endmodule
