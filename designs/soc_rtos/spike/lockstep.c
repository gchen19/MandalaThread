/*
 * lockstep.c — a deterministic standard-RV32IM program for the S-4 (b) Spike
 * instruction-lockstep co-sim. It uses ONLY base RV32IM (no PicoRV32 custom IRQ
 * opcodes, no MMIO), so it executes identically on the PicoRV32 core and on the
 * Spike ISA model — the lockstep oracle compares the two PC traces retire-by-
 * retire and reports the first divergence (Arc O-3's first-divergence pattern at
 * ISA granularity).
 *
 * The work mixes add/mul/div/rem/shift/branch so a real ISA divergence (e.g. a
 * mis-decoded mulh) shows up as a control-flow or stored-result difference. The
 * final result is written to a fixed RAM word (RESULT_ADDR) and the program spins
 * at a known PC (the harness stops the trace there).
 *
 * Linked at 0x8000_0000 (lockstep.ld) — Spike's DRAM base; the cocotb core
 * harness (lockstep_top) windows its flop RAM there too. _start is a naked asm
 * stub that sets the stack pointer FIRST (before any compiler-generated prologue
 * touches the stack), then calls run().
 *
 * Provenance: original to MandalaThread.
 */

#define RAM_BASE     0x80000000u
#define RESULT_ADDR  ( RAM_BASE + 0x0FF0u )   /* near the top of the 4 KiB RAM */

static unsigned compute(void)
{
    unsigned acc = 0xC0FFEEu;
    for (unsigned i = 1; i <= 64; i++) {
        unsigned m = i * 2654435761u;       /* mul */
        acc ^= m;
        acc += (acc << 5) | (acc >> 27);    /* shifts + add (rotate-ish) */
        if (i & 1)
            acc -= (m >> 3);
        else
            acc += (m / (i + 1));           /* div */
        acc ^= (m % (i + 7));               /* rem */
        if ((acc & 0xF) == 0)
            acc = acc * 3 + 1;
    }
    return acc;
}

/* run() — does the work and spins. Called by the _start asm stub once sp is set. */
void run(void) __attribute__((noreturn, used));
void run(void)
{
    unsigned r = compute();
    *(volatile unsigned *)RESULT_ADDR = r;
    *(volatile unsigned *)(RESULT_ADDR - 4) = 0xDEADBEEFu;   /* completion marker */

    for (;;) {
        __asm volatile ("nop");
    }
}

/* _start — naked entry: set sp to the top of RAM, then jump to run(). No prologue
 * runs before sp is valid (the compiler would otherwise spill to a bad sp). */
void _start(void) __attribute__((naked, section(".text.init"), used));
void _start(void)
{
    __asm volatile (
        "li   sp, 0x80000FE0\n"
        "jal  run\n"
    );
}
