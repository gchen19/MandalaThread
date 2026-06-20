// Faithful gate-level netlist of `aoi` (the clean twin).
// Structurally different from the RTL (explicit gate instances) but logically
// identical:  y = (a & b) | c.
module aoi (
    input  wire a,
    input  wire b,
    input  wire c,
    output wire y
);
    wire ab;
    and  g_and (ab, a, b);
    or   g_or  (y,  ab, c);
endmodule
