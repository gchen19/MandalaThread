"""cocotb testbench for tt_um_tapewright_pwm.

Over any window of exactly 256 cycles the PWM output is high exactly ``duty``
times (it is high while a free-running 8-bit counter is below the setpoint), so
the check is exact and phase-independent.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge


@cocotb.test()
async def test_pwm_duty(dut):
    cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())

    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    for duty in (0, 1, 64, 128, 200, 255):
        dut.ui_in.value = duty
        await RisingEdge(dut.clk)  # let the new setpoint take effect
        high = 0
        for _ in range(256):
            await RisingEdge(dut.clk)
            high += int(dut.uo_out.value) & 1
        assert high == duty, f"duty={duty}: expected {duty} high cycles, got {high}"
        dut._log.info(f"duty={duty}: {high} high cycles over 256 — OK")
