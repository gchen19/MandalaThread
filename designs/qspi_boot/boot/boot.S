/*
 * boot.S — S-3 first-stage bootloader (lives in the on-chip boot ROM).
 *
 * At reset the core fetches here (PROGADDR_RESET = 0x0000_0000). The bootloader:
 *   1. reads the application image header from the QSPI FLASH window,
 *   2. verifies the magic word,
 *   3. copies `length` bytes of payload from flash into the QSPI PSRAM window,
 *   4. jumps to the application entry point in PSRAM.
 *
 * It is written entirely in assembly using only registers (NO stack, NO .data),
 * because the boot ROM is read-only and there is no writable on-chip RAM before
 * PSRAM is populated — every load is from flash/ROM, every store is to PSRAM.
 *
 * Flash image header (big-endian-agnostic: the flash model + controller assemble
 * 32-bit words; bin2img.py writes them so a 32-bit load returns these values):
 *   flash[0x00] = MAGIC   (0x54574231 = "TWB1")
 *   flash[0x04] = ENTRY   (PSRAM address to jump to, e.g. 0x03000000)
 *   flash[0x08] = LOAD    (PSRAM address to copy into, e.g. 0x03000000)
 *   flash[0x0C] = LENGTH  (payload byte count, multiple of 4)
 *   flash[0x10] = payload (word 0), flash[0x14] = payload (word 1), ...
 *
 * MUTANT_BOOT_COPY (compile-time): the copy length is corrupted (LENGTH+4 extra
 * AND a wrong source offset) so the wrong region is copied -> the banner is
 * garbled / the application faults; the boot test fails at the first wrong byte.
 *
 * Provenance: original to MandalaThread.
 */

    .equ FLASH_BASE,  0x02000000
    .equ PSRAM_BASE,  0x03000000
    .equ MAGIC,       0x54574231      /* "TWB1" */

    .equ HDR_MAGIC,   0x00
    .equ HDR_ENTRY,   0x04
    .equ HDR_LOAD,    0x08
    .equ HDR_LENGTH,  0x0C
    .equ HDR_PAYLOAD, 0x10

    /* GPIO done/heartbeat for an observable "boot failed" state */
    .equ GPIO_DIR,    0x10000000
    .equ GPIO_OUT,    0x10000004

    .section .text.init
    .global _start

_start:
    /* base pointer to the flash header */
    li   t0, FLASH_BASE

    /* enable GPIO outputs so a boot-fault state is observable */
    li   t6, GPIO_DIR
    li   t5, 0xFF
    sw   t5, 0(t6)

    /* 1. read + verify the magic */
    lw   t1, HDR_MAGIC(t0)
    li   t2, MAGIC
    bne  t1, t2, boot_fail

    /* 2. read header fields */
    lw   a0, HDR_ENTRY(t0)            /* a0 = entry point (in PSRAM) */
    lw   a1, HDR_LOAD(t0)             /* a1 = load address (in PSRAM) */
    lw   a2, HDR_LENGTH(t0)           /* a2 = payload length in bytes */

    /* source = flash payload start, dest = load address */
    addi t3, t0, HDR_PAYLOAD         /* t3 = flash source pointer */
    mv   t4, a1                       /* t4 = PSRAM dest pointer */

#ifdef MUTANT_BOOT_COPY
    /* BUG: shift the source by one word and pad the length, so the wrong region
     * is copied into PSRAM -> the entry word / banner string is off-by-one-word,
     * the app jumps into garbage / prints a garbled banner. Caught at the first
     * wrong byte by the (clean,mutant) oracle. */
    addi t3, t3, 4
    addi a2, a2, 4
#endif

    /* 3. word copy loop: while (len > 0) *dest++ = *src++; len -= 4; */
copy_loop:
    blez a2, copy_done
    lw   t1, 0(t3)                    /* load word from flash (slow QSPI read) */
    sw   t1, 0(t4)                    /* store word to PSRAM (slow QSPI write) */
    addi t3, t3, 4
    addi t4, t4, 4
    addi a2, a2, -4
    j    copy_loop
copy_done:

    /* 4. jump to the application entry in PSRAM */
    jr   a0

    /* never returns; if the app returns it falls through to a spin */
hang:
    j    hang

boot_fail:
    /* signal a boot fault on GPIO: DONE(bit7)=0, low bits = 0x7F sentinel, and
     * spin. The testbench sees no valid DONE and reports a boot failure. */
    li   t6, GPIO_OUT
    li   t5, 0x7F
    sw   t5, 0(t6)
1:  j    1b
