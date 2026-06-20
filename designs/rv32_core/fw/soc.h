/*
 * soc.h — memory map + helpers for the S-2 SoC firmware (mirrors rv32_bus.v,
 * clint.v, plic.v, gpio.v, mtimer.v, uart_rx.v, pwrmgt.v).
 */
#ifndef SOC_H
#define SOC_H
#include <stdint.h>

#define REG(a) (*(volatile uint32_t *)(a))

/* ---- GPIO @ 0x1000_0000 ---- */
#define GPIO_DIR    REG(0x10000000)
#define GPIO_OUT    REG(0x10000004)
#define GPIO_IN     REG(0x10000008)
#define GPIO_IEN    REG(0x1000000C)
#define GPIO_ISTAT  REG(0x10000010)

/* ---- system timer @ 0x1001_0000 ---- */
#define TMR_CTRL    REG(0x10010000)   /* [0]EN [1]RELOAD [2]IEN */
#define TMR_RELOAD  REG(0x10010004)
#define TMR_COUNT   REG(0x10010008)
#define TMR_STATUS  REG(0x1001000C)   /* [0]expired W1C */

/* ---- UART-RX @ 0x1002_0000 ---- */
#define UART_DATA   REG(0x10020000)
#define UART_STATUS REG(0x10020004)   /* [0]rx-ready */
#define UART_CTRL   REG(0x10020008)   /* [0]ien */

/* ---- power mgmt @ 0x1003_0000 ---- */
#define PWR_CLKEN   REG(0x10030000)   /* [0]gpio [1]timer [2]uart */
#define PWR_SLEEP   REG(0x10030004)   /* [0]deepsleep request (WFI) */

/* ---- PLIC @ 0x0C00_0000 ---- */
#define PLIC_PRIO(i)  REG(0x0C000000 + 4*(i))   /* i=1..3 */
#define PLIC_PENDING  REG(0x0C001000)
#define PLIC_ENABLE   REG(0x0C002000)
#define PLIC_CLAIM    REG(0x0C200004)
#define PLIC_SRC_UART  1
#define PLIC_SRC_TIMER 2
#define PLIC_SRC_GPIO  3

/* ---- CLINT @ 0x1100_0000 ---- */
#define CLINT_MSIP        REG(0x11000000)
#define CLINT_MTIMECMP_LO REG(0x11004000)
#define CLINT_MTIMECMP_HI REG(0x11004004)
#define CLINT_MTIME_LO    REG(0x1100BFF8)
#define CLINT_MTIME_HI    REG(0x1100BFFC)

/* PicoRV32 IRQ line assignment (mirrors rv32_soc.v irq assembly) */
#define IRQ_MTI  (1u << 3)   /* CLINT machine timer */
#define IRQ_EIP  (1u << 4)   /* PLIC external */
#define IRQ_MSI  (1u << 5)   /* CLINT machine software */

/* a "done" marker the testbench polls: written to a fixed scratch word at the
 * very top of RAM (the linker reserves it just below the stack). */
extern volatile uint32_t tw_result;   /* result/heartbeat the TB reads */
extern volatile uint32_t tw_done;     /* set non-zero when the test finishes */

/* The cocotb gate observes firmware progress on the GPIO output pins (uo_out),
 * which works identically in RTL and gate-level sim without peeking internal
 * RAM. Convention on uo_out[7:0]:
 *   bit7    = DONE flag
 *   bit[6:0]= the 7-bit result/heartbeat
 * tw_publish() mirrors tw_result onto the pins; tw_finish() sets DONE too. */
static inline void tw_gpio_init(void) { GPIO_DIR = 0xFF; }
static inline void tw_publish(uint32_t r) { GPIO_OUT = (r & 0x7F); }
static inline void tw_finish(uint32_t r) { GPIO_OUT = 0x80 | (r & 0x7F); }

#endif
