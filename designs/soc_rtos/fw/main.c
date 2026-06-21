/*
 * main.c — the S-4 RTOS application: boots FreeRTOS on the PicoRV32 SoC and
 * schedules THREE tasks to exercise the full-chip-sim acceptance gate:
 *
 *   1. vBlinkTask  (prio 3, periodic via vTaskDelayUntil on the timer tick):
 *        toggles GPIO bit0 every BLINK_TICKS ticks AND publishes the composed
 *        GPIO byte (its own bit0 + bit3 RTOS-up + the worker's bits[7:4]). It is
 *        the SOLE writer of GPIO_OUT, so there is no cross-task read-modify-write
 *        race on the single hardware register. This is the PREEMPTION gate — if
 *        the CLINT/timer/IRQ wiring is broken (Mutant A) this task never runs and
 *        GPIO bit0 never toggles, so the full-chip-sim oracle fails.
 *
 *   2. vUartTask   (prio 1): prints a boot banner once, then a running '.' char
 *        per period — the UART task the spec requires. Lowest task priority so it
 *        only runs when the periodic + worker tasks are blocked (proving the
 *        scheduler time-shares >=2 tasks, not just the top one).
 *
 *   3. vWorkerTask (prio 2, event-driven): blocks on a task notification the blink
 *        task gives each toggle; on each wake it advances a 4-bit counter that the
 *        blink task publishes on GPIO bits[7:4]. Demonstrates an interrupt-driven
 *        task waking through the scheduler (the give happens in a higher-prio task
 *        released by the timer ISR).
 *
 * GPIO byte (published only by blink):
 *   bit0      = blink heartbeat (toggles at the tick rate)  <- the preemption gate
 *   bit3      = RTOS-up flag
 *   bit[7:4]  = worker wake counter
 */
#include "FreeRTOS.h"
#include "task.h"
#include "socrtos.h"

/* The blink task is the highest priority; it must sleep >=2 ticks between toggles
 * so the lower-priority worker + UART tasks get CPU time (a 1-tick period would
 * re-ready blink every tick and starve them). 2 ticks keeps the full-chip sim
 * time bounded while still time-sharing all tasks. */
#define BLINK_TICKS   ( ( TickType_t ) 2 )
#define RTOS_UP_BIT   ( 1u << 3 )

static TaskHandle_t      xWorkerHandle;
static volatile uint32_t ulWorkerCount = 0;     /* advanced by worker, read by blink */

/* ---- Task 1: periodic blink + sole GPIO publisher (the preemption gate) ---- */
static void vBlinkTask( void * pv )
{
    ( void ) pv;
    TickType_t xLast = xTaskGetTickCount();
    uint32_t   ulLevel = 0;

    for( ;; )
    {
        vTaskDelayUntil( &xLast, BLINK_TICKS );

        ulLevel ^= 1u;                       /* toggle the heartbeat bit */
        GPIO_OUT = ulLevel                   /* bit0 */
                 | RTOS_UP_BIT               /* bit3 */
                 | ( ( ulWorkerCount & 0xFu ) << 4 );  /* bits[7:4] */

        xTaskNotifyGive( xWorkerHandle );    /* release the worker task */
    }
}

/* ---- Task 2: UART console ---- */
static void vUartTask( void * pv )
{
    ( void ) pv;
    uart_puts_raw( "RTOS UP\n" );
    for( ;; )
    {
        uart_putc_raw( '.' );
        vTaskDelay( BLINK_TICKS * 2 );
    }
}

/* ---- Task 3: event-driven worker ---- */
static void vWorkerTask( void * pv )
{
    ( void ) pv;
    for( ;; )
    {
        /* block until the blink task notifies (released via the timer tick path) */
        ( void ) ulTaskNotifyTake( pdTRUE, portMAX_DELAY );
        ulWorkerCount = ( ulWorkerCount + 1u ) & 0xFu;
    }
}

int main( void )
{
    gpio_init();
    GPIO_OUT = RTOS_UP_BIT;            /* RTOS-up flag before the scheduler starts */

    xTaskCreate( vWorkerTask, "worker", configMINIMAL_STACK_SIZE, NULL, 2, &xWorkerHandle );
    xTaskCreate( vBlinkTask,  "blink",  configMINIMAL_STACK_SIZE, NULL, 3, NULL );
    xTaskCreate( vUartTask,   "uart",   configMINIMAL_STACK_SIZE, NULL, 1, NULL );

    vTaskStartScheduler();

    /* only reached if the scheduler could not start (out of heap) */
    for( ;; )
    {
    }
    return 0;
}

void vApplicationMallocFailedHook( void )
{
    for( ;; )
    {
    }
}
