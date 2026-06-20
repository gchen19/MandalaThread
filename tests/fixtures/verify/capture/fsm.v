// 4-state FSM for the Arc O-2 functional-coverage sub-gate.
//
// States: IDLE -> LOAD -> RUN -> DONE -> IDLE. `go` advances IDLE->LOAD->RUN;
// `stop` forces RUN->DONE (otherwise RUN self-loops). The two coverage runs
// differ only in stimulus: the "3-state" run never asserts `stop`, so DONE is
// never reached (3/4 bins hit); the "all-states" run asserts `stop` and hits
// all four. The RTL itself is correct in both runs — coverage is a stimulus
// property, the right shape for a coverage oracle.
`timescale 1ns/1ps
`default_nettype none

module fsm (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       go,
    input  wire       stop,
    output reg  [1:0] state
);
  localparam [1:0] IDLE = 2'd0, LOAD = 2'd1, RUN = 2'd2, DONE = 2'd3;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= IDLE;
    end else begin
      case (state)
        IDLE: if (go)   state <= LOAD;
        LOAD:           state <= RUN;
        RUN:  if (stop) state <= DONE;
        DONE:           state <= IDLE;
        default:        state <= IDLE;
      endcase
    end
  end
endmodule
