/*
 * app.ld — linker script for the S-4 RTOS application (runs from external QSPI
 * PSRAM at 0x0300_0000). The bootloader (S-3, reused verbatim) copies the flat
 * image here and jumps to _start.
 *
 * The PSRAM window is sized generously (192 KiB) to hold the FreeRTOS kernel +
 * the 6 KiB heap (task stacks come from the heap) + the BSS. The QSPI PSRAM model
 * (test/qspi_models.py) is a sparse word store addressed by a 24-bit offset, so
 * the window is bounded only by the linker, not the part.
 *
 * The image header (magic/entry/load/length) is NOT part of this ELF; bin2img.py
 * prepends it, pointing ENTRY/LOAD at 0x0300_0000.
 */
OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    PSRAM (rwx) : ORIGIN = 0x03000000, LENGTH = 0x00030000   /* 192 KiB */
}

_stack_top = 0x03000000 + 0x00030000;     /* top of the PSRAM window */

SECTIONS {
    .text 0x03000000 : {
        KEEP(*(.text.init))      /* _start + IRQ vector first, at 0x0300_0000 */
        *(.text.irq)             /* irq_entry trampoline */
        *(.text*)
        *(.rodata*)
        *(.srodata*)
    } > PSRAM

    . = ALIGN(8);
    __global_pointer$ = . + 0x400;

    .data : {
        *(.data*)
        *(.sdata*)
    } > PSRAM

    .bss : {
        _bss_start = .;
        *(.bss*)
        *(.sbss*)
        *(COMMON)
        _bss_end = .;
    } > PSRAM

    _end = .;

    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
