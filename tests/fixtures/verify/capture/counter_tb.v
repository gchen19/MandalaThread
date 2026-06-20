// Offline fixture-capture testbench for the Arc O-2 assertion/waveform gate.
//
// Drives the 8-bit `counter` DUT and, for the first 256 enabled cycles, checks
// `count == cycle`. It writes:
//   * a VCD (+VCD=<path>) of clk / rst_n / en / count over the whole run, and
//   * a cocotb-shaped JUnit results.xml (+XML=<path>) whose <failure> body uses
//     the same wording a cocotb assertion produces, so verify.py's parser is
//     exercised against a realistic surface.
//
// CI never runs this TB (no iverilog at pytest time): capture.sh runs it once
// and the resulting results.xml + counter.vcd are committed under
// tests/fixtures/verify/. The pytest gate parses those committed files.
//
// The DUT module name is `counter` so the clean and mutant sources are
// interchangeable under the same name.
`timescale 1ns/1ps
`default_nettype none

module counter_tb;
  parameter integer NCHECK = 256;   // cycles to check (0..255)

  reg clk = 0, rst_n = 0, en = 0;
  wire [7:0] count;

  counter dut (.clk(clk), .rst_n(rst_n), .en(en), .count(count));

  always #5 clk = ~clk;   // 100 MHz

  integer cycle;
  integer fail_cycle;     // -1 == no failure
  integer fail_expected;
  integer fail_got;
  reg [1023:0] vcdpath, xmlpath;
  integer xfh;

  initial begin
    fail_cycle = -1;

    if ($value$plusargs("VCD=%s", vcdpath)) begin
      $dumpfile(vcdpath_str(vcdpath));
      $dumpvars(0, counter_tb);
    end

    // Reset held low across two edges (count stays 0), then released with en
    // high. Contract: after N enabled rising edges, count == N. cycle 0 is the
    // settled post-reset value 0; each iteration samples after one more edge.
    rst_n = 0; en = 0;
    @(negedge clk);          // align edits to the falling edge, away from posedge
    @(negedge clk);
    rst_n = 1; en = 1;       // release reset; count==0 going into cycle 0

    for (cycle = 0; cycle < NCHECK; cycle = cycle + 1) begin
      // count holds its cycle-`cycle` value here (set on the previous posedge).
      if (count !== cycle[7:0] && fail_cycle == -1) begin
        fail_cycle    = cycle;
        fail_expected = cycle;
        fail_got      = count;
      end
      @(posedge clk);        // advance to the next value
      #1;                    // let count settle before the next compare
    end

    // Emit the cocotb-shaped JUnit XML.
    if ($value$plusargs("XML=%s", xmlpath)) begin
      xfh = $fopen(vcdpath_str(xmlpath), "w");
      $fwrite(xfh, "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
      $fwrite(xfh, "<testsuites name=\"results\">\n");
      $fwrite(xfh, "  <testsuite name=\"counter_tb\" package=\"counter_tb\" tests=\"1\">\n");
      if (fail_cycle == -1) begin
        $fwrite(xfh, "    <testcase name=\"test_count_sequence\" classname=\"counter_tb\" time=\"0.0\"/>\n");
      end else begin
        $fwrite(xfh, "    <testcase name=\"test_count_sequence\" classname=\"counter_tb\" time=\"0.0\">\n");
        // cocotb wraps the user assertion message; mimic that wording so the
        // parser is tested against the real shape.
        $fwrite(xfh, "      <failure message=\"AssertionError: count mismatch at cycle %0d: signal count expected %0d got %0d\">",
                fail_cycle, fail_expected, fail_got);
        $fwrite(xfh, "Traceback (most recent call last):\n");
        $fwrite(xfh, "  File &quot;test_counter.py&quot;, line 42, in test_count_sequence\n");
        $fwrite(xfh, "    assert dut.count.value == cycle, f&quot;count mismatch at cycle {cycle}: signal count expected {cycle} got {int(dut.count.value)}&quot;\n");
        $fwrite(xfh, "AssertionError: count mismatch at cycle %0d: signal count expected %0d got %0d\n",
                fail_cycle, fail_expected, fail_got);
        $fwrite(xfh, "</failure>\n");
        $fwrite(xfh, "    </testcase>\n");
      end
      $fwrite(xfh, "  </testsuite>\n");
      $fwrite(xfh, "</testsuites>\n");
      $fclose(xfh);
    end

    $finish;
  end

  // iverilog passes %s plusargs as a packed reg; trim to a string.
  function [1023:0] vcdpath_str(input [1023:0] raw);
    vcdpath_str = raw;
  endfunction
endmodule
