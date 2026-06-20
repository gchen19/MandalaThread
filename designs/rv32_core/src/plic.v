/*
 * plic — minimal Platform-Level Interrupt Controller / priority aggregator
 * (SoC Arc S-2). Aggregates the peripheral IRQ lines (UART-RX, system timer,
 * GPIO) into ONE external-interrupt line to the core, with per-source priority,
 * enable, and a claim/complete handshake (the RTOS reads the claim register to
 * learn which source fired and writes it back to complete).
 *
 * Sources (1-based, source 0 is "no interrupt" per the PLIC spec):
 *   1 = UART-RX ready
 *   2 = system timer
 *   3 = GPIO
 *
 * Register map (base 0x0C00_0000), SiFive-style subset:
 *   +0x000004*i  priority[i]    (i=1..3)  per-source priority (0=disabled)
 *   +0x001000    pending        bit i = source i pending (read-only)
 *   +0x002000    enable         bit i = source i enabled (R/W)
 *   +0x200004    claim/complete read = highest-priority pending+enabled source id
 *                               (and clears its pending edge-latch); write id =
 *                               complete (re-arms that source).
 *
 * eip (external interrupt pending) = any enabled source pending with priority>0.
 *
 * MUTANT_PLIC_BUG (compile-time): the claim arbiter picks the LOWEST source id
 * instead of the highest priority — so when two sources fire at once the wrong
 * one is serviced. The two-IRQ fixture catches it.
 */
`default_nettype none

module plic (
    input  wire        clk,
    input  wire        rst,

    input  wire [31:0] wb_adr,
    input  wire [31:0] wb_dat_w,
    input  wire [3:0]  wb_sel,
    input  wire        wb_we,
    input  wire        wb_stb,
    input  wire        wb_cyc,
    output reg  [31:0] wb_dat_r,
    output reg         wb_ack,

    // peripheral interrupt request lines (level-high)
    input  wire        irq_uart,
    input  wire        irq_timer,
    input  wire        irq_gpio,

    // to the core: external interrupt pending
    output wire        eip
);
    localparam integer NSRC = 4;  // index 0 unused + 3 real sources

    reg [2:0]  prio [0:NSRC-1];   // 3-bit priority per source (0 disables)
    reg [NSRC-1:0] enable;
    reg [NSRC-1:0] pending;       // latched pending bits
    reg [2:0]  active_id;         // currently claimed (in-service) source

    // raw request lines, source-indexed (source 0 tied low)
    wire [NSRC-1:0] req = {irq_gpio, irq_timer, irq_uart, 1'b0};
    //                       [3]        [2]        [1]      [0]

    integer i;

    // ---- arbiter: choose the source to claim ----
    // candidate = enabled & pending & priority>0
    wire [NSRC-1:0] cand;
    genvar g;
    generate
        for (g = 0; g < NSRC; g = g + 1) begin : gcand
            assign cand[g] = enable[g] & pending[g] & (prio[g] != 3'd0);
        end
    endgenerate

    assign eip = |cand;

    wire [23:0] off = wb_adr[23:0];
    wire access = wb_cyc & wb_stb & ~wb_ack;
    wire claim_read = access & ~wb_we & (off == 24'h200004);

    reg [2:0] claim_id;
    reg [2:0] best_prio;
    always @* begin
`ifdef MUTANT_PLIC_BUG
        // BUG: pick the LOWEST source id among candidates, ignoring priority.
        // Two simultaneous IRQs -> the lower id wins even if the other has higher
        // priority -> the wrong handler runs.
        claim_id = 3'd0;
        for (i = NSRC-1; i >= 1; i = i - 1)
            if (cand[i]) claim_id = i[2:0];
`else
        // CORRECT: pick the highest-priority candidate; ties break to lowest id.
        claim_id  = 3'd0;
        best_prio = 3'd0;
        for (i = 1; i < NSRC; i = i + 1) begin
            if (cand[i] && (prio[i] > best_prio)) begin
                best_prio = prio[i];
                claim_id  = i[2:0];
            end
        end
`endif
    end

    // claim clears exactly the claimed source's pending bit (one-hot mask)
    wire [NSRC-1:0] claim_clear =
        (claim_read && claim_id != 3'd0) ? ({{(NSRC-1){1'b0}}, 1'b1} << claim_id)
                                         : {NSRC{1'b0}};

    // latch a rising request into pending (vectorised — no runtime loop var so no
    // spurious flop is inferred for the loop index); a source stays pending until
    // claimed. req[0] is tied low so source 0 never pends.
    always @(posedge clk) begin
        if (rst) begin
            pending <= {NSRC{1'b0}};
        end else begin
            pending <= (pending | req) & ~claim_clear;
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            enable    <= {NSRC{1'b0}};
            active_id <= 3'd0;
            prio[0]   <= 3'd0;
            prio[1]   <= 3'd0;
            prio[2]   <= 3'd0;
            prio[3]   <= 3'd0;
            wb_ack    <= 1'b0;
            wb_dat_r  <= 32'd0;
        end else begin
            wb_ack <= access;

            if (access & wb_we) begin
                // priority writes: 0x0004,0x0008,0x000C -> sources 1,2,3
                case (off)
                    24'h000004: prio[1] <= wb_dat_w[2:0];
                    24'h000008: prio[2] <= wb_dat_w[2:0];
                    24'h00000C: prio[3] <= wb_dat_w[2:0];
                    24'h002000: enable  <= wb_dat_w[NSRC-1:0];
                    24'h200004: active_id <= 3'd0; // complete: clear in-service
                    default: ;
                endcase
            end

            if (claim_read) active_id <= claim_id;

            // read mux
            case (off)
                24'h000004: wb_dat_r <= {29'd0, prio[1]};
                24'h000008: wb_dat_r <= {29'd0, prio[2]};
                24'h00000C: wb_dat_r <= {29'd0, prio[3]};
                24'h001000: wb_dat_r <= {{(32-NSRC){1'b0}}, pending};
                24'h002000: wb_dat_r <= {{(32-NSRC){1'b0}}, enable};
                24'h200004: wb_dat_r <= {29'd0, claim_id};
                default:    wb_dat_r <= 32'd0;
            endcase
        end
    end

    wire _unused = &{wb_adr[31:24], wb_sel, wb_dat_w[31:3], active_id, 1'b0};

endmodule

`default_nettype wire
