"""cocotb testbench for tt_um_i2c (7-bit I2C master + slave, open-drain).

Mirrors the work-order test plan (docs/work/03-i2c.md). A behavioral I2C bus
model resolves SCL and SDA as the wired-AND of every driver plus the pull-up: a
line is high only if every driver (DUT + behavioral counterpart) has released it.

The central guard (`bus_driver`) runs on every clock: the RTL must NEVER drive a
bus line high — `uio_out[1:0]` must be 0, and whenever a line resolves high the
DUT's `uio_oe` for that line must be 0 (released).

DUT identity address is the localparam I2C_ADDR = 0x42.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

ADDR = 0x42
Q = 12          # behavioral-master quarter-bit, in clk cycles
SCL_BIT, SDA_BIT = 0, 1
DONE_BIT, ACK_BIT, BUSY_BIT = 2, 3, 4


class Bus:
    """Wired-AND open-drain bus: low if any driver pulls low, else pulled high."""

    def __init__(self, dut):
        self.dut = dut
        self.scl_low = False     # behavioral side intents
        self.sda_low = False

    def dut_scl_low(self):
        return (int(self.dut.uio_oe.value) >> SCL_BIT) & 1

    def dut_sda_low(self):
        return (int(self.dut.uio_oe.value) >> SDA_BIT) & 1

    def r_scl(self):
        return 0 if (self.scl_low or self.dut_scl_low()) else 1

    def r_sda(self):
        return 0 if (self.sda_low or self.dut_sda_low()) else 1


def status(dut, bit):
    return (int(dut.uio_out.value) >> bit) & 1


async def bus_driver(dut, bus):
    """Resolve the bus onto uio_in each clk and enforce the open-drain contract."""
    while True:
        await RisingEdge(dut.clk)
        if not (dut.uio_out.value.is_resolvable and dut.uio_oe.value.is_resolvable):
            dut.uio_in.value = 0b11        # bus idle high until the DUT resolves out of reset
            continue
        # RTL must never drive a bus line high.
        assert (int(dut.uio_out.value) & 0b11) == 0, "RTL drove uio_out[1:0] != 0 (would force a line high)"
        if bus.r_scl() == 1:
            assert bus.dut_scl_low() == 0, "SCL high but DUT uio_oe[SCL]=1 (driving against pull-up)"
        if bus.r_sda() == 1:
            assert bus.dut_sda_low() == 0, "SDA high but DUT uio_oe[SDA]=1 (driving against pull-up)"
        dut.uio_in.value = (bus.r_sda() << SDA_BIT) | (bus.r_scl() << SCL_BIT)


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bus = Bus(dut)
    cocotb.start_soon(bus_driver(dut, bus))
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0b11           # bus idle high
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 3)
    return bus


# ==========================================================================
# Behavioral I2C MASTER (active) — drives the bus for DUT-slave tests.
# ==========================================================================
async def bm_clock_bit_out(dut, bus, sda_low):
    bus.scl_low = True
    bus.sda_low = sda_low            # set data while SCL low
    await ClockCycles(dut.clk, Q)
    bus.scl_low = False              # release SCL (high)
    await ClockCycles(dut.clk, 2 * Q)
    bus.scl_low = True               # SCL low
    await ClockCycles(dut.clk, Q)


async def bm_clock_bit_in(dut, bus):
    bus.scl_low = True
    bus.sda_low = False              # release SDA so the slave / pull-up drives it
    await ClockCycles(dut.clk, Q)
    bus.scl_low = False
    await ClockCycles(dut.clk, Q)
    bit = bus.r_sda()                # sample while SCL high
    await ClockCycles(dut.clk, Q)
    bus.scl_low = True
    await ClockCycles(dut.clk, Q)
    return bit


async def bm_start(dut, bus):
    bus.scl_low = False
    bus.sda_low = False
    await ClockCycles(dut.clk, Q)
    bus.sda_low = True               # SDA low while SCL high = START
    await ClockCycles(dut.clk, Q)
    bus.scl_low = True
    await ClockCycles(dut.clk, Q)


async def bm_stop(dut, bus):
    bus.scl_low = True
    bus.sda_low = True
    await ClockCycles(dut.clk, Q)
    bus.scl_low = False              # SCL high, SDA low
    await ClockCycles(dut.clk, 2 * Q)
    bus.sda_low = False              # SDA rises while SCL high = STOP
    await ClockCycles(dut.clk, Q)


async def bm_send_byte(dut, bus, byte):
    for i in range(8):
        await bm_clock_bit_out(dut, bus, sda_low=(((byte >> (7 - i)) & 1) == 0))
    return await bm_clock_bit_in(dut, bus)        # returns ACK bit (0 = ACK)


async def bm_read_byte(dut, bus, ack):
    val = 0
    for _ in range(8):
        val = (val << 1) | await bm_clock_bit_in(dut, bus)
    # send ACK (drive low) or NACK (release)
    await bm_clock_bit_out(dut, bus, sda_low=ack)
    return val


# ==========================================================================
# Behavioral I2C SLAVE (reactive) — responds for DUT-master tests.
# ==========================================================================
async def behavioral_slave(dut, bus, own_addr, mem, result, stretch=False):
    bus.scl_low = False
    bus.sda_low = False
    prev_scl = bus.r_scl()
    prev_sda = bus.r_sda()

    # wait for START
    while True:
        await RisingEdge(dut.clk)
        scl, sda = bus.r_scl(), bus.r_sda()
        if prev_scl == 1 and scl == 1 and prev_sda == 1 and sda == 0:
            break
        prev_scl, prev_sda = scl, sda

    state = "addr"
    bit, shift, matched, rw = 0, 0, False, 0
    out_bits = []
    result.setdefault("rx", None)
    result["addr_match"] = None
    stretched = False
    prev_scl = bus.r_scl()
    prev_sda = bus.r_sda()

    while True:
        await RisingEdge(dut.clk)
        scl, sda = bus.r_scl(), bus.r_sda()
        rise = scl and not prev_scl
        fall = (not scl) and prev_scl
        stop = (prev_scl and scl and prev_sda == 0 and sda == 1)
        if stop:
            break

        if fall:
            if state in ("addr", "write"):
                bus.sda_low = (matched if (bit == 8 and state == "addr")
                               else True if (bit == 8 and state == "write")
                               else False)
            elif state == "read":
                bus.sda_low = (out_bits[bit] == 0) if bit < 8 else False
            # one-shot clock stretch right after the address byte
            if stretch and state in ("write", "read") and not stretched:
                stretched = True
                bus.scl_low = True
                await ClockCycles(dut.clk, 6 * Q)
                assert status(dut, BUSY_BIT) == 1, "master gave up during clock stretch"
                bus.scl_low = False
                # the master was parked in its SCL-high wait, so SCL goes high the
                # instant we release; force prev_scl low so the resume reads as a rise.
                prev_scl, prev_sda = 0, bus.r_sda()
                continue

        if rise:
            if bit < 8:
                if state in ("addr", "write"):
                    shift = ((shift << 1) | sda) & 0xFF
                bit += 1
                if bit == 8:                       # byte just completed; decide ACK now
                    if state == "addr":
                        matched = (shift >> 1) == own_addr
                        rw = shift & 1
                        result["addr_match"] = matched
                    elif state == "write":
                        result["rx"] = shift
                        mem = shift
            else:                                  # the 9th (ACK) clock
                if state == "addr":
                    if not matched:
                        state = "wait"
                    elif rw:
                        state = "read"
                        out_bits = [(mem >> (7 - i)) & 1 for i in range(8)]
                    else:
                        state = "write"
                elif state == "read":
                    state = "wait"
                bit, shift = 0, 0
        prev_scl, prev_sda = scl, sda

    result["mem"] = mem


# ==========================================================================
# Helpers for DUT-as-master
# ==========================================================================
def ui_master(rw, tx_high, start=0):
    return ((tx_high & 0xF) << 4) | (start << 3) | (rw << 2) | (1 << 1 if start else 0) | 1


async def dut_master_xfer(dut, rw, tx_high):
    """Drive role=master, pulse start; returns the latched tx_byte value."""
    base = (tx_high << 4) | (rw << 2) | 0b001          # role=1, start=0
    dut.ui_in.value = base
    await ClockCycles(dut.clk, 2)
    latched = base | (1 << 1)                          # start bit set during the strobe
    dut.ui_in.value = latched
    await RisingEdge(dut.clk)
    dut.ui_in.value = base
    return latched


async def wait_done(dut, timeout=4000):
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        if status(dut, DONE_BIT) == 1:
            return True
    return False


# ---- test 1: behavioral bus resolution sanity ----------------------------
@cocotb.test()
async def test_bus_resolution(dut):
    bus = await reset(dut)                # DUT in reset/idle, releases bus
    bus.scl_low = False; bus.sda_low = False
    await ClockCycles(dut.clk, 2)
    assert bus.r_scl() == 1 and bus.r_sda() == 1, "both released should resolve high"
    bus.sda_low = True
    await ClockCycles(dut.clk, 2)
    assert bus.r_sda() == 0, "one driver low should pull the line low"
    bus.sda_low = False
    await ClockCycles(dut.clk, 2)
    assert bus.r_sda() == 1, "release should return to pull-up high"
    dut._log.info("open-drain bus resolution verified")


# ---- test 2: DUT master writes to behavioral slave -----------------------
@cocotb.test()
async def test_master_write(dut):
    bus = await reset(dut)
    res = {}
    cocotb.start_soon(behavioral_slave(dut, bus, ADDR, 0, res))
    latched = await dut_master_xfer(dut, rw=0, tx_high=0xB)
    assert await wait_done(dut), "master write never completed"
    assert res["addr_match"] is True, "slave did not see address match"
    assert status(dut, ACK_BIT) == 1, "master did not see address ACK"
    assert res["rx"] == latched, f"slave got 0x{res['rx']:02X}, master sent 0x{latched:02X}"
    dut._log.info(f"master wrote 0x{latched:02X}, slave received it; addr ACKed")


# ---- test 3: DUT master reads from behavioral slave ----------------------
@cocotb.test()
async def test_master_read(dut):
    bus = await reset(dut)
    res = {}
    cocotb.start_soon(behavioral_slave(dut, bus, ADDR, 0x5C, res))
    await dut_master_xfer(dut, rw=1, tx_high=0x0)
    assert await wait_done(dut), "master read never completed"
    assert res["addr_match"] is True
    assert int(dut.uo_out.value) == 0x5C, f"master rx 0x{int(dut.uo_out.value):02X} != 0x5C"
    dut._log.info("master read 0x5C from slave")


# ---- test 4: write-then-read round-trip ----------------------------------
@cocotb.test()
async def test_write_then_read(dut):
    bus = await reset(dut)
    res = {}
    cocotb.start_soon(behavioral_slave(dut, bus, ADDR, 0, res))
    latched = await dut_master_xfer(dut, rw=0, tx_high=0x6)
    assert await wait_done(dut), "write phase never completed"
    await ClockCycles(dut.clk, 4 * Q)
    # the behavioral slave kept the written byte in mem; read it back
    res2 = {}
    cocotb.start_soon(behavioral_slave(dut, bus, ADDR, latched, res2))
    await dut_master_xfer(dut, rw=1, tx_high=0x0)
    assert await wait_done(dut), "read phase never completed"
    assert int(dut.uo_out.value) == latched, \
        f"round-trip mismatch: wrote 0x{latched:02X}, read 0x{int(dut.uo_out.value):02X}"
    dut._log.info(f"write-then-read round-trip of 0x{latched:02X} OK")


# ---- test 5: NACK on address mismatch ------------------------------------
@cocotb.test()
async def test_master_nack(dut):
    bus = await reset(dut)
    res = {}
    cocotb.start_soon(behavioral_slave(dut, bus, ADDR ^ 0x1, 0, res))   # wrong address
    await dut_master_xfer(dut, rw=0, tx_high=0x3)
    assert await wait_done(dut), "master did not finish after NACK"
    assert res["addr_match"] is False, "slave should not have matched"
    assert status(dut, ACK_BIT) == 0, "master should have seen NACK (ack=0)"
    dut._log.info("address mismatch -> NACK observed, master aborted")


# ---- test 6: clock stretch honored ---------------------------------------
@cocotb.test()
async def test_clock_stretch(dut):
    bus = await reset(dut)
    res = {}
    cocotb.start_soon(behavioral_slave(dut, bus, ADDR, 0, res, stretch=True))
    latched = await dut_master_xfer(dut, rw=0, tx_high=0x9)
    assert await wait_done(dut, timeout=8000), "master never completed through a stretch"
    assert res["rx"] == latched, f"stretch corrupted data: 0x{res['rx']:02X} != 0x{latched:02X}"
    dut._log.info("master honored clock stretch; byte intact")


# ---- test 7: DUT slave receives from behavioral master -------------------
@cocotb.test()
async def test_slave_write(dut):
    bus = await reset(dut)
    dut.ui_in.value = 0                  # role=slave
    await ClockCycles(dut.clk, 2)
    await bm_start(dut, bus)
    ack = await bm_send_byte(dut, bus, (ADDR << 1) | 0)   # addr + write
    assert ack == 0, "DUT slave did not ACK its address"
    data_ack = await bm_send_byte(dut, bus, 0x77)
    assert data_ack == 0, "DUT slave did not ACK the data byte"
    await bm_stop(dut, bus)
    await ClockCycles(dut.clk, 4)
    assert int(dut.uo_out.value) == 0x77, f"DUT slave rx 0x{int(dut.uo_out.value):02X} != 0x77"
    dut._log.info("DUT slave received 0x77 and ACKed")


# ---- test 8: DUT slave transmits to behavioral master --------------------
@cocotb.test()
async def test_slave_read(dut):
    bus = await reset(dut)
    # slave returns the byte latched from ui_in at address-match.
    # ui_in low bits at match = {rw,start,role}={0,0,0}; high nibble is ours.
    dut.ui_in.value = (0xA << 4)         # role=slave(0); tx_byte = 0xA0
    await ClockCycles(dut.clk, 2)
    await bm_start(dut, bus)
    ack = await bm_send_byte(dut, bus, (ADDR << 1) | 1)   # addr + read
    assert ack == 0, "DUT slave did not ACK its address (read)"
    val = await bm_read_byte(dut, bus, ack=False)         # master NACKs single byte
    await bm_stop(dut, bus)
    assert val == 0xA0, f"DUT slave transmitted 0x{val:02X} != 0xA0"
    dut._log.info("DUT slave transmitted 0xA0")


# ---- test 9: DUT slave NACKs a non-matching address ----------------------
@cocotb.test()
async def test_slave_nack(dut):
    bus = await reset(dut)
    dut.ui_in.value = 0                  # role=slave
    await ClockCycles(dut.clk, 2)
    await bm_start(dut, bus)
    ack = await bm_send_byte(dut, bus, ((ADDR ^ 0x2) << 1) | 0)   # wrong address
    assert ack == 1, "DUT slave should NACK a non-matching address (line released)"
    await bm_stop(dut, bus)
    dut._log.info("DUT slave NACKed a non-matching address")
