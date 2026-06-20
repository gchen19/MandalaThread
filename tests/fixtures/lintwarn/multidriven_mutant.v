// MUTANT: two `always` blocks both write `q` -> multiply-driven register.
module multidriven_mutant (
    input  wire       clk,
    input  wire [3:0] d,
    output reg  [3:0] q
);
    always @(posedge clk)
        q <= d;
    always @(posedge clk)
        q <= ~d;
endmodule
