"""cocotb testbench for tt_um_rv32_core (SoC Arc S-2 + S-6).

The (clean, mutant) oracle. The DUT runs real RV32IM firmware (built by the
riscv32 toolchain, committed under test/fw_hex/) preloaded into the on-chip RAM
via $readmemh. Firmware surfaces its result on the GPIO output pins (uo_out):
    bit7    = DONE flag
    bit[6:0]= result / heartbeat
so the gate observes progress identically in RTL and gate-level sim, without
peeking internal RAM.

  CLEAN
    * isa_test  : RV32IM directed ISA subset passes  -> DONE, result 0.
    * timer_isr : CLINT machine-timer ISR counts 5 ticks -> DONE, result 5.
    * uart_irq  : a UART-RX byte (0x55) raises a PLIC external IRQ that wakes the
                  handler -> DONE, result 0x55.
    * two_irq   : two simultaneous IRQs (timer prio>uart) -> the higher-priority
                  TIMER (id 2) is serviced first -> DONE, result 2.
    * wfi_sleep : the idle hook clock-gates the core (core_asleep asserts), a timer
                  IRQ wakes it -> DONE, result 1, and core_asleep was observed.

  MUTANT_MTVEC      (wrong IRQ vector): timer_isr traps to the wrong address -> the
                    ISR counter never reaches 5 -> caught as no-DONE timeout.
  MUTANT_PLIC_BUG   (claim picks lowest id, not highest prio): two_irq services the
                    UART (id 1) first -> caught (result 1, not 2).
  MUTANT_WAKE_GATED (wake path gated off): wfi_sleep never wakes -> caught timeout.
  MUTANT_GATE_INVERT(gate enable inverted): wfi_sleep never makes progress -> caught.

The active firmware + mutant are selected by the Makefile (FW / MUTANT) and passed
here via env so the expectations flip.
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

FW     = os.environ.get("FW", "isa_test")
MUTANT = os.environ.get("MUTANT", "")

BAUD_DIV = 16          # must match the Makefile UART_BAUD_DIV
DONE_BIT = 0x80


def _safe_int(handle):
    """Read a signal as int; X/Z (e.g. a broken clock gate) reads as 0 here so a
    mutant that floods the bus with X is treated as 'no valid output' rather than
    crashing the gate — the mutant is still caught as a no-DONE timeout."""
    try:
        return int(handle.value)
    except ValueError:
        return 0


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0x01          # ui_in[0] = uart_rx, idle high
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


def _set_rx(dut, level):
    v = int(dut.ui_in.value)
    v = (v & ~1) | (level & 1)
    dut.ui_in.value = v


async def uart_send_byte(dut, byte):
    """Shift one 8N1 byte in on ui_in[0] at BAUD_DIV cycles/bit, LSB first."""
    _set_rx(dut, 0)                              # start bit
    await ClockCycles(dut.clk, BAUD_DIV)
    for i in range(8):
        _set_rx(dut, (byte >> i) & 1)
        await ClockCycles(dut.clk, BAUD_DIV)
    _set_rx(dut, 1)                              # stop bit
    await ClockCycles(dut.clk, BAUD_DIV)


async def wait_done(dut, limit):
    """Poll uo_out[7] (DONE). Returns the 7-bit result, or None on timeout."""
    for _ in range(limit):
        await RisingEdge(dut.clk)
        v = _safe_int(dut.uo_out)
        if v & DONE_BIT:
            return v & 0x7F
    return None


# ===========================================================================
@cocotb.test()
async def test_firmware(dut):
    await reset(dut)

    if FW == "isa_test":
        res = await wait_done(dut, 30000)
        assert res is not None, "isa_test never signalled DONE (core hung?)"
        assert res == 0, f"isa_test failed at check #{res} (RV32IM ISA divergence)"
        dut._log.info("isa_test: RV32IM ISA subset PASSED")

    elif FW == "timer_isr":
        res = await wait_done(dut, 60000)
        if MUTANT == "MTVEC":
            assert res is None, \
                f"MUTANT_MTVEC not caught — timer ISR wrongly completed (result {res})"
            dut._log.info("MUTANT_MTVEC: wrong vector -> ISR never ran (caught)")
        else:
            assert res is not None, "timer_isr never completed (CLINT/trap broken?)"
            assert res == 5, f"timer_isr counted {res} ticks, expected 5"
            dut._log.info("timer_isr: CLINT machine-timer ISR counted 5 ticks")

    elif FW == "uart_irq":
        await ClockCycles(dut.clk, 300)         # let firmware arm UART + PLIC
        await uart_send_byte(dut, 0x55)
        res = await wait_done(dut, 30000)
        assert res is not None, "uart_irq never completed (UART/PLIC/trap broken?)"
        assert res == 0x55, f"uart_irq got 0x{res:02X}, expected 0x55"
        dut._log.info("uart_irq: UART-RX IRQ woke the handler, byte 0x55 delivered")

    elif FW == "two_irq":
        # firmware arms timer + waits for both PLIC pendings; send a UART byte so
        # both sources latch pending, then it enables them together.
        await uart_send_byte(dut, 0x41)
        res = await wait_done(dut, 60000)
        assert res is not None, "two_irq never completed"
        if MUTANT == "PLIC":
            assert res == 1, \
                f"MUTANT_PLIC_BUG not caught — serviced id {res}, mutant should pick UART(1)"
            dut._log.info("MUTANT_PLIC_BUG: serviced UART(1) over TIMER (caught)")
        else:
            assert res == 2, \
                f"two_irq serviced id {res}, expected TIMER(2) (higher priority)"
            dut._log.info("two_irq: PLIC serviced higher-priority TIMER(2) first")

    elif FW == "wfi_sleep":
        # observe the clock-gated state, then the wake.
        saw_sleep = False
        res = None
        for _ in range(60000):
            await RisingEdge(dut.clk)
            if _safe_int(dut.uio_out) & 0x01:    # uio_out[0] = core_asleep
                saw_sleep = True
            v = _safe_int(dut.uo_out)
            if v & DONE_BIT:
                res = v & 0x7F
                break
        if MUTANT in ("WAKE_GATED", "GATE_INVERT"):
            assert res is None, \
                f"MUTANT {MUTANT} not caught — core woke/completed (result {res})"
            dut._log.info(f"MUTANT {MUTANT}: core never resumed (caught)")
        else:
            assert saw_sleep, "core never entered the clock-gated sleep state"
            assert res is not None, "core slept but never woke on the timer IRQ"
            assert res == 1, f"wfi_sleep result {res}, expected 1 wake"
            dut._log.info("wfi_sleep: core clock-gated (asleep) then woke on timer IRQ")

    else:
        raise AssertionError(f"unknown FW={FW}")
