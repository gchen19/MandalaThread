// Clean 8-bit free-running counter (Arc O-2 verify gate, clean twin).
//
// Increments every clock while `en` is high; wraps 255 -> 0. The cocotb test
// checks `count == cycle` for the first 256 enabled cycles, so the clean design
// reaches 255 at cycle 255 and the test passes with no <failure>.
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
    else if (en)
      count <= count + 8'd1;   // wraps 255 -> 0 naturally
  end
endmodule
