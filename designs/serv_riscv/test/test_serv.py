"""cocotb testbench for tt_um_serv (vendored SERV RV32I + ROM firmware + GPIO).

The firmware (in the wrapper's ROM) is an infinite counter:
    lui x1,0x80000 ; addi x2,x0,0 ; L: sw x2,0(x1) ; addi x2,x2,1 ; jal x0,L
so the GPIO output byte (uo_out) steps 0,1,2,3,... — each store one loop apart.
SERV is bit-serial, so each instruction takes tens of cycles; K is sized
generously and we sample uo_out over time.

Mirrors the work-order test plan (docs/work/08-serv-riscv.md): reset, run the
core, capture uo_out, assert the incrementing sequence, and check liveness
(the core executes and is not wedged at PC 0 / stuck in reset).
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

K = 12000          # clock cycles to run (>> bit-serial loop latency)


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())   # 40 MHz
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 12)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


@cocotb.test()
async def test_counter_firmware(dut):
    await reset(dut)

    seq = []                       # distinct consecutive uo_out values, in order
    last = None
    for _ in range(K):
        await RisingEdge(dut.clk)
        v = int(dut.uo_out.value)
        if v != last:
            seq.append(v)
            last = v

    dut._log.info(f"uo_out transition sequence (first 12): {seq[:12]}")

    # liveness: the GPIO output must actually change (core fetched & executed,
    # not stuck in reset or wedged at PC 0).
    assert len(seq) >= 5, f"uo_out barely changed ({seq}) — core may be wedged"

    # the firmware is a counter: uo_out must step 0,1,2,3,... in order.
    # Find the first 0 and assert the next several values increment by 1.
    assert 0 in seq, f"counter never observed 0: {seq}"
    start = seq.index(0)
    run = seq[start:start + 6]
    expected = list(range(run[0], run[0] + len(run)))
    assert run == expected, f"counter not incrementing: got {run}, expected {expected}"
    dut._log.info(f"SERV firmware counts on uo_out: {run} — fetch/execute confirmed")


@cocotb.test()
async def test_not_stuck_in_reset(dut):
    """Liveness: with rst_n held low the output stays 0; after release it moves."""
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 200)
    assert int(dut.uo_out.value) == 0, "uo_out nonzero while held in reset"

    dut.rst_n.value = 1
    moved = False
    for _ in range(K):
        await RisingEdge(dut.clk)
        if int(dut.uo_out.value) != 0:
            moved = True
            break
    assert moved, "uo_out never left 0 after reset release — core wedged at PC 0"
    dut._log.info("core held in reset stays 0; advances after release")
