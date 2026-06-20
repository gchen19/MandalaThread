/*
 * two_irq — PLIC priority arbitration: two simultaneous IRQs, the higher-priority
 * one must be serviced first.
 *
 * The system timer (PLIC source 2) is given HIGHER priority than the UART (source
 * 1). To make the race DETERMINISTIC, the firmware arms both sources with the
 * PLIC *disabled*, polls the PLIC pending register until BOTH are latched pending,
 * and only then enables them in the PLIC — so both become claimable in the very
 * same instant and the first claim is purely an arbitration decision.
 *
 *   correct PLIC          -> claims TIMER (id 2) first (higher priority)
 *   MUTANT_PLIC_BUG PLIC  -> claims UART  (id 1) first (lowest id, ignores prio)
 *
 * tw_result records the FIRST claimed source id; the two-IRQ fixture asserts it
 * is TIMER on the clean DUT and catches UART on the mutant.
 */
#include "soc.h"

volatile uint32_t tw_result;
volatile uint32_t tw_done;

static volatile int first_seen;

uint32_t *irq(uint32_t *regs, uint32_t irqs) {
    (void)regs;
    if (irqs & IRQ_EIP) {
        uint32_t id = PLIC_CLAIM;
        if (!first_seen) {
            first_seen = 1;
            tw_result = id;       /* the first serviced source id */
            tw_done = 1;
            tw_finish(id);
        }
        /* service: silence the underlying peripheral so it stops re-asserting */
        if (id == PLIC_SRC_TIMER) { TMR_CTRL = 0; TMR_STATUS = 1; }
        if (id == PLIC_SRC_UART)  { (void)UART_DATA; }
        PLIC_CLAIM = id;          /* complete */
    }
    return regs;
}

int main(void) {
    tw_result = 0x7F;
    tw_done = 0;
    first_seen = 0;
    tw_gpio_init();

    /* priorities: TIMER higher than UART */
    PLIC_PRIO(PLIC_SRC_TIMER) = 7;
    PLIC_PRIO(PLIC_SRC_UART)  = 1;
    PLIC_ENABLE = 0;                 /* keep PLIC gated while we arm both */

    UART_CTRL = 1;                   /* UART RX irq on (feeds PLIC pending) */

    /* one-shot timer; it will expire and latch PLIC source 2 pending */
    TMR_RELOAD = 40;
    TMR_CTRL = 0x1 | 0x4;            /* EN | IEN, one-shot */

    /* wait until BOTH sources are pending at the PLIC (the TB shifts in a UART
     * byte concurrently; the timer expires on its own). */
    const uint32_t both = (1u << PLIC_SRC_TIMER) | (1u << PLIC_SRC_UART);
    while ((PLIC_PENDING & both) != both) { /* spin */ }

    /* both pending simultaneously -> enable them together -> one external IRQ */
    PLIC_ENABLE = both;

    for (;;) { /* spin; ISR records the arbitration result */ }
}
