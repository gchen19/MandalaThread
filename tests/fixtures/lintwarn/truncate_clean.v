// CLEAN twin: result is wide enough for the full sum -> no truncation.
module truncate_clean (
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [8:0] y
);
    assign y = a + b;
endmodule
