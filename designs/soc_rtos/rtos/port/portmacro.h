/*
 * portmacro.h — FreeRTOS port layer for the PicoRV32 IRQ ABI (SoC Arc S-4).
 *
 * PicoRV32 does NOT implement the standard RISC-V trap CSRs (mstatus/mtvec/
 * mepc/mcause) — it uses its own IRQ ABI (ADR D-015): a fixed interrupt entry at
 * PROGADDR_IRQ, the pending-IRQ bitmap delivered in q1, the interrupted PC in q0,
 * `retirq` to return + re-enable, and `maskirq` to set the IRQ mask. The stock
 * FreeRTOS GCC/RISC-V port (portable/GCC/RISC-V) is therefore UNUSABLE here: it
 * uses `csrc/csrs mstatus,8`, `ecall`, and `mret`, none of which PicoRV32 has.
 *
 * This port re-implements the small port contract against PicoRV32 primitives:
 *   - portDISABLE/ENABLE_INTERRUPTS -> picorv32 maskirq (mask all / unmask)
 *   - portYIELD -> raise the CLINT machine-software interrupt (msi), the yield
 *     doorbell; the IRQ entry then performs the context switch.
 *   - the timer tick (CLINT mti) drives preemption via xTaskIncrementTick.
 *
 * Provenance: original to MandalaThread (the port layer); the FreeRTOS-Kernel core
 * (tasks.c/list.c/queue.c/heap_4.c/include) is vendored upstream, MIT — see
 * rtos/FreeRTOS-Kernel/LICENSE.md and rtos/PROVENANCE.md.
 */
#ifndef PORTMACRO_H
#define PORTMACRO_H

#ifdef __cplusplus
extern "C" {
#endif

/* ---- type definitions ---- */
#define portCHAR          char
#define portFLOAT         float
#define portDOUBLE        double
#define portLONG          long
#define portSHORT         short
#define portSTACK_TYPE    uint32_t
#define portBASE_TYPE     long

typedef portSTACK_TYPE   StackType_t;
typedef long             BaseType_t;
typedef unsigned long    UBaseType_t;
typedef uint32_t         TickType_t;

#define portMAX_DELAY            ( TickType_t ) 0xffffffffUL
#define portTICK_TYPE_IS_ATOMIC  1

/* ---- architecture specifics ---- */
#define portSTACK_GROWTH      ( -1 )
#define portTICK_PERIOD_MS    ( ( TickType_t ) 1000 / configTICK_RATE_HZ )
#define portBYTE_ALIGNMENT    16

/* ---- PicoRV32 IRQ-mask critical sections ----
 * maskirq sets the IRQ mask (1 = masked). port.c provides the helpers; the mask
 * primitives are plain function calls so the nesting count lives in C. */
void vPortEnterCritical( void );
void vPortExitCritical( void );
UBaseType_t ulPortSetInterruptMask( void );
void vPortClearInterruptMask( UBaseType_t uxMask );

#define portDISABLE_INTERRUPTS()   ( void ) ulPortSetInterruptMask()
#define portENABLE_INTERRUPTS()    vPortClearInterruptMask( 0 )
#define portENTER_CRITICAL()       vPortEnterCritical()
#define portEXIT_CRITICAL()        vPortExitCritical()

#define portSET_INTERRUPT_MASK_FROM_ISR()        ulPortSetInterruptMask()
#define portCLEAR_INTERRUPT_MASK_FROM_ISR( x )   vPortClearInterruptMask( x )

/* ---- yield ----
 * Raise the CLINT machine-software interrupt; the IRQ entry sees it pending and
 * switches context. vPortYield() is in port.c (it pokes the CLINT MSIP reg). */
void vPortYield( void );
#define portYIELD()                vPortYield()
#define portEND_SWITCHING_ISR( xSwitchRequired ) \
    do { if( ( xSwitchRequired ) != pdFALSE ) { xPortNeedSwitch = 1; } } while( 0 )
#define portYIELD_FROM_ISR( x )    portEND_SWITCHING_ISR( x )

extern volatile uint32_t xPortNeedSwitch;

/* ---- task function macros ---- */
#define portTASK_FUNCTION_PROTO( vFunction, pvParameters ) \
    void vFunction( void * pvParameters )
#define portTASK_FUNCTION( vFunction, pvParameters ) \
    void vFunction( void * pvParameters )

#define portNOP()    __asm volatile ( "nop" )

#ifdef __cplusplus
}
#endif

#endif /* PORTMACRO_H */
