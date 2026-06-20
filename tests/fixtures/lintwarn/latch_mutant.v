// MUTANT: combinational `always` with an `if` and no `else` -> inferred latch.
// The `q` register holds its value when `en` is low, so yosys infers a latch.
module latch_mutant (
    input  wire       en,
    input  wire [3:0] d,
    output reg  [3:0] q
);
    always @(*) begin
        if (en)
            q = d;
    end
endmodule
