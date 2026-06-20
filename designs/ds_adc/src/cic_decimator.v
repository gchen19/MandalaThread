/*
 * cic_decimator — a standalone, reusable CIC (cascaded integrator-comb)
 * decimation filter. PDM-agnostic: order 06 (PDM mic) and order 07 (Delta-Sigma
 * ADC) both instantiate this verbatim on their 1-bit input streams.
 *
 * Parameters:
 *   N    : number of integrator and comb stages
 *   R    : decimation ratio (one output per R input-valid samples)
 *   M    : comb differential delay (delay-line depth per comb stage)
 *   IN_W : input sample width (1 for a PDM / Delta-Sigma bitstream)
 *
 * Bit growth (Hogenauer): a CIC's maximum register growth is N*log2(R*M) bits,
 * and its DC gain is (R*M)^N. Sizing every integrator/comb register to
 *   ACC_W = IN_W + ceil(N*log2(R*M)) = IN_W + $clog2((R*M)**N)
 * guarantees the output never overflows; the integrators may wrap internally in
 * two's complement, which is harmless at this width.
 *
 * Ports (all synchronous to clk; single clock domain):
 *   clk, rst_n        : clock, active-low reset
 *   in_valid          : 1-cycle enable marking a new input sample on in_data
 *   in_data [IN_W-1:0]: input sample (unsigned), qualified by in_valid
 *   sample_out [ACC_W-1:0]    : decimated output sample
 *   sample_out_valid          : 1-cycle strobe, one per R input-valid samples
 */
`default_nettype none

module cic_decimator #(
    parameter integer N    = 2,
    parameter integer R    = 32,
    parameter integer M    = 1,
    parameter integer IN_W = 1,
    parameter integer ACC_W = IN_W + $clog2((R*M) ** N)   // derived; do not override
) (
    input  wire              clk,
    input  wire              rst_n,
    input  wire              in_valid,
    input  wire [IN_W-1:0]   in_data,
    output reg  [ACC_W-1:0]  sample_out,
    output reg               sample_out_valid
);
    integer i, j;
    genvar gi;

    // ---- N integrator stages, at the input (high) rate ----
    reg [ACC_W-1:0] integ [0:N-1];
    wire [ACC_W-1:0] in_ext = {{(ACC_W-IN_W){1'b0}}, in_data};   // zero-extend

    // ---- decimation counter / strobe ----
    // Sized to exactly the bits needed to count 0..R-1. A fixed 32-bit counter
    // leaves the high bits constant-0, which yosys's synth `check` pass reports
    // as "drivers conflicting with a constant driver" (a fatal LibreLane
    // YosysSynthChecks problem), so size it to $clog2(R).
    localparam integer DCNT_W = (R > 1) ? $clog2(R) : 1;
    reg  [DCNT_W-1:0] dcnt;
    wire decim_stb = in_valid && (dcnt == R-1);

    // ---- N comb stages, at the decimated rate (M-deep differential delay) ----
    reg [ACC_W-1:0] comb_delay [0:N-1][0:M-1];
    // combinational comb cascade: cx[0]=last integrator, cx[i+1]=stage-i output.
    // Built with a `generate` (not a procedural `for` over an `integer` loop var):
    // a shared `integer i` driven inside an `always @(*)` is inferred by yosys as
    // a 32-bit register whose constant high bits "conflict with a constant driver"
    // — a fatal LibreLane YosysSynthChecks problem. A genvar cascade of continuous
    // assigns is behaviourally identical and synth-clean.
    wire [ACC_W-1:0] cx [0:N];
    assign cx[0] = integ[N-1];
    generate
        for (gi = 0; gi < N; gi = gi + 1) begin : g_comb
            assign cx[gi+1] = cx[gi] - comb_delay[gi][M-1];
        end
    endgenerate

    always @(posedge clk) begin
        if (!rst_n) begin
            for (i = 0; i < N; i = i + 1) begin
                integ[i] <= {ACC_W{1'b0}};
                for (j = 0; j < M; j = j + 1) comb_delay[i][j] <= {ACC_W{1'b0}};
            end
            dcnt <= {DCNT_W{1'b0}};
            sample_out <= {ACC_W{1'b0}};
            sample_out_valid <= 1'b0;
        end else begin
            sample_out_valid <= 1'b0;

            if (in_valid) begin
                // integrator cascade (each stage adds the prior stage's output)
                integ[0] <= integ[0] + in_ext;
                for (i = 1; i < N; i = i + 1)
                    integ[i] <= integ[i] + integ[i-1];
                // decimation counter
                dcnt <= (dcnt == R-1) ? {DCNT_W{1'b0}} : dcnt + {{(DCNT_W-1){1'b0}}, 1'b1};
            end

            if (decim_stb) begin
                // advance each comb's M-deep delay line with this strobe's stage input
                for (i = 0; i < N; i = i + 1) begin
                    comb_delay[i][0] <= cx[i];
                    for (j = 1; j < M; j = j + 1)
                        comb_delay[i][j] <= comb_delay[i][j-1];
                end
                sample_out <= cx[N];
                sample_out_valid <= 1'b1;
            end
        end
    end

endmodule

`default_nettype wire
