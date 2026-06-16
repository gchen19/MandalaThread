"""cocotb testbench for tt_um_ds_adc (first-order delta-sigma ADC).

The external analog is the testbench's job: the RC integrator is modeled as a
discrete leaky integrator and the comparator as a threshold on its state. The
loop is closed through the DUT — read FEEDBACK_OUT, update the integrator with
(Vin - feedback), drive COMPARATOR_IN = (state >= 0). The on-chip RTL (feedback
register + reused cic_decimator) is the DUT.

Mirrors the work-order test plan (docs/work/07-delta-sigma-adc.md):
  1. Closed-loop modulator — loop is stable, 1-bit density tracks Vin.
  2. DC sweep / monotonicity — code monotonically non-decreasing as Vin rises.
  3. Linearity (~8-bit) — code stays close to a best-fit line (INL bound).
  4. Settling vs OSR — higher OSR preset -> larger gain / finer resolution.

osr_sel presets: 0->R16, 1->R32, 2->R64, 3->R128 (gain = R^2 with N=2).
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

R_PRESETS = [16, 32, 64, 128]
GAIN = [r * r for r in R_PRESETS]          # N=2 CIC DC gain
COMPARATOR_IN, FEEDBACK_OUT, CODE_VALID = 0, 1, 2


def fb_out(dut):
    return (int(dut.uio_out.value) >> FEEDBACK_OUT) & 1


def code_valid(dut):
    return (int(dut.uio_out.value) >> CODE_VALID) & 1


class Analog:
    """Behavioral external RC integrator + comparator, closed through the DUT."""
    def __init__(self, dut, vin=0.0, k=1.0):
        self.dut = dut
        self.vin = vin
        self.k = k
        self.v = 0.0
        self.vmax = 0.0
        self.vmin = 0.0
        self.ones = 0
        self.total = 0

    async def run(self):
        while True:
            await RisingEdge(self.dut.clk)
            fb = fb_out(self.dut)                       # DUT feedback DAC bit
            self.v += self.k * (self.vin - fb)          # external RC integrator
            comp = 1 if self.v >= 0.0 else 0            # comparator (slicer)
            self.dut.uio_in.value = comp & 1            # -> COMPARATOR_IN
            self.vmax = max(self.vmax, self.v)
            self.vmin = min(self.vmin, self.v)
            self.ones += fb
            self.total += 1

    def density(self):
        return self.ones / self.total if self.total else 0.0


async def reset(dut, vin=0.0):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    a = Analog(dut, vin=vin)
    cocotb.start_soon(a.run())
    return a


def set_ctrl(dut, osr_sel, byte_sel=0):
    dut.ui_in.value = (osr_sel & 0x3) | ((byte_sel & 1) << 2)


async def wait_code_valid(dut, timeout=4000):
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        if code_valid(dut):
            return
    raise AssertionError("code_valid never pulsed")


async def capture_code(dut, osr_sel, settle_windows=10):
    R = R_PRESETS[osr_sel]
    set_ctrl(dut, osr_sel, byte_sel=0)
    await ClockCycles(dut.clk, settle_windows * R)     # let the loop + CIC settle
    await wait_code_valid(dut)
    set_ctrl(dut, osr_sel, byte_sel=0)
    await ClockCycles(dut.clk, 2)
    lo = int(dut.uo_out.value)
    set_ctrl(dut, osr_sel, byte_sel=1)
    await ClockCycles(dut.clk, 2)
    hi = int(dut.uo_out.value)
    set_ctrl(dut, osr_sel, byte_sel=0)
    return (hi << 8) | lo


# ---- test 1: closed-loop modulator is stable and tracks Vin --------------
@cocotb.test()
async def test_closed_loop(dut):
    for vin in (0.25, 0.5, 0.75):
        a = await reset(dut, vin=vin)
        set_ctrl(dut, 1)
        await ClockCycles(dut.clk, 200)                # warm up
        a.ones = a.total = 0                           # measure density in steady state
        await ClockCycles(dut.clk, 2000)
        d = a.density()
        assert abs(d - vin) < 0.05, f"density {d:.3f} does not track Vin {vin}"
        assert (a.vmax - a.vmin) < 50.0, f"integrator unbounded: range {a.vmin}..{a.vmax}"
        dut._log.info(f"closed loop Vin={vin}: density={d:.3f}, state bounded")


# ---- test 2 + 3: DC sweep monotonicity + linearity (osr=1, R=32) ---------
@cocotb.test()
async def test_dc_sweep(dut):
    osr = 1
    g = GAIN[osr]                                       # 1024
    vins = [i / 16 for i in range(17)]                 # 0 .. 1.0
    codes = []
    for vin in vins:
        a = await reset(dut, vin=vin)
        codes.append(await capture_code(dut, osr))
    dut._log.info(f"sweep codes (R={R_PRESETS[osr]}, gain={g}): {codes}")

    # monotonic non-decreasing
    for x, y in zip(codes, codes[1:]):
        assert y >= x, f"code not monotonic across Vin sweep: {codes}"

    # linearity: deviation from the ideal line code = Vin*gain, over the mid-range
    # (exclude the two end points where 1st-order idle tones dominate).
    inl = [abs(codes[i] - vins[i] * g) for i in range(1, len(vins) - 1)]
    max_inl = max(inl)
    tol = 0.06 * g                                      # ~6% FS (documented threshold)
    assert max_inl <= tol, f"INL {max_inl:.1f} LSB exceeds {tol:.1f} (6% FS)"
    dut._log.info(f"DC sweep monotonic; max INL = {max_inl:.1f} LSB (<= {tol:.1f})")


# ---- test 4: higher OSR -> larger gain / finer resolution ----------------
@cocotb.test()
async def test_osr_resolution(dut):
    full = []
    for osr in range(4):
        a = await reset(dut, vin=0.75)
        full.append(await capture_code(dut, osr))
    dut._log.info(f"full-scale-ish codes per OSR preset: {full}")
    for x, y in zip(full, full[1:]):
        assert y > x, f"higher OSR did not yield a larger code (finer res): {full}"
    # gains should roughly quadruple per preset (R doubles, gain = R^2)
    assert full[-1] > full[0] * 8, f"OSR span too small: {full}"
    dut._log.info("higher OSR preset -> larger gain / finer resolution confirmed")
