/*
 * clkgate — WFI / deep-sleep core clock gate (SoC Arc S-6, decision D-013).
 *
 * The achievable, honest CPU power state: an architectural CLOCK GATE on the
 * core's clock, entered by the RTOS idle hook and woken by an interrupt. We keep
 * the vendored PicoRV32 UNMODIFIED, so WFI is expressed as a memory-mapped
 * doorbell (the pwrmgt SLEEP write) rather than a decoded WFI opcode:
 *
 *   1. The idle hook writes pwrmgt.SLEEP -> deepsleep_req = 1.
 *   2. While deepsleep_req && no interrupt is pending, this module GATES the core
 *      clock (core_clk stops toggling) -> the core (and its switching power) halt.
 *   3. Any pending interrupt (timer/soft/external) sets `wake` -> the gate opens,
 *      the core resumes on the next edge, the trap fires, and the request clears.
 *
 * The gate is built from an integrated-clock-gating latch primitive (icg) so
 * OpenROAD recognises and maps it to a sky130 ICG cell at signoff (the S-6
 * acceptance: ICG insertion stays clean through signoff). The latch-based enable
 * is glitch-free (enable sampled while clk is low).
 *
 * MUTANT_WAKE_GATED: the wake term is ANDed out of the gate enable, so a pending
 * interrupt can NOT reopen the gate -> the core sleeps forever (the fatal S-6
 * bug). The wake-latency fixture catches it as a timeout.
 * MUTANT_GATE_INVERT: the gate enable is inverted, so the clock runs exactly when
 * it should stop and stops when it should run -> no real power state; the
 * "toggles cease while asleep" assertion fails.
 */
`default_nettype none

module clkgate (
    input  wire clk,           // free-running source clock
    input  wire rst,
    input  wire sleep_req,     // deep-sleep / WFI request (from pwrmgt)
    input  wire irq_pending,   // any interrupt pending -> wake
    output wire core_clk,      // gated clock to the core
    output wire asleep         // status: core clock currently gated off
);
    // Gate is CLOSED (clock off) when a sleep is requested and nothing is asking
    // to wake the core. As soon as an interrupt is pending, the gate OPENS.
    wire want_run = ~sleep_req | irq_pending;

`ifdef MUTANT_WAKE_GATED
    // BUG: ignore irq_pending in the run decision -> never wakes.
    wire enable = ~sleep_req;
`elsif MUTANT_GATE_INVERT
    // BUG: inverted enable -> clock runs when it should stop.
    wire enable = ~want_run;
`else
    wire enable = want_run;
`endif

    assign asleep = ~enable;

    // --- integrated clock-gating latch (ICG): sample enable while clk is low ---
    // This is an INTENTIONAL level-sensitive latch — the textbook glitch-free
    // clock gate. OpenROAD maps it to a sky130 ICG cell at signoff (the S-6
    // acceptance). The lint_off is scoped to exactly this construct so the rest
    // of the design stays latch-clean.
    /* verilator lint_off LATCH */
    reg enable_latch;
    always @(*) if (~clk) enable_latch = enable;
    /* verilator lint_on LATCH */
    assign core_clk = clk & enable_latch;

    wire _unused = &{rst, 1'b0};

endmodule

`default_nettype wire
