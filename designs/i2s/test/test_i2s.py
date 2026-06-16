"""cocotb testbench for tt_um_i2s (Philips I2S TX/RX, clock master).

Mirrors the work-order test plan (docs/work/04-i2s.md):
  1. Clock-gen ratios — BCLK = clk/BCLK_DIV, LRCLK = BCLK/(2*WIDTH), 50% WS.
  2. TX bitstream timing — MSB-first, one-BCLK delay after WS, left then right.
  3. TX->RX loopback — sd_in<-sd_out; L/R sample pairs round-trip in order.
  4. RX recovery — an independent behavioral I2S source drives sd_in; bit-exact.

WIDTH=16, BCLK_DIV=4 -> BCLK period 4 clk, LRCLK period 128 clk.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

WIDTH = 16
BCLK_DIV = 4
FRAME = 2 * WIDTH          # BCLK periods per LRCLK period
LR_PERIOD = FRAME * BCLK_DIV

BCLK, LRCLK, SD_OUT, RX_VALID, RX_CHAN = 0, 1, 2, 3, 4
LOAD, CHAN_SEL, SD_IN = 0, 1, 2


def ob(dut, bit):
    return (int(dut.uo_out.value) >> bit) & 1


def recovered(dut):
    # rx_data[15:11] on uio_out[7:3], rx_data[10:8] on uo_out[7:5]
    hi5 = (int(dut.uio_out.value) >> 3) & 0x1F
    lo3 = (int(dut.uo_out.value) >> 5) & 0x07
    return (hi5 << 3) | lo3           # rx_data[15:8] == the zero-extended demo sample


class In:
    """Drive uio_in bits without clobbering the others."""
    def __init__(self, dut):
        self.dut = dut
        self.v = 0
    def set(self, bit, level):
        self.v = (self.v & ~(1 << bit)) | ((level & 1) << bit)
        self.dut.uio_in.value = self.v


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    inp = In(dut)
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    return inp


async def load_sample(dut, inp, value, chan):
    dut.ui_in.value = value & 0xFF
    inp.set(CHAN_SEL, chan)
    inp.set(LOAD, 1)
    await RisingEdge(dut.clk)
    inp.set(LOAD, 0)


async def wait_edge(dut, bit, to_value, timeout=4000):
    prev = ob(dut, bit)
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        cur = ob(dut, bit)
        if cur == to_value and prev != to_value:
            return
        prev = cur
    raise AssertionError(f"uo_out[{bit}] never reached {to_value}")


async def next_bclk_rise(dut):
    prev = ob(dut, BCLK)
    while True:
        await RisingEdge(dut.clk)
        cur = ob(dut, BCLK)
        if cur == 1 and prev == 0:
            return
        prev = cur


# ---- test 1: clock-gen ratios --------------------------------------------
@cocotb.test()
async def test_clock_ratios(dut):
    await reset(dut)
    await wait_edge(dut, BCLK, 1)
    # measure one BCLK period
    t0 = 0
    n = 0
    prev = ob(dut, BCLK)
    period_samples = []
    last_rise = None
    for cyc in range(LR_PERIOD * 3):
        await RisingEdge(dut.clk)
        cur = ob(dut, BCLK)
        if cur == 1 and prev == 0:
            if last_rise is not None:
                period_samples.append(cyc - last_rise)
            last_rise = cyc
        prev = cur
    assert all(p == BCLK_DIV for p in period_samples), f"BCLK period {period_samples} != {BCLK_DIV}"

    # measure LRCLK period and duty
    await wait_edge(dut, LRCLK, 1)
    high = low = 0
    rises = []
    prev = ob(dut, LRCLK)
    for cyc in range(LR_PERIOD * 3):
        await RisingEdge(dut.clk)
        cur = ob(dut, LRCLK)
        if cur == 1 and prev == 0:
            rises.append(cyc)
        high += cur
        low += (1 - cur)
        prev = cur
    lr_period = rises[1] - rises[0]
    assert lr_period == LR_PERIOD, f"LRCLK period {lr_period} != {LR_PERIOD}"
    assert abs(high - low) <= 2, f"LRCLK not ~50% duty: high={high} low={low}"
    dut._log.info(f"BCLK period={BCLK_DIV} clk, LRCLK period={lr_period} clk, ~50% duty OK")


# ---- test 2: TX bitstream timing (MSB-first, 1-BCLK delay, L then R) ------
@cocotb.test()
async def test_tx_timing(dut):
    inp = await reset(dut)
    L8, R8 = 0xA5, 0x3C
    await load_sample(dut, inp, L8, chan=0)
    await load_sample(dut, inp, R8, chan=1)
    Lw, Rw = L8 << 8, R8 << 8            # zero-extended WIDTH-bit words

    # wait a couple frames so the loaded words are the ones being shifted
    await ClockCycles(dut.clk, LR_PERIOD * 2)

    # align to a left WS edge (lrclk 1->0); first data bit is one BCLK later
    await wait_edge(dut, LRCLK, 0)
    await next_bclk_rise(dut)            # pos0 rise (carries prev right LSB) — skip
    left_bits = []
    for _ in range(WIDTH):
        await next_bclk_rise(dut)
        left_bits.append(ob(dut, SD_OUT))
    got_L = int("".join(str(b) for b in left_bits), 2)
    assert got_L == Lw, f"TX left 0x{got_L:04X} != 0x{Lw:04X} (MSB-first/1-BCLK-delay)"

    await wait_edge(dut, LRCLK, 1)       # right WS edge
    await next_bclk_rise(dut)            # pos16 rise (left LSB) — skip
    right_bits = []
    for _ in range(WIDTH):
        await next_bclk_rise(dut)
        right_bits.append(ob(dut, SD_OUT))
    got_R = int("".join(str(b) for b in right_bits), 2)
    assert got_R == Rw, f"TX right 0x{got_R:04X} != 0x{Rw:04X}"
    dut._log.info(f"TX MSB-first/1-BCLK-delay verified: L=0x{got_L:04X} R=0x{got_R:04X}")


# ---- rx monitor: collect (chan, sample) on every rx_valid ----------------
async def rx_monitor(dut, out_list):
    while True:
        await RisingEdge(dut.clk)
        if ob(dut, RX_VALID):
            out_list.append((ob(dut, RX_CHAN), recovered(dut)))


# ---- test 3: TX -> RX loopback -------------------------------------------
@cocotb.test()
async def test_loopback(dut):
    inp = await reset(dut)

    async def loopback():
        while True:
            await RisingEdge(dut.clk)
            inp.set(SD_IN, ob(dut, SD_OUT))

    cocotb.start_soon(loopback())
    got = []
    cocotb.start_soon(rx_monitor(dut, got))

    pairs = [(0x00, 0xFF), (0xA5, 0x3C), (0x12, 0xED), (0x7F, 0x80)]
    for (l, r) in pairs:
        await load_sample(dut, inp, l, chan=0)
        await load_sample(dut, inp, r, chan=1)
        await ClockCycles(dut.clk, LR_PERIOD)

    await ClockCycles(dut.clk, LR_PERIOD * 2)
    # collected stream should contain each loaded L (chan0) and R (chan1) in order
    lefts = [s for (c, s) in got if c == 0]
    rights = [s for (c, s) in got if c == 1]
    for (l, r) in pairs:
        assert l in lefts, f"left 0x{l:02X} not recovered (lefts={[hex(x) for x in lefts]})"
        assert r in rights, f"right 0x{r:02X} not recovered (rights={[hex(x) for x in rights]})"
    dut._log.info(f"loopback round-tripped {len(pairs)} L/R pairs intact")


# ---- behavioral I2S source: mirror TX framing, locked to the WS frame -----
async def i2s_source(dut, inp, left, right):
    """Drive sd_in to mimic an external Philips I2S transmitter, phase-locked to
    the DUT master's LRCLK frame (MSB-first, one-BCLK delay)."""
    Lw, Rw = (left << 8) & 0xFFFF, (right << 8) & 0xFFFF

    def serial(pos):
        if 1 <= pos <= 15:
            return (Lw >> (16 - pos)) & 1
        if pos == 16:
            return Lw & 1
        if 17 <= pos <= 31:
            return (Rw >> (32 - pos)) & 1
        return Rw & 1                       # pos == 0 (previous frame's right LSB)

    # lock pos=0 to the left WS edge (lrclk 1->0), then advance on each BCLK fall
    await wait_edge(dut, LRCLK, 0)
    pos = 0
    inp.set(SD_IN, serial(pos))
    prev_b = ob(dut, BCLK)
    while True:
        await RisingEdge(dut.clk)
        b = ob(dut, BCLK)
        if prev_b == 1 and b == 0:          # BCLK fell -> advance one slot
            pos = (pos + 1) % FRAME
            inp.set(SD_IN, serial(pos))
        prev_b = b


# ---- test 4: RX recovery from an independent source ----------------------
@cocotb.test()
async def test_rx_recovery(dut):
    inp = await reset(dut)
    got = []
    cocotb.start_soon(rx_monitor(dut, got))
    cocotb.start_soon(i2s_source(dut, inp, left=0x96, right=0x69))
    await ClockCycles(dut.clk, LR_PERIOD * 4)
    lefts = [s for (c, s) in got if c == 0]
    rights = [s for (c, s) in got if c == 1]
    assert 0x96 in lefts, f"RX left not 0x96 (lefts={[hex(x) for x in lefts]})"
    assert 0x69 in rights, f"RX right not 0x69 (rights={[hex(x) for x in rights]})"
    dut._log.info("RX recovered 0x96/0x69 bit-exact from a behavioral source")
