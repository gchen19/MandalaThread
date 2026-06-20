// MUTANT: 4-bit result <- (a + b) where a,b are 8-bit -> the sum is
// truncated to 4 bits, silently dropping the high bits.
module truncate_mutant (
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [3:0] y
);
    assign y = a + b;
endmodule
