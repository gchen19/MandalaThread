// MUTANT: `scratch` is declared and read but never driven -> undriven net.
module undriven_mutant (
    input  wire [3:0] d,
    output wire [3:0] y
);
    wire [3:0] scratch;          // never assigned
    assign y = d ^ scratch;
endmodule
