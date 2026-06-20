/*
 * hello.c — the S-3 "hello" application. Booted from QSPI flash into QSPI PSRAM
 * by the first-stage bootloader, it runs from PSRAM and prints a UART banner —
 * the S-3 clean oracle ("a UART banner appears at the expected cycle").
 *
 * The banner string is rodata, so it is part of the copied payload: if the
 * bootloader copies the wrong region (MUTANT_BOOT_COPY) the banner is garbled and
 * the testbench catches it at the first wrong byte.
 */
#include "soc.h"

static const char BANNER[] = "TW-BOOT OK\n";

int main(void) {
    gpio_init();
    uart_puts(BANNER);
    gpio_done(0x01);          /* DONE flag + heartbeat 1 */
    for (;;) { /* spin */ }
    return 0;
}
