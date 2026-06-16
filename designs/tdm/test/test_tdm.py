"""cocotb testbench for tt_um_tdm (parameterized N-slot TDM framer/deframer).

Mirrors the work-order test plan (docs/work/05-tdm.md):
  1. Frame timing — BCLK = clk/BCLK_DIV, FSYNC period = NUM_SLOTS*SLOT_WIDTH BCLKs.
  2. TX slot-order — slots 0..N-1, MSB-first within each slot, framed by FSYNC.
  3. RX demux + full-frame loopback — sd_in<-sd_out; every slot round-trips intact.

Generic over NUM_SLOTS (read from the NUM_SLOTS env var the Makefile exports, so
the same suite re-runs at a 2nd slot count: `make SIM=icarus NUM_SLOTS=2`).
SLOT_WIDTH=8, BCLK_DIV=4.
"""

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

NUM_SLOTS = int(os.environ.get("NUM_SLOTS", "4"))
SLOT_WIDTH = 8
BCLK_DIV = 4
FRAME_BITS = NUM_SLOTS * SLOT_WIDTH

BCLK, FSYNC, SD_OUT, RX_DONE = 0, 1, 2, 3
SLOT_IDX0, LOAD, SD_IN = 0, 2, 3


def ob(dut, bit):
    return (int(dut.uo_out.value) >> bit) & 1


def rx_slot_val(dut):
    # recovered value: uo_out[7:4] = high nibble, uio_out[7:4] = low nibble
    hi = (int(dut.uo_out.value) >> 4) & 0xF
    lo = (int(dut.uio_out.value) >> 4) & 0xF
    return (hi << 4) | lo


class Uio:
    def __init__(self, dut):
        self.dut = dut
        self.v = 0
    def _w(self):
        self.dut.uio_in.value = self.v
    def set_bit(self, b, x):
        self.v = (self.v & ~(1 << b)) | ((x & 1) << b); self._w()
    def set_idx(self, i):
        self.v = (self.v & ~0x3) | (i & 0x3); self._w()


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    uio = Uio(dut)
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    return uio


async def load_slot(dut, uio, idx, val):
    dut.ui_in.value = val
    uio.set_idx(idx)
    uio.set_bit(LOAD, 1)
    await RisingEdge(dut.clk)
    uio.set_bit(LOAD, 0)


async def read_slot(dut, uio, idx):
    uio.set_idx(idx)
    await ClockCycles(dut.clk, 2)
    return rx_slot_val(dut)


async def next_bclk_rise(dut):
    prev = ob(dut, BCLK)
    while True:
        await RisingEdge(dut.clk)
        cur = ob(dut, BCLK)
        if cur == 1 and prev == 0:
            return
        prev = cur


def slot_values(seed=0):
    rng = random.Random(seed)
    vals = [0x00, 0xFF] + [rng.randrange(256) for _ in range(NUM_SLOTS)]
    return vals[:NUM_SLOTS]


# ---- test 1: frame timing ------------------------------------------------
@cocotb.test()
async def test_frame_timing(dut):
    await reset(dut)
    # BCLK period in clk cycles
    await next_bclk_rise(dut)
    n = 0
    prev = ob(dut, BCLK)
    last = None
    periods = []
    for cyc in range(FRAME_BITS * BCLK_DIV * 2):
        await RisingEdge(dut.clk)
        cur = ob(dut, BCLK)
        if cur == 1 and prev == 0:
            if last is not None:
                periods.append(cyc - last)
            last = cyc
        prev = cur
    assert all(p == BCLK_DIV for p in periods), f"BCLK period {periods} != {BCLK_DIV}"

    # FSYNC period in BCLKs (count bclk rises between fsync-high rises)
    fsync_bclks = []
    count = 0
    seen_first = False
    for _ in range(FRAME_BITS * 3):
        await next_bclk_rise(dut)
        if ob(dut, FSYNC):
            if seen_first:
                fsync_bclks.append(count)
            seen_first = True
            count = 0
        count += 1
    assert all(p == FRAME_BITS for p in fsync_bclks), \
        f"FSYNC period {fsync_bclks} != {FRAME_BITS} BCLKs"
    dut._log.info(f"timing OK: BCLK={BCLK_DIV} clk, FSYNC={FRAME_BITS} BCLKs (NUM_SLOTS={NUM_SLOTS})")


# ---- test 2: TX slot-order (MSB-first, slot 0..N-1, framed by FSYNC) -----
@cocotb.test()
async def test_tx_order(dut):
    uio = await reset(dut)
    vals = slot_values(seed=1)
    for i, v in enumerate(vals):
        await load_slot(dut, uio, i, v)
    await ClockCycles(dut.clk, FRAME_BITS * BCLK_DIV * 2)   # let loaded frame appear

    # align to FSYNC (slot 0, bit 0 = MSB of slot 0), capture a full frame
    while True:
        await next_bclk_rise(dut)
        if ob(dut, FSYNC):
            break
    bits = [ob(dut, SD_OUT)]
    for _ in range(FRAME_BITS - 1):
        await next_bclk_rise(dut)
        bits.append(ob(dut, SD_OUT))

    for s in range(NUM_SLOTS):
        chunk = bits[s * SLOT_WIDTH:(s + 1) * SLOT_WIDTH]
        got = 0
        for b in chunk:                      # MSB-first
            got = (got << 1) | b
        assert got == vals[s], f"slot {s} TX 0x{got:02X} != 0x{vals[s]:02X} (order/MSB-first)"
    dut._log.info(f"TX slot order MSB-first OK: {[hex(v) for v in vals]}")


# ---- test 3: RX demux + full-frame loopback ------------------------------
@cocotb.test()
async def test_loopback(dut):
    uio = await reset(dut)

    async def loopback():
        while True:
            await RisingEdge(dut.clk)
            uio.set_bit(SD_IN, ob(dut, SD_OUT))

    cocotb.start_soon(loopback())
    vals = slot_values(seed=2)
    for i, v in enumerate(vals):
        await load_slot(dut, uio, i, v)

    # run a few frames so the loaded values propagate TX -> RX
    done_seen = 0
    prev = ob(dut, RX_DONE)
    for _ in range(FRAME_BITS * BCLK_DIV * 4):
        await RisingEdge(dut.clk)
        cur = ob(dut, RX_DONE)
        if cur == 1 and prev == 0:
            done_seen += 1
        prev = cur
    assert done_seen >= 2, f"rx_frame_done pulsed {done_seen} times, expected >= 2"

    for i, v in enumerate(vals):
        got = await read_slot(dut, uio, i)
        assert got == v, f"loopback slot {i} 0x{got:02X} != 0x{v:02X}"
    dut._log.info(f"loopback round-tripped {NUM_SLOTS} slots intact: {[hex(v) for v in vals]}")
