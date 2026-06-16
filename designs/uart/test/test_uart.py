"""cocotb testbench for tt_um_uart (8N1 UART, independent TX + RX).

Mirrors the work-order test plan (docs/work/01-uart.md):
  1. TX frame timing — exact 8N1 waveform + tx_busy envelope.
  2. RX of a host-generated waveform — rx_valid pulse, rx_data, frame_err low.
  3. Loopback — uart_rx wired to uart_tx; a byte stream survives the round trip.
  4. Framing-error injection — a low stop bit raises frame_err (not silently accepted).

BAUD_DIV mirrors the RTL localparam: 27 clk per 16x oversample tick => 432 clk/bit.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

BAUD_DIV = 27
OS = 16
BIT = BAUD_DIV * OS  # 432 clk per bit


# ---- output field accessors (per the info.yaml pin packing) ---------------
def uart_tx(dut):
    return int(dut.uo_out.value) & 1


def rx_valid(dut):
    return (int(dut.uo_out.value) >> 1) & 1


def frame_err(dut):
    return (int(dut.uo_out.value) >> 2) & 1


def rx_data(dut):
    lo = (int(dut.uo_out.value) >> 3) & 0x1F   # rx_data[4:0]
    hi = (int(dut.uio_out.value) >> 3) & 0x07  # rx_data[7:5]
    return (hi << 5) | lo


def tx_busy(dut):
    return (int(dut.uio_out.value) >> 2) & 1


# ---- helpers --------------------------------------------------------------
async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0b10          # uart_rx idle high, tx_start low
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


def drive_rx(dut, bit, tx_start=0):
    """Drive uart_rx (uio_in[1]) and tx_start (uio_in[0])."""
    dut.uio_in.value = ((bit & 1) << 1) | (tx_start & 1)


async def host_send_byte(dut, byte, stop=1):
    """Bit-bang an 8N1 frame onto uart_rx, one bit per BIT clocks, LSB-first."""
    drive_rx(dut, 0)                          # start bit
    await ClockCycles(dut.clk, BIT)
    for i in range(8):
        drive_rx(dut, (byte >> i) & 1)
        await ClockCycles(dut.clk, BIT)
    drive_rx(dut, stop)                       # stop bit (1 = good frame)
    await ClockCycles(dut.clk, BIT)
    drive_rx(dut, 1)                          # return to idle high


async def await_rx(dut, timeout_bits=14):
    """Wait for an rx_valid pulse; return (rx_data, frame_err) captured with it."""
    for _ in range(BIT * timeout_bits):
        await RisingEdge(dut.clk)
        if rx_valid(dut):
            return rx_data(dut), frame_err(dut)
    raise AssertionError("rx_valid never pulsed")


# ---- test 1: TX frame timing ----------------------------------------------
@cocotb.test()
async def test_tx_frame(dut):
    await reset(dut)
    byte = 0xB3
    dut.ui_in.value = byte
    drive_rx(dut, 1, tx_start=1)              # 1-cycle tx_start strobe (rx held idle)
    await RisingEdge(dut.clk)
    drive_rx(dut, 1, tx_start=0)

    # Wait for the frame to actually begin, then sample each bit at its centre.
    while tx_busy(dut) == 0:
        await RisingEdge(dut.clk)
    await ClockCycles(dut.clk, BIT // 2)

    expected = [0] + [(byte >> i) & 1 for i in range(8)] + [1]  # start, d0..d7, stop
    sampled = []
    for k in range(10):
        sampled.append(uart_tx(dut))
        assert tx_busy(dut) == 1, f"tx_busy dropped mid-frame at bit {k}"
        await ClockCycles(dut.clk, BIT)
    assert sampled == expected, f"TX frame {sampled} != expected {expected}"

    # After the stop bit, the line idles high and tx_busy clears.
    await ClockCycles(dut.clk, BIT)
    assert tx_busy(dut) == 0, "tx_busy stuck high after frame"
    assert uart_tx(dut) == 1, "uart_tx not idle-high after frame"
    dut._log.info(f"TX 8N1 of 0x{byte:02X} verified: {sampled}")


# ---- test 2: RX of a host waveform ----------------------------------------
@cocotb.test()
async def test_rx_host_waveform(dut):
    await reset(dut)
    for byte in (0xA5, 0x3C):
        sender = cocotb.start_soon(host_send_byte(dut, byte))
        got, err = await await_rx(dut)
        await sender
        assert got == byte, f"RX got 0x{got:02X}, expected 0x{byte:02X}"
        assert err == 0, f"unexpected frame_err on clean frame 0x{byte:02X}"
        dut._log.info(f"RX recovered 0x{byte:02X} (frame_err=0)")


# ---- test 3: loopback ------------------------------------------------------
@cocotb.test()
async def test_loopback(dut):
    await reset(dut)
    start_cell = [0]

    async def loopback():
        # Continuously wire uart_rx (uio_in[1]) <- uart_tx (uo_out[0]),
        # while preserving the tx_start bit we pulse via start_cell.
        while True:
            await RisingEdge(dut.clk)
            dut.uio_in.value = (uart_tx(dut) << 1) | (start_cell[0] & 1)

    cocotb.start_soon(loopback())
    await RisingEdge(dut.clk)

    rng = random.Random(0xC0FFEE)
    stream = [0x00, 0xFF] + [rng.randrange(256) for _ in range(3)]
    for byte in stream:
        dut.ui_in.value = byte
        await RisingEdge(dut.clk)
        start_cell[0] = 1                     # tx_start strobe (1 clk)
        await RisingEdge(dut.clk)
        start_cell[0] = 0
        got, err = await await_rx(dut, timeout_bits=16)
        assert got == byte, f"loopback got 0x{got:02X}, sent 0x{byte:02X}"
        assert err == 0, f"loopback frame_err on 0x{byte:02X}"
        while tx_busy(dut) == 1:              # let TX settle before next byte
            await RisingEdge(dut.clk)
        dut._log.info(f"loopback 0x{byte:02X} OK")


# ---- test 4: framing-error injection --------------------------------------
@cocotb.test()
async def test_framing_error(dut):
    await reset(dut)
    byte = 0x5A
    sender = cocotb.start_soon(host_send_byte(dut, byte, stop=0))  # bad stop bit
    got, err = await await_rx(dut)
    await sender
    assert err == 1, "frame_err not raised on bad stop bit"
    assert got == byte, f"byte not surfaced on framing error: 0x{got:02X}"
    dut._log.info(f"framing error flagged on 0x{byte:02X} (rx_data still 0x{got:02X})")
