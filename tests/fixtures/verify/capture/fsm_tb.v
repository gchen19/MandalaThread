// Offline capture TB for the Arc O-2 coverage sub-gate.
//
// Drives the 4-state `fsm` and records which of its four state bins were
// visited, then writes a structured coverage summary (+COV=<path>) in the shape
// a cocotb_coverage point export produces: one JSON object with point totals and
// a per-bin hit map. STOP=1 exercises all four states; STOP=0 never reaches
// DONE (3/4). CI never runs this TB — capture.sh runs it once and the resulting
// coverage_*.json are committed.
`timescale 1ns/1ps
`default_nettype none

module fsm_tb;
  parameter integer STOP = 0;   // 1 => assert `stop`, reach DONE

  reg clk = 0, rst_n = 0, go = 0, stop = 0;
  wire [1:0] state;

  fsm dut (.clk(clk), .rst_n(rst_n), .go(go), .stop(stop), .state(state));

  always #5 clk = ~clk;

  // one hit-flag per state bin: IDLE, LOAD, RUN, DONE
  reg [3:0] hit;
  integer i, covfh;
  reg [1023:0] covpath;

  task sample; begin
    case (state)
      2'd0: hit[0] = 1'b1;
      2'd1: hit[1] = 1'b1;
      2'd2: hit[2] = 1'b1;
      2'd3: hit[3] = 1'b1;
    endcase
  end endtask

  function integer popcount(input [3:0] v);
    popcount = v[0] + v[1] + v[2] + v[3];
  endfunction

  initial begin
    hit = 4'b0000;
    rst_n = 0; go = 0; stop = 0;
    @(posedge clk); @(posedge clk);
    rst_n = 1;
    #1 sample;            // IDLE

    go = 1;
    @(posedge clk); #1 sample;   // -> LOAD
    go = 0;
    @(posedge clk); #1 sample;   // -> RUN

    if (STOP) stop = 1;
    // let it run a few cycles; if STOP, it advances to DONE then back to IDLE
    for (i = 0; i < 4; i = i + 1) begin
      @(posedge clk); #1 sample;
    end

    if ($value$plusargs("COV=%s", covpath)) begin
      covfh = $fopen(covpath, "w");
      $fwrite(covfh, "{\n");
      $fwrite(covfh, "  \"point\": \"fsm.state\",\n");
      $fwrite(covfh, "  \"points_total\": 4,\n");
      $fwrite(covfh, "  \"points_hit\": %0d,\n", popcount(hit));
      $fwrite(covfh, "  \"by_bin\": {\n");
      $fwrite(covfh, "    \"IDLE\": %0d,\n", hit[0]);
      $fwrite(covfh, "    \"LOAD\": %0d,\n", hit[1]);
      $fwrite(covfh, "    \"RUN\": %0d,\n",  hit[2]);
      $fwrite(covfh, "    \"DONE\": %0d\n",  hit[3]);
      $fwrite(covfh, "  }\n");
      $fwrite(covfh, "}\n");
      $fclose(covfh);
    end

    $finish;
  end
endmodule
