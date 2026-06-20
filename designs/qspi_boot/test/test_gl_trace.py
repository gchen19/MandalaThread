"""Short GL first-fetch trace: bring the netlist out of reset and log the
top-level observable pins for the first ~120 cycles, watching for the trap
(uio_out[6]) and the flash CS (uio_out[3]). Diagnostic only — not a gate."""

import os
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles


def _bits(v):
    try:
        return int(v)
    except ValueError:
        return None


@cocotb.test()
async def trace_first_fetch(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    trap_cycle = None
    cs_cycle = None
    for c in range(150):
        await RisingEdge(dut.clk)
        uio = _bits(dut.uio_out.value)
        uo = _bits(dut.uo_out.value)
        oe = _bits(dut.uio_oe.value)
        trap = None if uio is None else (uio >> 6) & 1
        cs_fl = None if uio is None else (uio >> 3) & 1
        if trap == 1 and trap_cycle is None:
            trap_cycle = c
        if cs_fl == 0 and cs_cycle is None and c > 2:
            cs_cycle = c
        if c < 60 or trap == 1:
            dut._log.info(
                f"cyc={c:3d} uio_out={uio if uio is None else format(uio,'08b')} "
                f"uio_oe={oe if oe is None else format(oe,'08b')} "
                f"uo_out={uo if uo is None else format(uo,'08b')} "
                f"trap={trap} cs_flash={cs_fl}")
    dut._log.info(f"RESULT trap_cycle={trap_cycle} cs_flash_first_low={cs_cycle}")
