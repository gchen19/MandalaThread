// Small synchronous design for the MandalaThread multi-PDK demo (roadmap P4b).
//
// An 8-bit free-running counter with a synchronous load and a registered
// compare output — shallow logic with registered I/O, chosen so it hardens
// cleanly on any digital PDK (the point of the demo is PDK *breadth*, not a
// hard timing/congestion problem; those are exercised by the sky130 demos).
//
// This is NOT a Tiny Tapeout submission target — it exists to show the closed
// loop hardening a design clean on a *third* PDK (IHP SG13G2, the open 130nm
// BiCMOS process) through the same recipes/config machinery as sky130/gf180.
// SG13G2's strength is analog/RF (spec §7, D-011); here it is the *digital*
// LibreLane flow that gets validated.
module ihp_counter (
    input  wire       clk,
    input  wire       rst,
    input  wire       load,
    input  wire [7:0] din,
    output reg  [7:0] count,
    output reg        match    // high when count == din (registered)
);
    always @(posedge clk) begin
        if (rst) begin
            count <= 8'd0;
            match <= 1'b0;
        end else begin
            count <= load ? din : count + 8'd1;
            match <= (count == din);
        end
    end
endmodule
