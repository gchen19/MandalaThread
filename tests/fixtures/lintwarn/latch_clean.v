// CLEAN twin: full assignment (the `else` branch) -> pure comb logic, no latch.
module latch_clean (
    input  wire       en,
    input  wire [3:0] d,
    output reg  [3:0] q
);
    always @(*) begin
        if (en)
            q = d;
        else
            q = 4'b0;
    end
endmodule
