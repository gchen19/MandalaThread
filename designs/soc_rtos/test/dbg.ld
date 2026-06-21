OUTPUT_ARCH(riscv)
ENTRY(_start)
MEMORY { RAM (rwx) : ORIGIN = 0x00000000, LENGTH = 0x00004000 }
_stack_top = 0x00004000;
SECTIONS {
    .text 0x00000000 : {
        KEEP(*(.text.init)) *(.text.irq) *(.text*) *(.rodata*) *(.srodata*)
    } > RAM
    . = ALIGN(8); __global_pointer$ = . + 0x400;
    .data : { *(.data*) *(.sdata*) } > RAM
    .bss : { _bss_start = .; *(.bss*) *(.sbss*) *(COMMON) _bss_end = .; } > RAM
    _end = .;
    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
