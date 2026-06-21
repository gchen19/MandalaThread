/*
 * lockstep.ld — link the S-4 (b) lockstep program into a flat 4 KiB RAM at 0x0.
 * Both the cocotb core harness (dp_ram preloaded via $readmemh) and Spike (-m
 * 0x0:0x1000) use the same image, so the executed-PC streams can be compared.
 */
/* Linked at 0x8000_0000 — Spike's default DRAM base. The cocotb core harness
 * (lockstep_top, PROGADDR_RESET=0x8000_0000) preloads the same image into a flop
 * RAM windowed there, so the two executed-PC streams compare identically. */
OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    RAM (rwx) : ORIGIN = 0x80000000, LENGTH = 0x00001000   /* 4 KiB */
}

SECTIONS {
    .text 0x80000000 : {
        KEEP(*(.text.init))
        *(.text*)
        *(.rodata*)
        *(.srodata*)
    } > RAM

    .data : { *(.data*) *(.sdata*) } > RAM
    .bss  : { *(.bss*) *(.sbss*) *(COMMON) } > RAM

    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
