/*
 * port.c — FreeRTOS port C layer for the PicoRV32 IRQ ABI (SoC Arc S-4).
 *
 * Implements the small port contract against PicoRV32 primitives (ADR D-015):
 *   - pxPortInitialiseStack: build the initial context frame portasm.S restores.
 *   - xPortStartScheduler:   arm the CLINT tick, launch the first task.
 *   - xPortIrqDispatch:      the C side of the IRQ entry — service the timer tick
 *                            (preemption) and the software-interrupt yield, then
 *                            ask FreeRTOS to pick the next task.
 *   - critical sections / interrupt mask via picorv32 maskirq.
 *   - vPortYield: raise the CLINT machine-software interrupt (msi) doorbell.
 *
 * The CLINT (clint.v, SiFive layout) supplies mtime/mtimecmp (timer tick = mti,
 * picorv32 irq[3]) and msip (software interrupt = msi, irq[5]). The tick handler
 * advances mtimecmp by one period so the next tick fires; the yield handler
 * clears msip. The IRQ entry runs with all IRQs masked (PicoRV32 masks on entry),
 * so xPortIrqDispatch is non-reentrant by construction.
 *
 * Provenance: original to MandalaThread.
 */
#include "FreeRTOS.h"
#include "task.h"
#include "socrtos.h"

/* picorv32 maskirq: 1 bit per IRQ, 1 = masked. We use mask-all / unmask-all. */
#define IRQ_MASK_ALL   0xFFFFFFFFu
#define IRQ_MASK_NONE  0x00000000u

/* tick period in mtime units (CLINT mtime increments every clk, TICK_DIV=1).
 * Must comfortably exceed the IRQ handler + scheduling-round cost: on the silicon
 * path the RTOS runs from external QSPI PSRAM, where every fetch/load/store is a
 * slow serial transaction (~100+ clk), so a context save/restore + scheduler pass
 * can take tens of thousands of clk. A too-short period would re-fire the timer
 * before any task instruction retires (the tick would starve the lower-priority
 * tasks). Measured: a context-switch + scheduler round from QSPI PSRAM is ~100k+
 * clk (every fetch/load/store is a serial transaction), so the period must be
 * several hundred-k to leave room for a full round (blink + worker + uart + idle)
 * between ticks. 500000 keeps all tasks scheduled while bounding the full-chip
 * sim. (The debug harness runs from flop RAM and tolerates far smaller periods;
 * this value is sized for the slow silicon-path PSRAM, the acceptance target.) */
#ifndef configCLINT_TICK_PERIOD
#define configCLINT_TICK_PERIOD  ( ( uint32_t ) 500000 )
#endif

extern void irq_entry( void );             /* portasm.S, placed at PROGADDR_IRQ */
extern void xPortStartFirstTask( void );   /* portasm.S */

/* set by portEND_SWITCHING_ISR/portYIELD_FROM_ISR; the dispatcher consumes it. */
volatile uint32_t xPortNeedSwitch = 0;

void prvTaskExitError( void );   /* forward decl (used by pxPortInitialiseStack) */

/* nesting depth for vPortEnterCritical/vPortExitCritical. */
static volatile UBaseType_t uxCriticalNesting = 0;

/* ---- picorv32 maskirq intrinsic (custom opcode 0x0001011 f3=0b110) ---- */
static inline uint32_t pico_maskirq( uint32_t newmask )
{
    uint32_t old;
    /* maskirq rd, rs : rd = old mask, mask = rs.  Encoded as a .word. */
    __asm volatile (
        ".insn r 0x0B, 0x6, 0x03, %0, %1, x0"
        : "=r" ( old ) : "r" ( newmask ) );
    return old;
}

UBaseType_t ulPortSetInterruptMask( void )
{
    return pico_maskirq( IRQ_MASK_ALL );
}

void vPortClearInterruptMask( UBaseType_t uxMask )
{
    pico_maskirq( ( uint32_t ) uxMask );
}

void vPortEnterCritical( void )
{
    ( void ) pico_maskirq( IRQ_MASK_ALL );
    uxCriticalNesting++;
}

void vPortExitCritical( void )
{
    configASSERT( uxCriticalNesting > 0 );
    uxCriticalNesting--;
    if( uxCriticalNesting == 0 )
    {
        pico_maskirq( IRQ_MASK_NONE );
    }
}

/* ---- yield: poke the CLINT software interrupt (msi). ---- */
void vPortYield( void )
{
    CLINT_MSIP = 1;
    /* the msi is now pending; as soon as IRQs are unmasked the core vectors to
       irq_entry and the dispatcher switches context. If called from a task with
       IRQs enabled the switch is essentially immediate. */
}

/* ---- arm the next timer tick ---- */
static void prvArmTick( void )
{
    uint32_t now = CLINT_MTIME_LO;
    CLINT_MTIMECMP_HI = 0xFFFFFFFFu;             /* large first (avoid spurious) */
    CLINT_MTIMECMP_LO = now + configCLINT_TICK_PERIOD;
    CLINT_MTIMECMP_HI = 0;
}

/*
 * pxPortInitialiseStack — lay down the frame portasm.S restores. Offsets MUST
 * match portasm.S exactly:
 *   [0]=pc(task entry) [1]=ra [2]=t0 [3]=t1 [4]=t2 [5]=s0 [6]=s1
 *   [7]=a0(params) [8]=a1 ... [29]=gp [30]=tp  (32 words total)
 */
StackType_t * pxPortInitialiseStack( StackType_t * pxTopOfStack,
                                     TaskFunction_t pxCode,
                                     void * pvParameters )
{
    StackType_t * sp = pxTopOfStack;

    /* 16-byte align downwards, then reserve the 32-word (128 B) frame. */
    sp = ( StackType_t * ) ( ( ( uintptr_t ) sp ) & ~( ( uintptr_t ) 0xF ) );
    sp -= 32;

    for( int i = 0; i < 32; i++ )
    {
        sp[ i ] = 0;
    }

    sp[ 0 ]  = ( StackType_t ) pxCode;          /* resume PC = task entry */
    sp[ 1 ]  = ( StackType_t ) prvTaskExitError;/* ra: catch a returning task */
    sp[ 7 ]  = ( StackType_t ) pvParameters;    /* a0 = task parameter */

    return sp;
}

/* a task that returns is a bug; trap it observably. */
void prvTaskExitError( void )
{
    portDISABLE_INTERRUPTS();
    for( ;; )
    {
    }
}

/*
 * xPortIrqDispatch — C side of the IRQ entry (portasm.S). a0 = pending bitmap.
 * Services the CLINT timer tick (preemption) and the software-interrupt yield,
 * then performs vTaskSwitchContext when a switch is wanted. portasm.S reloads SP
 * from pxCurrentTCB after we return, so changing pxCurrentTCB here IS the switch.
 */
void xPortIrqDispatch( uint32_t irqs )
{
    BaseType_t xSwitch = pdFALSE;

    if( irqs & IRQ_MTI )                 /* CLINT machine timer: the RTOS tick */
    {
        prvArmTick();                    /* re-arm before the handler runs long */
        if( xTaskIncrementTick() != pdFALSE )
        {
            xSwitch = pdTRUE;            /* a higher-prio task became ready */
        }
    }

    if( irqs & IRQ_MSI )                 /* CLINT software interrupt: yield */
    {
        CLINT_MSIP = 0;                  /* clear the doorbell */
        xSwitch = pdTRUE;
    }

    if( xPortNeedSwitch )
    {
        xPortNeedSwitch = 0;
        xSwitch = pdTRUE;
    }

    if( xSwitch != pdFALSE )
    {
        vTaskSwitchContext();
    }
}

BaseType_t xPortStartScheduler( void )
{
    /* mask all IRQs while we set up; the first task unmasks them. */
    ( void ) pico_maskirq( IRQ_MASK_ALL );

    prvArmTick();                        /* arm the first preemption tick */

    /* hand control to the first task (never returns). */
    xPortStartFirstTask();

    /* unreachable */
    return pdFALSE;
}

void vPortEndScheduler( void )
{
    /* not supported on this bare-metal target */
    portDISABLE_INTERRUPTS();
    for( ;; )
    {
    }
}
