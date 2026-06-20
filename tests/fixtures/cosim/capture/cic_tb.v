// Offline fixture-capture testbench for the CIC golden-model co-sim gate (Arc O-3).
//
// Drives a deterministic 1-bit stimulus into `cic_decimator` and writes one
// decimal line per decimated output sample (the value of sample_out qualified by
// sample_out_valid) to the file named in +OUT=<path>. The same stimulus is fed to
// the numpy golden model offline; the test diffs the two streams. CI never runs
// this TB (no iverilog at pytest time) — it is captured once and the resulting
// stream committed under tests/fixtures/cosim/.
//
// The DUT module name is `cic_dut` so a mutant source can supply a faulty twin
// under the same name. Stimulus: STIM_PERIOD / STIM_ONES set the input density;
// NSAMPLES input samples are driven (one per clock, in_valid held high).

`timescale 1ns/1ps
`default_nettype none

module cic_tb;
  // Compile-time knobs (overridable with -P or -D from the capture script).
  parameter integer N = 2;
  parameter integer R = 32;
  parameter integer M = 1;
  parameter integer NSAMPLES   = 4000;
  parameter integer STIM_PERIOD = 1;   // input bit = 1 iff (n % STIM_PERIOD) < STIM_ONES
  parameter integer STIM_ONES   = 1;

  reg clk = 0, rst_n = 0, in_valid = 0, in_data = 0;
  wire [31:0] sample_out;   // wide enough for any modelled ACC_W
  wire        sample_out_valid;

  cic_dut #(.N(N), .R(R), .M(M), .IN_W(1)) dut (
      .clk(clk), .rst_n(rst_n),
      .in_valid(in_valid), .in_data(in_data),
      .sample_out(sample_out), .sample_out_valid(sample_out_valid));

  always #5 clk = ~clk;   // 100 MHz

  integer fh, n, code;
  reg [1023:0] outpath;

  initial begin
    if (!$value$plusargs("OUT=%s", outpath)) begin
      $display("FATAL: +OUT=<path> required"); $finish;
    end
    fh = $fopen(outpath, "w");
    // reset (drive everything on the falling edge so no input changes race the
    // rising edge the DUT samples on — otherwise dcnt picks up a spurious extra
    // increment on the first cycle and the decimation phase is off by one).
    repeat (4) @(negedge clk);
    rst_n = 1;
    @(negedge clk);
    in_valid = 1;
    // drive NSAMPLES input bits, one per clock with in_valid high
    for (n = 0; n < NSAMPLES; n = n + 1) begin
      in_data = ((n % STIM_PERIOD) < STIM_ONES) ? 1'b1 : 1'b0;
      @(posedge clk);   // DUT samples here
      #1;
      if (sample_out_valid) begin
        code = sample_out;
        $fdisplay(fh, "%0d", code);
      end
      @(negedge clk);   // change inputs on the falling edge, stable for next rise
    end
    $fclose(fh);
    $finish;
  end
endmodule

`default_nettype wire
