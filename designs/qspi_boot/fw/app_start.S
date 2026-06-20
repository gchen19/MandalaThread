/*
 * app_start.S — application reset stub (runs from PSRAM after the bootloader
 * copies the image and jumps to 0x0300_0000).
 *
 * Sets the stack pointer (top of the PSRAM app window), zeroes .bss, calls main().
 * No interrupt vector: the S-3 banner app is non-interrupt-driven (CLINT/PLIC are
 * carried by the S-2 core and reassembled at S-5).
 */
    .section .text.init
    .global _start

_start:
    /* set the stack pointer to the top of the PSRAM app window */
    lui  sp, %hi(_app_stack_top)
    addi sp, sp, %lo(_app_stack_top)

    /* zero .bss */
    la   t0, _bss_start
    la   t1, _bss_end
1:  bge  t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:
    call main

hang:
    j    hang
