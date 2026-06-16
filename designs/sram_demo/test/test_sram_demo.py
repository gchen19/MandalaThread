"""cocotb testbench for tt_um_sram_demo (single sky130 SRAM macro behind a
byte-wide read/write window).

The macro is the behavioral sim model (functionally identical to the hardened
macro — see src/PROVENANCE.md). The wrapper exposes:
  ui_in[7:0]  = din      uio_in[3:0] = addr     uio_in[4] = we     uio_in[5] = en
  uo_out[7:0] = dout (registered read data)

Read latency: the macro is a 1-cycle synchronous SRAM and the wrapper registers
dout once more, so read data lands on uo_out ~2 cycles after the read access.

Cases (work-order test plan): write-then-read, multiple addresses, address reuse
(overwrite), and reset behavior.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

ADDR, WE, EN = 0, 4, 5   # uio_in bit positions


def uio(addr=0, we=0, en=0):
    return (addr & 0xF) | ((we & 1) << WE) | ((en & 1) << EN)


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def mem_write(dut, addr, data):
    dut.ui_in.value = data & 0xFF
    dut.uio_in.value = uio(addr=addr, we=1, en=1)
    await RisingEdge(dut.clk)
    dut.uio_in.value = uio(en=0)          # deassert
    await RisingEdge(dut.clk)


async def mem_read(dut, addr):
    dut.uio_in.value = uio(addr=addr, we=0, en=1)
    await RisingEdge(dut.clk)             # macro registers the read
    dut.uio_in.value = uio(en=0)
    await ClockCycles(dut.clk, 2)         # macro dout + wrapper register settle
    return int(dut.uo_out.value)


# ---- test 1: write then read back ----------------------------------------
@cocotb.test()
async def test_write_then_read(dut):
    await reset(dut)
    await mem_write(dut, addr=3, data=0xA5)
    got = await mem_read(dut, addr=3)
    assert got == 0xA5, f"read 0x{got:02X} != written 0xA5"
    dut._log.info("write 0xA5 @3, read back 0xA5 — macro R/W path OK")


# ---- test 2: multiple addresses hold distinct values ---------------------
@cocotb.test()
async def test_multiple_addresses(dut):
    await reset(dut)
    pairs = [(0, 0x00), (1, 0xFF), (2, 0x55), (7, 0xC3), (15, 0x3C)]
    for a, d in pairs:
        await mem_write(dut, a, d)
    for a, d in pairs:
        got = await mem_read(dut, a)
        assert got == d, f"addr {a}: read 0x{got:02X} != 0x{d:02X}"
    dut._log.info(f"{len(pairs)} addresses hold distinct values across the window")


# ---- test 3: overwrite an address ----------------------------------------
@cocotb.test()
async def test_overwrite(dut):
    await reset(dut)
    await mem_write(dut, addr=5, data=0x11)
    assert await mem_read(dut, 5) == 0x11
    await mem_write(dut, addr=5, data=0xEE)
    got = await mem_read(dut, 5)
    assert got == 0xEE, f"overwrite failed: 0x{got:02X} != 0xEE"
    dut._log.info("address overwrite verified (0x11 -> 0xEE)")


# ---- test 4: reset clears the output register ----------------------------
@cocotb.test()
async def test_reset_output(dut):
    await reset(dut)
    await mem_write(dut, addr=2, data=0x9A)
    _ = await mem_read(dut, 2)
    assert int(dut.uo_out.value) == 0x9A
    # re-assert reset -> output register clears
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    assert int(dut.uo_out.value) == 0, "uo_out not cleared by reset"
    dut._log.info("reset clears the read-data output register")
