// CLEAN twin: `tmp` is properly declared -> no implicit net.
module implicit_clean (
    input  wire a,
    input  wire b,
    output wire y
);
    wire tmp;
    assign tmp = a & b;
    assign y = tmp;
endmodule
