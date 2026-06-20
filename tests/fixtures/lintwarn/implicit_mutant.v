// MUTANT: `tmp` is used without a declaration -> implicit (auto) 1-bit net.
// Everything is 1-bit so the only fault is the implicit declaration itself.
module implicit_mutant (
    input  wire a,
    input  wire b,
    output wire y
);
    assign tmp = a & b;        // tmp never declared -> implicit 1-bit net
    assign y = tmp;
endmodule
