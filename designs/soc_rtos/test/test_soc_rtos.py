"""cocotb full-chip bench for tt_um_soc_rtos (SoC Arc S-4 (a): RTOS boot in sim).

This is the (a) leg of S-4: a FULL-CHIP RTL simulation that boots a real RTOS
(FreeRTOS, PicoRV32 IRQ-ABI port) through the S-3 QSPI flash->PSRAM copy-boot
flow and then schedules >=2 tasks preemptively off the on-chip CLINT timer tick.

  Boot flow (reused from S-3): at reset the core runs the on-chip bootloader from
  the boot ROM; it copies the RTOS image out of the QSPI FLASH model into the QSPI
  PSRAM model and jumps to it. The image's _start brings up FreeRTOS.

  CLEAN — the acceptance gate:
    * The UART task prints the "RTOS UP\\n" banner (the scheduler reached a task).
    * The periodic blink task toggles GPIO bit0 at the timer-tick rate; the bench
      counts >= MIN_TOGGLES level changes on uo_out[0] => the timer tick fires AND
      the scheduler preempts (>=2 tasks actually run). This is the preemption gate.
    * The worker task (notified by the blink task) advances the 4-bit counter on
      uo_out[7:4] => an interrupt/event-driven task woke through the scheduler.

  MUTANT_SCHED (S-4 Mutant A — scheduler/timer wiring bug):
    * soc_rtos.v drops the CLINT machine-timer interrupt from the core's irq bus
      (mti never reaches irq[3]). The CLINT still ticks and its regs read back, so
      a unit test that pokes the CLINT would pass — but the FreeRTOS tick never
      fires, the blink task never preempts, GPIO bit0 never toggles. Caught here as
      "too few toggles" (the GPIO-toggle gate fails), which a unit test misses.

The boot copy is slow serial QSPI (~1.5k words), so the sim budget is large but
bounded: a hung boot/scheduler becomes a checked timeout, never an infinite wait.
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

from qspi_models import QSPIPSRAMModel, QSPIFlashModel

MUTANT = os.environ.get("MUTANT", "")

BAUD_DIV = 16          # must match the Makefile UART_BAUD_DIV
UART_BIT = 5           # uio_out[5] = uart_tx
BLINK_BIT = 0          # uo_out[0] = blink heartbeat (toggles at the tick rate)

BANNER = b"RTOS UP\n"

# The boot copy alone is ~1.5k QSPI words (~1.5M clk); the RTOS then runs from the
# slow QSPI PSRAM so each scheduling round is tens of thousands of clk. Generous
# but bounded — a hung boot/scheduler hits this as a checked timeout, not a hang.
SIM_BUDGET = 24_000_000

# The clean gate: the blink task must toggle GPIO bit0 at least this many times
# (each blink period it flips), proving the timer tick fires and the scheduler
# preempts. With MUTANT_SCHED the tick never fires => the blink task never runs.
MIN_TOGGLES = 3

# Once the RTOS-up flag (uo_out bit3) is seen, the scheduler has reached a task;
# from there we watch a bounded window for toggles so the test ends promptly. The
# clean run reaches the >=3-toggle gate ~2M clk after RTOS-up; this window gives
# generous margin while bounding the MUTANT_SCHED case (which never toggles) to a
# checked timeout instead of running the full budget.
TOGGLE_WINDOW = 7_000_000


def _bit(v, b):
    try:
        return (int(v) >> b) & 1
    except ValueError:
        return 1 if b == UART_BIT else 0     # idle-high TX; others -> 0


def _flash_image():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "flash_img", "rtos_flash.bin")
    with open(path, "rb") as f:
        return f.read()


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def watch_boot_and_schedule(dut, budget):
    """Drive the sim forward, decoding the UART banner and counting blink toggles.

    Returns (banner_bytes, blink_toggles, rtos_up_seen, worker_advanced)."""
    banner = bytearray()
    toggles = 0
    rtos_up = False
    worker_max = 0

    prev_uart = 1
    prev_blink = None
    uart_phase = 0          # 0 idle, >0 = sampling a frame
    uart_byte = 0
    uart_bit = 0
    uart_sub = 0
    cyc = 0
    rtos_up_cycle = None
    next_log = 500_000

    while cyc < budget:
        await RisingEdge(dut.clk)
        cyc += 1
        if cyc >= next_log:
            next_log += 500_000
            dut._log.info(
                f"[progress] cyc={cyc} rtos_up={rtos_up} toggles={toggles} "
                f"worker_max={worker_max} banner={bytes(banner)!r}")

        uo = dut.uo_out.value
        # ---- RTOS-up flag (bit3) ----
        if not rtos_up and (_bit(uo, 3) == 1):
            rtos_up = True
            rtos_up_cycle = cyc

        # ---- worker counter (bits[7:4]) ----
        try:
            w = (int(uo) >> 4) & 0xF
            if w > worker_max:
                worker_max = w
        except ValueError:
            pass

        # ---- blink toggle counter (bit0) ----
        b = _bit(uo, BLINK_BIT)
        if prev_blink is None:
            prev_blink = b
        elif b != prev_blink:
            toggles += 1
            prev_blink = b

        # ---- UART 8N1 decode on uio_out[UART_BIT] ----
        cur_uart = _bit(dut.uio_out.value, UART_BIT)
        if uart_phase == 0:
            if prev_uart == 1 and cur_uart == 0:    # start bit edge
                uart_phase = 1
                uart_sub = 0
                uart_bit = 0
                uart_byte = 0
        elif uart_phase == 1:                        # mid-start confirm
            uart_sub += 1
            if uart_sub == BAUD_DIV // 2:
                if cur_uart == 0:
                    uart_phase = 2
                    uart_sub = 0
                else:
                    uart_phase = 0
        elif uart_phase == 2:                        # data bits
            uart_sub += 1
            if uart_sub == BAUD_DIV:
                uart_byte |= cur_uart << uart_bit
                uart_bit += 1
                uart_sub = 0
                if uart_bit == 8:
                    uart_phase = 3
        elif uart_phase == 3:                        # stop bit
            uart_sub += 1
            if uart_sub == BAUD_DIV:
                if len(banner) < 64:
                    banner.append(uart_byte & 0xFF)
                uart_phase = 0
                uart_sub = 0
        prev_uart = cur_uart

        # early exit: once scheduling is clearly proven (preemption + the worker
        # task woke + the UART task printed), stop (keeps sim short).
        if (rtos_up and toggles >= MIN_TOGGLES and worker_max >= 1
                and bytes(BANNER) in bytes(banner)):
            break
        # bounded window after RTOS-up so a stuck scheduler ends promptly
        if rtos_up_cycle is not None and (cyc - rtos_up_cycle) > TOGGLE_WINDOW:
            break

    return bytes(banner), toggles, rtos_up, worker_max


# ===========================================================================
@cocotb.test()
async def test_rtos_boot_and_schedule(dut):
    await reset(dut)

    flash = QSPIFlashModel(dut, image=_flash_image(), dummy=8)
    psram = QSPIPSRAMModel(dut)
    cocotb.start_soon(flash.run(max_clks=SIM_BUDGET))
    cocotb.start_soon(psram.run(max_clks=SIM_BUDGET))

    banner, toggles, rtos_up, worker_max = await watch_boot_and_schedule(
        dut, SIM_BUDGET)

    if MUTANT == "SCHED":
        # the timer tick never reaches the core -> the blink task never preempts
        # -> too few toggles. (The RTOS may still reach a task and even print the
        # banner from the first scheduled task, but periodic preemption is dead.)
        caught = toggles < MIN_TOGGLES
        assert caught, (
            f"MUTANT_SCHED not caught — blink still toggled {toggles} times "
            f"(banner={banner!r}, rtos_up={rtos_up}); the timer tick should be "
            f"dead so the periodic task can never preempt")
        dut._log.info(
            f"MUTANT_SCHED: timer tick dropped -> blink toggles={toggles} "
            f"(< {MIN_TOGGLES}), banner={banner!r} — caught")
        return

    # ---- CLEAN ----
    assert rtos_up, "RTOS-up flag (uo_out[3]) never set — scheduler never reached a task"
    assert bytes(BANNER) in banner, (
        f"UART banner {BANNER!r} not seen (got {banner!r}) — UART task did not run")
    assert toggles >= MIN_TOGGLES, (
        f"blink task toggled GPIO bit0 only {toggles} times (< {MIN_TOGGLES}); "
        f"the timer tick / preemption is not working")
    assert worker_max >= 1, (
        f"worker counter never advanced (max={worker_max}); the notified "
        f"interrupt-driven task did not wake through the scheduler")

    dut._log.info(
        f"CLEAN: RTOS booted from QSPI flash->PSRAM, banner {banner!r}, blink "
        f"toggled {toggles}x at the tick rate, worker advanced to {worker_max} "
        f"(>=2 tasks scheduled preemptively)")
