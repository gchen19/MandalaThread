/*
 * soc.h — memory map + helpers for the S-3 QSPI-boot SoC application firmware
 * (mirrors qspi_boot_bus.v, gpio.v, uart_tx.v).
 */
#ifndef SOC_H
#define SOC_H
#include <stdint.h>

#define REG(a) (*(volatile uint32_t *)(a))

/* ---- GPIO @ 0x1000_0000 ---- */
#define GPIO_DIR    REG(0x10000000)
#define GPIO_OUT    REG(0x10000004)

/* ---- UART-TX @ 0x1002_0000 ---- */
#define UART_DATA   REG(0x10020000)   /* write a byte to transmit */
#define UART_STATUS REG(0x10020004)   /* bit0 BUSY */

/* The cocotb gate observes boot/run progress two ways:
 *   - the UART banner bytes decoded off the serial line (the primary oracle), and
 *   - GPIO uo_out[7] DONE flag, uo_out[6:0] heartbeat (a coarse done signal).
 */
static inline void gpio_init(void) { GPIO_DIR = 0xFF; }
static inline void gpio_done(uint32_t r) { GPIO_OUT = 0x80 | (r & 0x7F); }

static inline void uart_putc(char c) {
    while (UART_STATUS & 1) { /* wait while BUSY */ }
    UART_DATA = (uint8_t)c;
}
static inline void uart_puts(const char *s) {
    while (*s) uart_putc(*s++);
}

#endif
