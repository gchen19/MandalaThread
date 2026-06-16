"""cocotb testbench for tt_um_spi (dual-role SPI, 4 CPOL/CPHA modes).

Mirrors the work-order test plan (docs/work/02-spi.md):
  1. DUT master drives a behavioral slave (all 4 modes).
  2. DUT slave receives from a behavioral master (all 4 modes), full-duplex.
  3. Master<->slave loopback (DUT + behavioral counterpart) in every mode.
  4. High-Z check: slave MISO uio_oe released when CS high, driven when low.
  5. `done` strobes once per byte; rx_byte stable after done.

The DUT runs the slave in the clk domain via a 2-FF synchronizer + edge detect,
so the behavioral master uses a slow SCLK (HALF clk cycles per phase). tx_byte is
the whole ui_in byte latched at the latch point, so its low bits carry the
role/cpol/cpha config — the checks compare against that exact latched value.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

HALF = 8  # SCLK half-period in clk cycles (>= DUT SCLK_DIV and sync latency)

# uio bit positions
SCLK, MOSI, MISO, CS, DONE = 0, 1, 2, 3, 4


def getbit(val, b):
    return (int(val) >> b) & 1


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = (1 << CS)  # CS idle high (deasserted)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


class Bus:
    """Drives the DUT's uio_in bits without clobbering the others."""

    def __init__(self, dut):
        self.dut = dut
        self.v = (1 << CS)

    def set(self, bit, level):
        self.v = (self.v & ~(1 << bit)) | ((level & 1) << bit)
        self.dut.uio_in.value = self.v


def mode_ui(role, cpol, cpha, tx_high, start=0):
    """Build a ui_in byte: low bits = config, high nibble = tx payload."""
    return ((tx_high & 0xF) << 4) | (start << 3) | (cpha << 2) | (cpol << 1) | role


# --------------------------------------------------------------------------
# Behavioral SLAVE: reacts to the DUT-master's SCLK/CS, captures MOSI, drives
# MISO. Returns the byte it captured via result['rx'].
# --------------------------------------------------------------------------
async def behavioral_slave(dut, bus, cpol, cpha, tx_byte, result):
    sample_on_rising = (cpol == cpha)
    tx_bits = [(tx_byte >> (7 - i)) & 1 for i in range(8)]

    # wait for CS assert (active low)
    while getbit(dut.uio_out.value, CS) == 1:
        await RisingEdge(dut.clk)

    out_idx = 0
    if cpha == 0:
        bus.set(MISO, tx_bits[0])
        out_idx = 1

    prev = getbit(dut.uio_out.value, SCLK)
    rx, nbits = 0, 0
    while nbits < 8 and getbit(dut.uio_out.value, CS) == 0:
        await RisingEdge(dut.clk)
        sclk = getbit(dut.uio_out.value, SCLK)
        rising, falling = (sclk and not prev), (not sclk and prev)
        prev = sclk
        sample = (rising and sample_on_rising) or (falling and not sample_on_rising)
        shift = (rising and not sample_on_rising) or (falling and sample_on_rising)
        if sample:
            rx = ((rx << 1) | getbit(dut.uio_out.value, MOSI)) & 0xFF
            nbits += 1
        if shift and out_idx < 8:
            bus.set(MISO, tx_bits[out_idx])
            out_idx += 1
    result["rx"] = rx


# --------------------------------------------------------------------------
# Behavioral MASTER: generates SCLK/CS/MOSI for the DUT-slave, samples MISO.
# Returns the byte it captured (should equal the DUT-slave's tx_byte).
# --------------------------------------------------------------------------
async def behavioral_master(dut, bus, cpol, cpha, tx_byte, result):
    sample_on_rising = (cpol == cpha)
    tx_bits = [(tx_byte >> (7 - i)) & 1 for i in range(8)]

    bus.set(SCLK, cpol)
    bus.set(CS, 1)
    await ClockCycles(dut.clk, HALF)
    bus.set(CS, 0)                       # DUT-slave latches its tx_byte here
    await ClockCycles(dut.clk, HALF)

    mi = 0
    if cpha == 0:
        bus.set(MOSI, tx_bits[0])
        mi = 1
        await ClockCycles(dut.clk, HALF)

    sclk = cpol
    rx = 0
    for _ in range(16):
        sclk ^= 1
        bus.set(SCLK, sclk)
        rising, falling = (sclk == 1), (sclk == 0)
        sample = (rising and sample_on_rising) or (falling and not sample_on_rising)
        shift = (rising and not sample_on_rising) or (falling and sample_on_rising)
        if shift and mi < 8:
            bus.set(MOSI, tx_bits[mi])
            mi += 1
        await ClockCycles(dut.clk, HALF)
        if sample:
            rx = ((rx << 1) | getbit(dut.uio_out.value, MISO)) & 0xFF

    bus.set(CS, 1)                       # deassert -> DUT latches rx_byte, releases MISO
    await ClockCycles(dut.clk, HALF)
    result["rx"] = rx


# ---- test 1 + 3a: DUT master drives behavioral slave (full-duplex) ---------
@cocotb.test()
async def test_master_modes(dut):
    await reset(dut)
    bus = Bus(dut)
    for cpol in (0, 1):
        for cpha in (0, 1):
            m_tx = mode_ui(0, cpol, cpha, tx_high=0xA, start=0)  # start pulsed below
            s_tx = 0x3C | (cpol << 1)                            # behavioral slave's byte
            dut.ui_in.value = m_tx
            res = {}
            slave = cocotb.start_soon(behavioral_slave(dut, bus, cpol, cpha, s_tx, res))

            # one-cycle start strobe
            await RisingEdge(dut.clk)
            await RisingEdge(dut.clk)              # let ui_in settle
            # pulse start (bit3) for exactly one clk
            dut.ui_in.value = m_tx | (1 << 3)
            await RisingEdge(dut.clk)
            dut.ui_in.value = m_tx & ~(1 << 3)

            # wait for done
            for _ in range(40 * HALF):
                await RisingEdge(dut.clk)
                if getbit(dut.uio_out.value, DONE):
                    break
            else:
                assert False, f"master mode({cpol},{cpha}): no done"
            await slave

            rx = int(dut.uo_out.value)
            assert rx == s_tx, f"mode({cpol},{cpha}) master rx 0x{rx:02X} != 0x{s_tx:02X}"
            assert res["rx"] == (m_tx | (1 << 3)), \
                f"mode({cpol},{cpha}) slave captured 0x{res['rx']:02X} != 0x{(m_tx|(1<<3)):02X}"
            dut._log.info(f"master mode({cpol},{cpha}): rx=0x{rx:02X} peer=0x{res['rx']:02X} OK")
            await ClockCycles(dut.clk, HALF)


# ---- test 2 + 3b: DUT slave receives from behavioral master (full-duplex) --
@cocotb.test()
async def test_slave_modes(dut):
    await reset(dut)
    bus = Bus(dut)
    for cpol in (0, 1):
        for cpha in (0, 1):
            s_tx = mode_ui(1, cpol, cpha, tx_high=0x9)   # DUT-slave's latched tx_byte
            m_tx = 0xC3                                  # behavioral master's byte
            dut.ui_in.value = s_tx
            await ClockCycles(dut.clk, 2)

            res = {}
            await behavioral_master(dut, bus, cpol, cpha, m_tx, res)

            rx = int(dut.uo_out.value)
            assert rx == m_tx, f"mode({cpol},{cpha}) slave rx 0x{rx:02X} != 0x{m_tx:02X}"
            assert res["rx"] == s_tx, \
                f"mode({cpol},{cpha}) master captured 0x{res['rx']:02X} != 0x{s_tx:02X}"
            dut._log.info(f"slave mode({cpol},{cpha}): rx=0x{rx:02X} peer=0x{res['rx']:02X} OK")
            await ClockCycles(dut.clk, HALF)


# ---- test 4: dynamic tristate (high-Z) on slave MISO ----------------------
@cocotb.test()
async def test_slave_tristate(dut):
    await reset(dut)
    bus = Bus(dut)
    dut.ui_in.value = mode_ui(1, 0, 0, tx_high=0x5)   # slave mode
    bus.set(CS, 1)                                    # CS deasserted
    await ClockCycles(dut.clk, 4)
    assert getbit(dut.uio_oe.value, MISO) == 0, "MISO not released (high-Z) with CS high"

    bus.set(CS, 0)                                    # CS asserted
    await ClockCycles(dut.clk, 4)
    assert getbit(dut.uio_oe.value, MISO) == 1, "MISO not driven with CS asserted"

    bus.set(CS, 1)
    await ClockCycles(dut.clk, 4)
    assert getbit(dut.uio_oe.value, MISO) == 0, "MISO not re-released after CS deassert"
    dut._log.info("slave MISO dynamic tristate verified")


# ---- test 5: done strobes once, rx_byte stable -----------------------------
@cocotb.test()
async def test_done_strobe(dut):
    await reset(dut)
    bus = Bus(dut)
    cpol, cpha = 0, 0
    m_tx = mode_ui(0, cpol, cpha, tx_high=0x7)
    s_tx = 0x99
    dut.ui_in.value = m_tx
    res = {}
    cocotb.start_soon(behavioral_slave(dut, bus, cpol, cpha, s_tx, res))
    await RisingEdge(dut.clk)
    dut.ui_in.value = m_tx | (1 << 3)
    await RisingEdge(dut.clk)
    dut.ui_in.value = m_tx & ~(1 << 3)

    done_count = 0
    rx_at_done = None
    for _ in range(40 * HALF):
        await RisingEdge(dut.clk)
        if getbit(dut.uio_out.value, DONE):
            done_count += 1
            rx_at_done = int(dut.uo_out.value)
    assert done_count == 1, f"done strobed {done_count} times, expected 1"
    assert rx_at_done == s_tx, f"rx_byte at done 0x{rx_at_done:02X} != 0x{s_tx:02X}"
    # rx_byte still stable a while later
    await ClockCycles(dut.clk, 4 * HALF)
    assert int(dut.uo_out.value) == s_tx, "rx_byte not stable after done"
    dut._log.info("done strobes once; rx_byte stable")
