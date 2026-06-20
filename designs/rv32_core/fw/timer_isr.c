/*
 * timer_isr — CLINT machine-timer ISR increments a counter at the expected rate.
 *
 * Clean gate: arm mtimecmp for a short interval; each timer IRQ bumps tw_result
 * and re-arms mtimecmp; after N ticks set tw_done. The testbench checks that the
 * counter advances at the timer rate (and that traps vector correctly — MUTANT
 * mtvec sends the trap to the wrong address so tw_result never advances).
 */
#include "soc.h"

volatile uint32_t tw_result;
volatile uint32_t tw_done;

#define INTERVAL 200          /* mtime units between ticks */
#define NTICKS   5

static volatile uint32_t ticks;

static void arm_timer(void) {
    uint32_t now = CLINT_MTIME_LO;
    CLINT_MTIMECMP_HI = 0xFFFFFFFF;          /* high word large first (atomic-ish) */
    CLINT_MTIMECMP_LO = now + INTERVAL;
    CLINT_MTIMECMP_HI = 0;
}

/* PicoRV32 IRQ handler: a1 = pending-IRQ bitmap */
uint32_t *irq(uint32_t *regs, uint32_t irqs) {
    (void)regs;
    if (irqs & IRQ_MTI) {
        ticks++;
        tw_result = ticks;
        tw_publish(ticks);
        if (ticks >= NTICKS) {
            CLINT_MTIMECMP_LO = 0;           /* disarm (cmp 0 => masked) */
            CLINT_MTIMECMP_HI = 0;
            tw_done = 1;
            tw_finish(ticks);
        } else {
            arm_timer();
        }
    }
    return regs;
}

int main(void) {
    ticks = 0;
    tw_result = 0;
    tw_done = 0;
    tw_gpio_init();
    arm_timer();
    for (;;) { /* spin; ISR drives progress */ }
}
