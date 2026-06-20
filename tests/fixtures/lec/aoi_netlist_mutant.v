// Mutant netlist of `aoi`: ONE gate swapped (the leading AND -> OR), modelling a
// synthesis-introduced divergence simulation might miss.
//
//   intended:  y = (a & b) | c
//   mutant:    y = (a | b) | c
//
// These differ exactly when (a ^ b) & ~c, e.g. a=1,b=0,c=0: RTL=0, mutant=1.
// LEC must report NOT equivalent WITH a counterexample that drives that split.
module aoi (
    input  wire a,
    input  wire b,
    input  wire c,
    output wire y
);
    wire ab;
    or   g_and (ab, a, b);   // BUG: was `and`
    or   g_or  (y,  ab, c);
endmodule
