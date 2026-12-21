/*
 * start.S — reset + IRQ-vector stub for the S-4 RTOS application (runs from PSRAM).
 *
 * The bootloader (copied verbatim from S-3) jumps to the app ENTRY in PSRAM
 * (0x0300_0000). The PicoRV32 core's PROGADDR_IRQ is set to 0x0300_0010 in
 * soc_rtos.v, so the IRQ vector must sit exactly 16 bytes into the image. Layout:
 *
 *   0x0300_0000  reset entry  -> j _startup  (padded to 16 bytes)
 *   0x0300_0010  IRQ vector   -> j irq_entry (the FreeRTOS port trampoline)
 *
 * irq_entry (portasm.S) saves the full context, runs xPortIrqDispatch, and
 * retirq's — it is too large to inline at 0x10, so the vector is a single jump.
 *
 * Provenance: original to MandalaThread; mirrors designs/rv32_core/fw/start.S.
 */
#include "custom_ops.S"

    .section .text.init
    .global _start
    .global irq_entry

_start:
    /* 0x00: reset entry — jump over the IRQ vector to startup. */
    j _startup
    nop
    nop
    nop

    /* 0x10: PROGADDR_IRQ — vector to the FreeRTOS port IRQ trampoline. */
    j irq_entry
    nop
    nop
    nop

_startup:
    /* provisional stack at the top of the PSRAM app window (FreeRTOS gives each
       task its own stack from the heap; this one is only used until the first
       task launches). */
    lui  sp, %hi(_stack_top)
    addi sp, sp, %lo(_stack_top)

    /* global pointer (relaxation target) */
.option push
.option norelax
    la   gp, __global_pointer$
.option pop

    /* zero .bss */
    la   t0, _bss_start
    la   t1, _bss_end
1:  bge  t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:

    /* IRQs start masked; the FreeRTOS port unmasks when the first task launches. */
    li   t0, 0xFFFFFFFF
    picorv32_maskirq_insn(zero, t0)

    call main

hang:
    j    hang
