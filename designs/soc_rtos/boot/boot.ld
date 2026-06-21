/*
 * boot.ld — linker script for the S-3 first-stage bootloader.
 *
 * The bootloader lives in the on-chip boot ROM at 0x0000_0000 (the reset vector).
 * It is position-fixed code: it runs from ROM, uses a tiny stack at the top of
 * the boot ROM window, and copies the application from QSPI flash into QSPI PSRAM
 * before jumping. The boot ROM is 1 KiB (256 words); the bootloader is far
 * smaller, so the stack lives just below the ROM top.
 *
 * No .data/.bss in the bootloader (it is -ffreestanding, no globals needing init);
 * any rodata folds into .text. ROM is read-only, so the bootloader must not write
 * to its own image — it only writes to the PSRAM window.
 */
OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    ROM (rx) : ORIGIN = 0x00000000, LENGTH = 0x00000400   /* 1 KiB boot ROM */
}

_boot_stack_top = 0x000003F0;   /* tiny stack near the top of the boot ROM window */

SECTIONS {
    .text 0x00000000 : {
        KEEP(*(.text.init))
        *(.text*)
        *(.rodata*)
        *(.srodata*)
    } > ROM

    /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.data*) *(.bss*) *(.sdata*) *(.sbss*) }
}
