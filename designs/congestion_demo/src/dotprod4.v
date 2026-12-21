// Routing-dense demo design for the MandalaThread congestion iterate loop.
//
// Four parallel 8x8 multipliers feeding an adder tree and an accumulator. The
// multiplier array is far denser (wiring-wise) than the PWM tile's shallow
// logic, so packing it at a high FP_CORE_UTIL induces routing congestion /
// DRC pressure that the `congestion_lower_util` recipe can relax step by step.
//
// This is NOT a Tiny Tapeout submission target — it exists purely to exercise
// the closed loop on a congestion-prone design (NEXT.md action #3).
module dotprod4 (
    input  wire        clk,
    input  wire        rst,
    input  wire [31:0] a,    // four packed 8-bit operands
    input  wire [31:0] b,    // four packed 8-bit operands
    output reg  [23:0] acc
);
    // Register the inputs so the multiply array sits between two flop banks
    // (a realistic timing/congestion arc, not a pure combinational blob).
    reg [31:0] a_r, b_r;

    wire [15:0] p0 = a_r[ 7: 0] * b_r[ 7: 0];
    wire [15:0] p1 = a_r[15: 8] * b_r[15: 8];
    wire [15:0] p2 = a_r[23:16] * b_r[23:16];
    wire [15:0] p3 = a_r[31:24] * b_r[31:24];

    wire [17:0] dot = p0 + p1 + p2 + p3;

    always @(posedge clk) begin
        if (rst) begin
            a_r <= 32'b0;
            b_r <= 32'b0;
            acc <= 24'b0;
        end else begin
            a_r <= a;
            b_r <= b;
            acc <= acc + {6'b0, dot};
        end
    end
endmodule
