// Reference RTL for the LEC oracle (Arc O-7).
// A tiny purely-combinational module so the truth table is small enough to
// enumerate in the test (3 inputs -> 8 rows). The whole point of LEC here is to
// prove a netlist computes the SAME function as this RTL.
//
//   y = (a & b) | c
//
module aoi (
    input  wire a,
    input  wire b,
    input  wire c,
    output wire y
);
    assign y = (a & b) | c;
endmodule
