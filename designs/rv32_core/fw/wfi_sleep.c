/*
 * wfi_sleep — WFI / deep-sleep clock gating with wake-on-timer (SoC Arc S-6).
 *
 * The RTOS idle hook drives the core into a clock-gated state by writing the
 * pwrmgt SLEEP register (the memory-mapped WFI doorbell). The clkgate module then
 * stops the core clock until the CLINT timer interrupt fires, which wakes the
 * core (core_clk resumes), the ISR runs, and tw_done is set.
 *
 * Clean gate: the testbench observes core_asleep assert (clock gated) after the
 * SLEEP write, then deassert when the timer IRQ arrives; tw_result counts the
 * wake. MUTANT_WAKE_GATED never wakes (timeout); MUTANT_GATE_INVERT never sleeps
 * (core_asleep wrong).
 */
#include "soc.h"

volatile uint32_t tw_result;
volatile uint32_t tw_done;

static volatile uint32_t woke;

uint32_t *irq(uint32_t *regs, uint32_t irqs) {
    (void)regs;
    if (irqs & IRQ_MTI) {
        woke++;
        tw_result = woke;
        CLINT_MTIMECMP_LO = 0;     /* disarm */
        CLINT_MTIMECMP_HI = 0;
        tw_done = 1;
        tw_finish(woke);
    }
    return regs;
}

int main(void) {
    woke = 0;
    tw_result = 0;
    tw_done = 0;
    tw_gpio_init();

    /* arm the timer to fire while we sleep */
    uint32_t now = CLINT_MTIME_LO;
    CLINT_MTIMECMP_HI = 0;
    CLINT_MTIMECMP_LO = now + 300;

    /* idle hook: request deep sleep (clock gate). The store completes, then the
     * very next core activity is gated off until the timer IRQ wakes us. */
    PWR_SLEEP = 1;

    /* spin after wake (the ISR has already set tw_done) */
    for (;;) { }
}
