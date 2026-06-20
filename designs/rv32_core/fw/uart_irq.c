/*
 * uart_irq — a UART-RX interrupt (via the PLIC external line) wakes the handler.
 *
 * Clean gate: enable the UART RX interrupt and route it through the PLIC; the
 * main loop spins. When the testbench shifts a byte in on the serial line, the
 * UART raises its IRQ -> PLIC -> core external interrupt -> ISR claims the PLIC,
 * reads the byte into tw_result, completes the claim, sets tw_done.
 */
#include "soc.h"

volatile uint32_t tw_result;
volatile uint32_t tw_done;

uint32_t *irq(uint32_t *regs, uint32_t irqs) {
    (void)regs;
    if (irqs & IRQ_EIP) {
        uint32_t id = PLIC_CLAIM;            /* which source? */
        if (id == PLIC_SRC_UART) {
            tw_result = UART_DATA & 0xFF;    /* read clears rx-ready */
            tw_done = 1;
            tw_finish(tw_result);
        }
        PLIC_CLAIM = id;                     /* complete */
    }
    return regs;
}

int main(void) {
    tw_result = 0;
    tw_done = 0;
    tw_gpio_init();
    /* enable UART RX interrupt */
    UART_CTRL = 1;
    /* PLIC: priority for UART source, enable it */
    PLIC_PRIO(PLIC_SRC_UART) = 1;
    PLIC_ENABLE = (1u << PLIC_SRC_UART);
    for (;;) { /* spin; ISR drives progress */ }
}
