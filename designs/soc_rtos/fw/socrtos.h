/*
 * socrtos.h — memory map + IRQ-line layout for the S-4 RTOS SoC (soc_rtos.v).
 *
 * This SoC reuses the S-3 QSPI-boot peripherals (boot ROM, QSPI flash + PSRAM
 * controllers, UART-TX, GPIO) and ADDS a CLINT (clint.v) so the RTOS has a
 * machine-timer preemption tick and a software-interrupt yield doorbell, wired
 * into PicoRV32's irq[31:0] exactly as the S-2 core does (irq[3]=mti, irq[5]=msi).
 *
 * Memory map (mirrors soc_rtos_bus.v):
 *   0x0000_0000  BOOT ROM   on-chip bootloader (reset vector, RO)
 *   0x0200_0000  QSPI FLASH external NOR flash (RTOS image, RO)
 *   0x0300_0000  QSPI PSRAM external PSRAM (RTOS runs here, R/W)
 *   0x1000_0000  GPIO       output pins (task heartbeat / DONE)
 *   0x1002_0000  UART-TX    banner / task console
 *   0x1100_0000  CLINT      mtime / mtimecmp / msip (SiFive layout)
 */
#ifndef SOCRTOS_H
#define SOCRTOS_H
#include <stdint.h>

#define REG( a )    ( *( volatile uint32_t * ) ( a ) )

/* ---- GPIO @ 0x1000_0000 ---- */
#define GPIO_DIR    REG( 0x10000000 )
#define GPIO_OUT    REG( 0x10000004 )

/* ---- UART-TX @ 0x1002_0000 ---- */
#define UART_DATA   REG( 0x10020000 )      /* write a byte to transmit */
#define UART_STATUS REG( 0x10020004 )      /* bit0 BUSY */

/* ---- CLINT @ 0x1100_0000 (SiFive layout, mirrors clint.v) ---- */
#define CLINT_MSIP        REG( 0x11000000 )
#define CLINT_MTIMECMP_LO REG( 0x11004000 )
#define CLINT_MTIMECMP_HI REG( 0x11004004 )
#define CLINT_MTIME_LO    REG( 0x1100BFF8 )
#define CLINT_MTIME_HI    REG( 0x1100BFFC )

/* PicoRV32 IRQ line assignment (mirrors soc_rtos.v irq assembly). */
#define IRQ_MTI  ( 1u << 3 )    /* CLINT machine timer  -> RTOS tick */
#define IRQ_MSI  ( 1u << 5 )    /* CLINT software int   -> yield doorbell */

/* ---- bare GPIO/UART helpers (not RTOS-aware; safe pre-scheduler) ---- */
static inline void gpio_init( void )          { GPIO_DIR = 0xFF; }
static inline void gpio_set( uint32_t v )     { GPIO_OUT = v & 0xFF; }
static inline uint32_t gpio_get( void )       { return GPIO_OUT; }

static inline void uart_putc_raw( char c )
{
    while( UART_STATUS & 1u ) { }
    UART_DATA = ( uint8_t ) c;
}
static inline void uart_puts_raw( const char * s )
{
    while( *s ) { uart_putc_raw( *s++ ); }
}

#endif /* SOCRTOS_H */
