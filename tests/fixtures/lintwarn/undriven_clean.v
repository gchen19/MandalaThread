// CLEAN twin: `scratch` is driven before use -> no undriven net.
module undriven_clean (
    input  wire [3:0] d,
    output wire [3:0] y
);
    wire [3:0] scratch;
    assign scratch = ~d;
    assign y = d ^ scratch;
endmodule
