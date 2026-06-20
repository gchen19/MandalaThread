"""cocotb testbench for tt_um_qspi_mem (SoC Arc S-1: QSPI memory subsystem).

The (clean, mutant) oracle from docs/work/10-qspi-memory.md:

  CLEAN
    * PSRAM round-trip: write then read every word of a region of the PSRAM
      model through the fabric -> all match.
    * Flash read: read the expected image bytes from the flash model -> match.
    * Boot ROM / scratch RF: on-chip slaves read back their map.

  MUTANT A  (address-decode bug, `+define+MUTANT_ADDR_DECODE`)
    * PSRAM and FLASH windows alias -> the PSRAM round-trip fails at the FIRST
      aliased address (a write to PSRAM never reaches it; the read returns flash
      data or zero). Caught as a checked mismatch, localized to the first addr.

  MUTANT B  (QSPI command/timing bug, `+define+MUTANT_QSPI_TIMING`)
    * PSRAM uses the wrong read opcode; flash drops its dummy cycles -> the part
      models return garbage / never reach their data phase -> caught as a checked
      mismatch or a bounded TIMEOUT, never a hang.

Which mutant is compiled in is selected by the Makefile via +define+ and passed
to this module through the MUTANT environment variable so the expectations flip.
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

from qspi_models import (
    QSPIPSRAMModel, QSPIFlashModel,
    SCLK, IO0, IO1, CS_FLASH, CS_PSRAM,
)

MUTANT = os.environ.get("MUTANT", "")

# Memory map (mirror wb_fabric.v)
BOOT_ROM_BASE = 0x0000_0000
SCRATCH_BASE  = 0x0100_0000
FLASH_BASE    = 0x0200_0000
PSRAM_BASE    = 0x0300_0000

# host control uio bits
LOAD, GO, WE = 5, 6, 7

TIMEOUT = 4000   # clk cycles to wait for a single transaction's ack


def _set_uio(dut, bit, level):
    v = int(dut.uio_in.value)
    v = (v & ~(1 << bit)) | ((level & 1) << bit)
    dut.uio_in.value = v


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def _pulse(dut, bit):
    _set_uio(dut, bit, 1)
    await RisingEdge(dut.clk)
    _set_uio(dut, bit, 0)
    await RisingEdge(dut.clk)


async def _load_word(dut, value):
    """Push 4 bytes (LSB first) into the host port via the load strobe."""
    for shift in (0, 8, 16, 24):
        dut.ui_in.value = (value >> shift) & 0xFF
        await RisingEdge(dut.clk)
        await _pulse(dut, LOAD)


async def host_write(dut, addr, data):
    await _load_word(dut, addr)
    await _load_word(dut, data)
    _set_uio(dut, WE, 1)
    await RisingEdge(dut.clk)         # let WE settle before GO (avoid bit clobber)
    await _pulse(dut, GO)
    _set_uio(dut, WE, 0)
    await _wait_done(dut)


async def host_read(dut, addr):
    await _load_word(dut, addr)
    await _load_word(dut, 0)
    _set_uio(dut, WE, 0)
    await RisingEdge(dut.clk)
    await _pulse(dut, GO)
    await _wait_done(dut)
    return await _read_result_sync(dut)


async def _wait_done(dut):
    """Poll the STATUS escape until busy clears, with a bounded timeout."""
    dut.ui_in.value = 0xFC          # ui_in[7:2]=111111 -> status escape
    for _ in range(TIMEOUT):
        await RisingEdge(dut.clk)
        if (int(dut.uo_out.value) & 1) == 0:
            return
    raise TimeoutError("transaction did not complete within timeout (bus hang?)")


async def _read_result_sync(dut):
    word = 0
    for idx in range(4):
        dut.ui_in.value = idx
        await RisingEdge(dut.clk)
        byte = int(dut.uo_out.value) & 0xFF
        word |= byte << (8 * idx)
    return word & 0xFFFFFFFF


# ===========================================================================
@cocotb.test()
async def test_onchip_rom_and_scratch(dut):
    """Boot ROM reads its image; scratch RF round-trips. (on-chip sanity)"""
    await reset(dut)
    # Boot ROM signature words (mirror boot_rom.v).
    assert (await _read_word(dut, BOOT_ROM_BASE + 0)) == 0xB007C0DE
    assert (await _read_word(dut, BOOT_ROM_BASE + 8)) == 0xDEADBEEF

    # Scratch RF: write/read several words.
    for i in range(4):
        await host_write(dut, SCRATCH_BASE + i * 4, 0xCAFE0000 | i)
    for i in range(4):
        got = await _read_word(dut, SCRATCH_BASE + i * 4)
        assert got == (0xCAFE0000 | i), \
            f"scratch[{i}] = 0x{got:08X} != 0x{0xCAFE0000 | i:08X}"
    dut._log.info("on-chip ROM + scratch RF verified")


async def _read_word(dut, addr):
    await _load_word(dut, addr)
    await _load_word(dut, 0)
    _set_uio(dut, WE, 0)
    await RisingEdge(dut.clk)
    await _pulse(dut, GO)
    await _wait_done(dut)
    return await _read_result_sync(dut)


# ===========================================================================
@cocotb.test()
async def test_psram_roundtrip(dut):
    """CLEAN: write then read every word of a PSRAM region -> all match.
       MUTANT A: aliasing -> fails at the first address.
       MUTANT B: wrong opcode -> garbage / timeout caught."""
    await reset(dut)
    psram = QSPIPSRAMModel(dut)
    flash = QSPIFlashModel(dut, image=bytes(64), dummy=8)
    cocotb.start_soon(psram.run())
    cocotb.start_soon(flash.run())

    N = 8
    pattern = [(0xA5A50000 ^ (i * 0x01010101)) & 0xFFFFFFFF for i in range(N)]

    if MUTANT in ("A", "B"):
        # The first PSRAM access must be CAUGHT (mismatch or timeout).
        caught = False
        try:
            await host_write(dut, PSRAM_BASE + 0, pattern[0])
            got = await _read_word(dut, PSRAM_BASE + 0)
            if got != pattern[0]:
                caught = True
                dut._log.info(
                    f"MUTANT {MUTANT}: first PSRAM addr mismatch "
                    f"0x{got:08X} != 0x{pattern[0]:08X} (caught)")
        except TimeoutError as e:
            caught = True
            dut._log.info(f"MUTANT {MUTANT}: caught bounded timeout: {e}")
        assert caught, f"MUTANT {MUTANT} not caught — round-trip wrongly passed"
        return

    # CLEAN: write all, then read all back.
    for i in range(N):
        await host_write(dut, PSRAM_BASE + i * 4, pattern[i])
    for i in range(N):
        got = await _read_word(dut, PSRAM_BASE + i * 4)
        assert got == pattern[i], \
            f"PSRAM word {i} @0x{PSRAM_BASE + i*4:08X}: " \
            f"0x{got:08X} != 0x{pattern[i]:08X}"
    dut._log.info(f"PSRAM round-trip of {N} words OK")


# ===========================================================================
@cocotb.test()
async def test_flash_read(dut):
    """CLEAN: flash read returns the expected image bytes.
       MUTANT B: dropped dummy cycles -> mismatch / timeout caught."""
    await reset(dut)
    # Build a recognizable flash image: big-endian words.
    words = [0xCAFEBABE, 0x12345678, 0xDEADC0DE, 0x0BADF00D]
    image = bytearray()
    for w in words:
        image += bytes([(w >> 24) & 0xFF, (w >> 16) & 0xFF, (w >> 8) & 0xFF, w & 0xFF])

    psram = QSPIPSRAMModel(dut)
    flash = QSPIFlashModel(dut, image=bytes(image), dummy=8)
    cocotb.start_soon(psram.run())
    cocotb.start_soon(flash.run())

    if MUTANT == "B":
        caught = False
        try:
            got = await _read_word(dut, FLASH_BASE + 0)
            if got != words[0]:
                caught = True
                dut._log.info(
                    f"MUTANT B: flash read garbage 0x{got:08X} != "
                    f"0x{words[0]:08X} (caught)")
        except TimeoutError as e:
            caught = True
            dut._log.info(f"MUTANT B: caught bounded timeout: {e}")
        assert caught, "MUTANT B not caught — flash read wrongly passed"
        return

    if MUTANT == "A":
        # Aliasing affects PSRAM<-FLASH; flash itself still reads. Sanity it works.
        got = await _read_word(dut, FLASH_BASE + 0)
        assert got == words[0], f"flash[0] 0x{got:08X} != 0x{words[0]:08X}"
        dut._log.info("MUTANT A: flash read still correct (alias hits PSRAM side)")
        return

    for i, expect in enumerate(words):
        got = await _read_word(dut, FLASH_BASE + i * 4)
        assert got == expect, \
            f"flash word {i} @0x{FLASH_BASE + i*4:08X}: " \
            f"0x{got:08X} != 0x{expect:08X}"
    dut._log.info(f"flash read of {len(words)} words OK")
