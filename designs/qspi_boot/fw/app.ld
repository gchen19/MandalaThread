/*
 * app.ld — linker script for the S-3 application ("hello" banner).
 *
 * The application is linked to run from external QSPI PSRAM at 0x0300_0000 — the
 * address the bootloader copies it to and jumps into. Code + rodata (the banner
 * string) + data live contiguously so a single flat payload copy populates them.
 * The stack lives near the top of the first 16 KiB of PSRAM.
 *
 * The image header (magic/entry/load/length) is NOT part of this ELF; bin2img.py
 * prepends it when building the flash image, pointing ENTRY/LOAD at 0x0300_0000.
 */
OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    PSRAM (rwx) : ORIGIN = 0x03000000, LENGTH = 0x00003F00
}

_app_stack_top = 0x03003F00;

SECTIONS {
    .text 0x03000000 : {
        KEEP(*(.text.init))
        *(.text*)
        *(.rodata*)
        *(.srodata*)
    } > PSRAM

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

    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
