// Off-by-one 8-bit counter (Arc O-2 verify gate, the injected fault).
//
// The single injected bug: the counter saturates one short of full scale, so it
// holds at 254 instead of advancing to 255. The cocotb test, which expects
// `count == cycle`, therefore fails at cycle 255 with expected 255, got 254 —
// the localization the gate asserts.
`timescale 1ns/1ps
`default_nettype none

module counter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    output reg  [7:0] count
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      count <= 8'd0;
    else if (en && count != 8'd254)   // BUG: stops one short of 255
      count <= count + 8'd1;
  end
endmodule
