/*
 * start.S — reset + PicoRV32 IRQ trap stub for the S-2 firmware.
 *
 * PROGADDR_RESET = 0x0000_0000, PROGADDR_IRQ = 0x0000_0010 (mirrors rv32_soc.v).
 * The reset path jumps over the IRQ vector, sets sp, zeroes bss, calls main().
 * On an interrupt the core jumps to 0x10 with the pending-IRQ bitmap in q1 and
 * the interrupted PC in q0; the stub saves the caller-saved x-regs, calls the C
 * irq() handler (a0=regs ptr unused here, a1=irq bitmap), restores, retirq.
 *
 * Layout note: the .text must start exactly at 0x0 and the vector at 0x10, so the
 * reset entry is padded to 16 bytes (4 instructions) before irq_vec.
 */
#include "custom_ops.S"

    .section .text.init
    .global _start
    .global irq

_start:
    /* 0x00: reset entry. Jump past the IRQ vector to the real startup. */
    j _startup
    nop
    nop
    nop

    /* 0x10: PROGADDR_IRQ — interrupt entry. */
irq_vec:
    /* save sp/ra into the irq save area via q-regs (q0=PC, q1=irqs preserved). */
    picorv32_setq_insn(q2, ra)
    picorv32_setq_insn(q3, sp)

    /* establish an IRQ stack (separate from the main stack top) */
    lui sp, %hi(_irq_stack_top)
    addi sp, sp, %lo(_irq_stack_top)

    /* save caller-saved registers we may clobber in C */
    addi sp, sp, -64
    sw t0,  0(sp)
    sw t1,  4(sp)
    sw t2,  8(sp)
    sw a0, 12(sp)
    sw a1, 16(sp)
    sw a2, 20(sp)
    sw a3, 24(sp)
    sw a4, 28(sp)
    sw a5, 32(sp)
    sw t3, 36(sp)
    sw t4, 40(sp)
    sw t5, 44(sp)
    sw t6, 48(sp)

    /* a1 = pending-IRQ bitmap (from q1); a0 = 0 (regs ptr unused) */
    li a0, 0
    picorv32_getq_insn(a1, q1)
    call irq

    lw t0,  0(sp)
    lw t1,  4(sp)
    lw t2,  8(sp)
    lw a0, 12(sp)
    lw a1, 16(sp)
    lw a2, 20(sp)
    lw a3, 24(sp)
    lw a4, 28(sp)
    lw a5, 32(sp)
    lw t3, 36(sp)
    lw t4, 40(sp)
    lw t5, 44(sp)
    lw t6, 48(sp)
    addi sp, sp, 64

    /* restore ra/sp from q-regs and return from interrupt */
    picorv32_getq_insn(ra, q2)
    picorv32_getq_insn(sp, q3)
    picorv32_retirq_insn()

_startup:
    /* set the main stack pointer to top of RAM */
    lui sp, %hi(_stack_top)
    addi sp, sp, %lo(_stack_top)

    /* zero .bss */
    la t0, _bss_start
    la t1, _bss_end
1:  bge t0, t1, 2f
    sw zero, 0(t0)
    addi t0, t0, 4
    j 1b
2:
    /* enable all IRQs (mask = 0 => nothing masked) */
    li t0, 0
    picorv32_maskirq_insn(zero, t0)

    call main

    /* on return, signal "done" and spin */
hang:
    j hang

/* weak default IRQ handler: programs that don't define irq() (e.g. isa_test)
 * fall back to this no-op, so irq_vec always resolves. */
    .weak irq
irq:
    ret
