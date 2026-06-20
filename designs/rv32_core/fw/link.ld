/*
 * link.ld — linker script for the S-2 firmware. 2 KiB on-chip RAM at 0x0.
 *
 * The flop RAM (no SRAM macro, D-014) is the dominant area, so it is kept just
 * big enough to run the test firmware (largest image ~0.8 KiB) with stack — on
 * the silicon path code/RAM move to external QSPI (S-3/S-5).
 *
 * Fixed, testbench-known scratch words at the top of RAM so the cocotb gate can
 * poll firmware progress without parsing the ELF symbol table (results are also
 * surfaced on GPIO; these are kept for completeness):
 *   tw_result @ 0x0000_07F0   (heartbeat / counter)
 *   tw_done   @ 0x0000_07F4   (non-zero => firmware finished)
 * Stacks live just below. .text starts at 0x0 (reset) with the IRQ vector at
 * 0x10 (PROGADDR_IRQ).
 */
OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    RAM (rwx) : ORIGIN = 0x00000000, LENGTH = 0x000007E0
}

/* fixed scratch the testbench reads */
tw_result      = 0x000007F0;
tw_done        = 0x000007F4;
_stack_top     = 0x000007E0;
_irq_stack_top = 0x00000700;

SECTIONS {
    .text 0x00000000 : {
        KEEP(*(.text.init))
        *(.text*)
        *(.rodata*)
    } > RAM

    .data : {
        *(.data*)
        *(.sdata*)
    } > RAM

    .bss : {
        _bss_start = .;
        *(.bss*)
        *(.sbss*)
        *(COMMON)
        _bss_end = .;
    } > RAM

    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
