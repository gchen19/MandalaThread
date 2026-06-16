"""cocotb testbench for tt_um_pdm_cic (PDM mic front-end + CIC decimator).

Mirrors the work-order test plan (docs/work/06-pdm-cic.md):
  1. DC / constant density -> expected DC code (CIC gain (R*M)^N).
  2. Low-frequency "tone" -> output tracks input density monotonically.
  3. Saturation / no overflow -> all-ones saturates to full-scale, never wraps.

R=32, N=2, M=1 -> DC gain = 1024, ACC_W = 11 bits. PDM_DIV=4 clk per pdm_clk.
A Python driver sets pdm_data on the pdm_clk falling edge (stable for the DUT's
rising-edge sample).
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

R, N, M = 32, 2, 1
GAIN = (R * M) ** N          # 1024
PDM_DIV = 4                  # clk cycles per pdm_clk period
SETTLE_SAMPLES = 300         # >> group delay (N*M*R = 64) + several output windows


class Pdm:
    """Drives pdm_data (uio_in[1]) on pdm_clk falling edges per a pattern fn(n)->bit."""
    def __init__(self, dut):
        self.dut = dut
        self.fn = lambda n: 0
        self.n = 0

    def pdm_clk(self):
        return int(self.dut.uio_out.value) & 1

    async def run(self):
        prev = self.pdm_clk()
        while True:
            await RisingEdge(self.dut.clk)
            cur = self.pdm_clk()
            if prev == 1 and cur == 0:                 # falling edge -> set next bit
                self.dut.uio_in.value = (self.fn(self.n) & 1) << 1
                self.n += 1
            prev = cur


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    pdm = Pdm(dut)
    cocotb.start_soon(pdm.run())
    return pdm


async def read_pcm(dut):
    dut.ui_in.value = 0                  # byte_sel=0 -> low byte
    await ClockCycles(dut.clk, 2)
    lo = int(dut.uo_out.value)
    dut.ui_in.value = 1                  # byte_sel=1 -> high byte
    await ClockCycles(dut.clk, 2)
    hi = int(dut.uo_out.value)
    dut.ui_in.value = 0
    return (hi << 8) | lo


async def drive_samples(dut, n_samples):
    await ClockCycles(dut.clk, n_samples * PDM_DIV)


# ---- test 1: DC / constant density ---------------------------------------
@cocotb.test()
async def test_dc_full(dut):
    pdm = await reset(dut)
    pdm.fn = lambda n: 1                 # density 1.0
    await drive_samples(dut, SETTLE_SAMPLES)
    code = await read_pcm(dut)
    assert code == GAIN, f"all-ones -> {code}, expected DC gain {GAIN}"
    dut._log.info(f"DC full-scale: {code} == {GAIN}")


@cocotb.test()
async def test_dc_zero(dut):
    pdm = await reset(dut)
    pdm.fn = lambda n: 0                 # density 0.0
    await drive_samples(dut, SETTLE_SAMPLES)
    code = await read_pcm(dut)
    assert code == 0, f"all-zeros -> {code}, expected 0"
    dut._log.info(f"DC zero: {code} == 0")


@cocotb.test()
async def test_dc_fractions(dut):
    for period, ones, expect in ((2, 1, GAIN // 2), (4, 1, GAIN // 4)):
        pdm = await reset(dut)
        pdm.fn = lambda n, p=period, k=ones: 1 if (n % p) < k else 0
        await drive_samples(dut, SETTLE_SAMPLES)
        code = await read_pcm(dut)
        assert abs(code - expect) <= 2, f"density {ones}/{period} -> {code}, expected ~{expect}"
        dut._log.info(f"DC density {ones}/{period}: {code} ~= {expect}")


# ---- test 2: low-frequency tone -> monotonic tracking --------------------
@cocotb.test()
async def test_tracking(dut):
    pdm = await reset(dut)
    levels = [(8, 1), (4, 1), (2, 1), (4, 3), (1, 1)]   # increasing density patterns
    codes = []
    for period, ones in levels:
        pdm.fn = lambda n, p=period, k=ones: 1 if (n % p) < k else 0
        pdm.n = 0
        await drive_samples(dut, SETTLE_SAMPLES)
        codes.append(await read_pcm(dut))
    dut._log.info(f"tracking codes for increasing density: {codes}")
    for a, b in zip(codes, codes[1:]):
        assert b > a, f"output not monotonic with density: {codes}"


# ---- test 3: saturation / no overflow ------------------------------------
@cocotb.test()
async def test_no_overflow(dut):
    pdm = await reset(dut)
    pdm.fn = lambda n: 1                 # sustained all-ones
    await drive_samples(dut, SETTLE_SAMPLES)
    for _ in range(8):                   # read across several output windows
        code = await read_pcm(dut)
        assert code == GAIN, f"overflow/wrap detected: {code} != {GAIN}"
        await drive_samples(dut, R)      # one more output window
    dut._log.info(f"sustained all-ones stays at full-scale {GAIN} (no wrap)")
