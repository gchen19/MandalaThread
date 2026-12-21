/*
 * portasm.S — PicoRV32 IRQ trampoline + first-task launch for the FreeRTOS port.
 *
 * PicoRV32 IRQ ABI (ADR D-015): on any unmasked interrupt the core vectors to
 * PROGADDR_IRQ with
 *     q0 = the interrupted PC (where retirq returns to)
 *     q1 = the pending-IRQ bitmap
 * and the x-register file UNTOUCHED (the core saves nothing automatically). The
 * handler must therefore save the full integer context itself, may run C, then
 * `retirq` to restore PC and re-enable interrupts.
 *
 * Context-switch model. We save the full 31-register context + the interrupted PC
 * (from q0) onto the running task's stack, store the resulting SP into the first
 * word of the current TCB (*pxCurrentTCB == pxTopOfStack), call the C dispatcher
 * (tick + optional vTaskSwitchContext), then reload SP from *pxCurrentTCB and
 * restore the (possibly different) task's context. The saved-frame layout matches
 * pxPortInitialiseStack() in port.c exactly.
 *
 * Stack frame (offsets from the saved SP, low address = offset 0):
 *   0:  pc (interrupted PC, i.e. q0 / task entry)
 *   4:  ra(x1)  8: t0  12: t1  16: t2  20: s0  24: s1  28: a0 32: a1 36: a2
 *   40: a3 44: a4 48: a5 52: a6 56: a7 60: s2 64: s3 68: s4 72: s5 76: s6
 *   80: s7 84: s8 88: s9 92: s10 96: s11 100: t3 104: t4 108: t5 112: t6
 *   116: gp(x3) 120: tp(x4)
 *   => 31 words + pc = 32 words = 128 bytes. (sp(x2) is *pxCurrentTCB itself.)
 *
 * Provenance: original to MandalaThread. The custom IRQ opcodes are the public-domain
 * picorv32 firmware/custom_ops.S macros (see designs/rv32_core/fw/custom_ops.S).
 */
#include "custom_ops.S"

    .equ CONTEXT_SIZE, 128

    .section .text.irq
    .global irq_entry          /* placed at PROGADDR_IRQ by the linker */
    .global xPortStartFirstTask
    .extern xPortIrqDispatch   /* C: BaseType_t? returns nothing; updates pxCurrentTCB */
    .extern pxCurrentTCB

/* ------------------------------------------------------------------------- */
/* IRQ entry: save context, dispatch, restore (possibly switched) context.   */
/* ------------------------------------------------------------------------- */
irq_entry:
    /* make room and save the full integer context onto the current stack */
    addi sp, sp, -CONTEXT_SIZE

    sw   ra,   4(sp)
    sw   t0,   8(sp)
    sw   t1,  12(sp)
    sw   t2,  16(sp)
    sw   s0,  20(sp)
    sw   s1,  24(sp)
    sw   a0,  28(sp)
    sw   a1,  32(sp)
    sw   a2,  36(sp)
    sw   a3,  40(sp)
    sw   a4,  44(sp)
    sw   a5,  48(sp)
    sw   a6,  52(sp)
    sw   a7,  56(sp)
    sw   s2,  60(sp)
    sw   s3,  64(sp)
    sw   s4,  68(sp)
    sw   s5,  72(sp)
    sw   s6,  76(sp)
    sw   s7,  80(sp)
    sw   s8,  84(sp)
    sw   s9,  88(sp)
    sw   s10, 92(sp)
    sw   s11, 96(sp)
    sw   t3, 100(sp)
    sw   t4, 104(sp)
    sw   t5, 108(sp)
    sw   t6, 112(sp)
    /* gp(x3)/tp(x4) are NOT saved/restored: gp is a program-global invariant set
       once at startup, tp is unused. Saving them would clobber gp with the zeroed
       slot of a freshly-initialised task frame. */

    /* save the interrupted PC (q0) at offset 0 so we can resume exactly here */
    picorv32_getq_insn(t0, q0)
    sw   t0, 0(sp)

    /* store this task's SP into *pxCurrentTCB (TCB.pxTopOfStack is the 1st word) */
    lui  t1, %hi(pxCurrentTCB)
    addi t1, t1, %lo(pxCurrentTCB)
    lw   t2, 0(t1)             /* t2 = pxCurrentTCB */
    sw   sp, 0(t2)             /* *pxCurrentTCB = sp */

    /* a0 = pending-IRQ bitmap (q1) for the dispatcher */
    picorv32_getq_insn(a0, q1)
    /* run on a known-good interrupt stack? PicoRV32 keeps masking IRQs while in
       the handler, so reusing the task stack is safe (no re-entrancy). */
    call xPortIrqDispatch     /* may change pxCurrentTCB (context switch) */

    /* reload SP from the (possibly new) current task's TCB */
    lui  t1, %hi(pxCurrentTCB)
    addi t1, t1, %lo(pxCurrentTCB)
    lw   t2, 0(t1)
    lw   sp, 0(t2)            /* sp = *pxCurrentTCB */

    /* restore the resume PC into q0 (retirq jumps there) */
    lw   t0, 0(sp)
    picorv32_setq_insn(q0, t0)

    /* restore the integer context */
    lw   ra,   4(sp)
    lw   t0,   8(sp)
    lw   t1,  12(sp)
    lw   t2,  16(sp)
    lw   s0,  20(sp)
    lw   s1,  24(sp)
    lw   a0,  28(sp)
    lw   a1,  32(sp)
    lw   a2,  36(sp)
    lw   a3,  40(sp)
    lw   a4,  44(sp)
    lw   a5,  48(sp)
    lw   a6,  52(sp)
    lw   a7,  56(sp)
    lw   s2,  60(sp)
    lw   s3,  64(sp)
    lw   s4,  68(sp)
    lw   s5,  72(sp)
    lw   s6,  76(sp)
    lw   s7,  80(sp)
    lw   s8,  84(sp)
    lw   s9,  88(sp)
    lw   s10, 92(sp)
    lw   s11, 96(sp)
    lw   t3, 100(sp)
    lw   t4, 104(sp)
    lw   t5, 108(sp)
    lw   t6, 112(sp)
    /* gp/tp deliberately not restored (see the save path). */

    addi sp, sp, CONTEXT_SIZE

    /* return from interrupt: restore PC from q0 and re-enable IRQs */
    picorv32_retirq_insn()

/* ------------------------------------------------------------------------- */
/* xPortStartFirstTask: load the first task's context and "return" into it.   */
/* Called once from xPortStartScheduler with IRQs masked. It loads SP from     */
/* *pxCurrentTCB, restores the context pxPortInitialiseStack laid down, and    */
/* jumps to the task entry with IRQs enabled (via maskirq=0 then jr).          */
/* ------------------------------------------------------------------------- */
xPortStartFirstTask:
    lui  t1, %hi(pxCurrentTCB)
    addi t1, t1, %lo(pxCurrentTCB)
    lw   t2, 0(t1)
    lw   sp, 0(t2)            /* sp = *pxCurrentTCB (first task's saved frame) */

    /* restore the full integer context the init frame laid down */
    lw   ra,   4(sp)
    lw   t1,  12(sp)
    lw   t2,  16(sp)
    lw   s0,  20(sp)
    lw   s1,  24(sp)
    lw   a0,  28(sp)
    lw   a1,  32(sp)
    lw   a2,  36(sp)
    lw   a3,  40(sp)
    lw   a4,  44(sp)
    lw   a5,  48(sp)
    lw   a6,  52(sp)
    lw   a7,  56(sp)
    lw   s2,  60(sp)
    lw   s3,  64(sp)
    lw   s4,  68(sp)
    lw   s5,  72(sp)
    lw   s6,  76(sp)
    lw   s7,  80(sp)
    lw   s8,  84(sp)
    lw   s9,  88(sp)
    lw   s10, 92(sp)
    lw   s11, 96(sp)
    lw   t3, 100(sp)
    lw   t4, 104(sp)
    lw   t5, 108(sp)
    lw   t6, 112(sp)
    /* gp/tp deliberately not restored (see irq_entry). */

    /* t0 = task entry PC (offset 0); t0's own slot at offset 8 is don't-care
       for a fresh task. Load pc last so nothing clobbers it. */
    lw   t0, 0(sp)
    addi sp, sp, CONTEXT_SIZE

    /* enable interrupts (mask = 0) and jump to the task entry */
    li   t6, 0
    picorv32_maskirq_insn(zero, t6)
    jr   t0
