"""cocotb testbench for tt_um_qspi_boot (SoC Arc S-3: boot from QSPI).

The (clean, mutant) oracle from docs/work/12-qspi-boot.md. At reset the core
fetches the first-stage bootloader from the on-chip boot ROM; the bootloader
reads the application image header from the QSPI FLASH model, copies the payload
into the QSPI PSRAM model (via the S-1 controllers), and jumps to the entry in
PSRAM. The booted application prints a UART banner and raises a GPIO DONE flag.

  CLEAN
    * The banner "TW-BOOT OK\\n" appears on the UART-TX line; every byte matches,
      and the first banner byte arrives at/after the expected boot cycle (the
      boot copy is slow QSPI, so the banner cannot appear "too early"). The GPIO
      DONE flag (uo_out[7]) is raised. Localized: the assertion reports the first
      wrong banner byte index + value if it diverges.

  MUTANT_BOOT_COPY  (bootloader copies the wrong region)
    * boot_copybug.hex shifts the source by a word and pads the length -> the app
      image lands misaligned in PSRAM -> the core jumps into garbage / the banner
      is garbled. Caught: the banner diverges at the FIRST wrong byte (or no DONE).

  MUTANT_QSPI_TIMING  (controller drops flash dummy cycles)
    * The flash controller is compiled with the wrong dummy-cycle count, so the
      flash model never reaches its data phase and returns nothing -> the boot
      copy reads garbage / stalls -> caught as a bounded TIMEOUT (no banner, no
      DONE within the sim budget), never an infinite hang.

The active bootloader hex + mutant are selected by the Makefile (BOOT / MUTANT).
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

from qspi_models import QSPIPSRAMModel, QSPIFlashModel

MUTANT = os.environ.get("MUTANT", "")

BAUD_DIV = 16          # must match the Makefile UART_BAUD_DIV
UART_BIT = 5           # uio_out[5] = uart_tx
DONE_BIT = 0x80        # uo_out[7]

BANNER = b"TW-BOOT OK\n"

# The boot copy is slow serial QSPI (~tens of cycles per word, ~38 payload words),
# so the banner physically cannot appear before this many cycles. The clean oracle
# asserts the banner is not "too early" (a smoke test against a degenerate DUT that
# skips the copy). Measured clean first-byte ~ a few thousand cycles; keep a
# conservative floor well below that but above any trivial no-boot path.
MIN_BOOT_CYCLES = 800
SIM_BUDGET = 200_000   # bounded; a hung copy becomes a checked timeout


def _bit(v, b):
    try:
        return (int(v) >> b) & 1
    except ValueError:
        return 1       # X/Z on the idle-high TX line reads as idle


def _flash_image():
    """Load the committed QSPI flash boot image (header + app payload)."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "flash_img", "hello_flash.bin")
    with open(path, "rb") as f:
        return f.read()


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def uart_capture(dut, n_bytes, budget):
    """Decode 8N1 bytes off uio_out[UART_BIT]. Returns (bytes, first_byte_cycle).

    Samples each bit at its midpoint (BAUD_DIV cycles/bit). Stops after n_bytes or
    when `budget` cycles elapse (bounded — a no-banner DUT yields fewer bytes)."""
    out = bytearray()
    first_cycle = None
    cyc = 0

    async def tick():
        nonlocal cyc
        await RisingEdge(dut.clk)
        cyc += 1

    # wait for the line to be observed idle-high first, then hunt for start bits
    while cyc < budget and len(out) < n_bytes:
        # find a falling edge (start bit): line was high, now low
        prev = _bit(dut.uio_out.value, UART_BIT)
        await tick()
        cur = _bit(dut.uio_out.value, UART_BIT)
        if prev == 1 and cur == 0:
            if first_cycle is None:
                first_cycle = cyc
            # we are at the start bit edge; sample mid-start then each data bit
            for _ in range(BAUD_DIV // 2):
                await tick()
            # confirm still low (real start bit)
            if _bit(dut.uio_out.value, UART_BIT) != 0:
                continue
            byte = 0
            for i in range(8):
                for _ in range(BAUD_DIV):
                    await tick()
                byte |= _bit(dut.uio_out.value, UART_BIT) << i
            # stop bit
            for _ in range(BAUD_DIV):
                await tick()
            out.append(byte & 0xFF)
    return bytes(out), first_cycle


async def wait_done(dut, limit):
    for _ in range(limit):
        await RisingEdge(dut.clk)
        v = _bit_safe(dut.uo_out)
        if v & DONE_BIT:
            return v & 0x7F
    return None


def _bit_safe(handle):
    try:
        return int(handle.value)
    except ValueError:
        return 0


# ===========================================================================
@cocotb.test()
async def test_boot(dut):
    await reset(dut)

    flash = QSPIFlashModel(dut, image=_flash_image(), dummy=8)
    psram = QSPIPSRAMModel(dut)
    cocotb.start_soon(flash.run(max_clks=SIM_BUDGET))
    cocotb.start_soon(psram.run(max_clks=SIM_BUDGET))

    if MUTANT == "QSPI_TIMING":
        # flash drops its dummy cycles -> model returns nothing -> the copy stalls
        # / reads garbage. Either no banner+no DONE (bounded timeout) is the catch.
        banner, first_cycle = await uart_capture(dut, len(BANNER), SIM_BUDGET)
        done = await wait_done(dut, 2000)
        caught = (banner != BANNER) or (done is None)
        assert caught, \
            f"MUTANT_QSPI_TIMING not caught — booted cleanly (banner={banner!r}, done={done})"
        dut._log.info(
            f"MUTANT_QSPI_TIMING: flash returned nothing -> no clean boot "
            f"(banner={banner!r}, done={done}) — caught")
        return

    if MUTANT == "PINMUX":
        # S-5 Mutant B (QSPI pin-mux misroute): the top reads MISO off uio[1]
        # instead of uio[2], so the flash part's read data never reaches the
        # controller -> the boot copy can never fetch the image. The catch is the
        # same bounded "no clean boot" the QSPI_TIMING mutant uses (no banner / no
        # DONE within the budget), but the root cause is a physical pin-mux error
        # that must be caught in GL/RTL sim *before* the TT submission.
        banner, first_cycle = await uart_capture(dut, len(BANNER), SIM_BUDGET)
        done = await wait_done(dut, 2000)
        caught = (banner != BANNER) or (done is None)
        assert caught, \
            f"MUTANT_PINMUX not caught — booted cleanly despite the misroute " \
            f"(banner={banner!r}, done={done})"
        dut._log.info(
            f"MUTANT_PINMUX: MISO mis-routed (uio[1] not uio[2]) -> flash data "
            f"never reaches the controller (banner={banner!r}, done={done}) — caught")
        return

    if MUTANT == "BOOT_COPY":
        # wrong region copied -> garbled banner / no valid DONE. Catch at the first
        # wrong banner byte, or a missing DONE.
        banner, first_cycle = await uart_capture(dut, len(BANNER), SIM_BUDGET)
        done = await wait_done(dut, 2000)
        if banner == BANNER and done is not None:
            raise AssertionError(
                "MUTANT_BOOT_COPY not caught — banner + DONE both correct")
        # localize the first divergence for the report
        first_wrong = next(
            (i for i in range(min(len(banner), len(BANNER))) if banner[i] != BANNER[i]),
            len(banner))
        dut._log.info(
            f"MUTANT_BOOT_COPY: caught — banner diverges at byte {first_wrong} "
            f"(got {banner!r}, done={done})")
        return

    # ---- CLEAN ----
    banner, first_cycle = await uart_capture(dut, len(BANNER), SIM_BUDGET)
    assert first_cycle is not None, "no UART banner appeared (boot failed / hung)"
    # localize: first wrong byte
    assert len(banner) == len(BANNER), \
        f"banner length {len(banner)} != {len(BANNER)} (got {banner!r})"
    for i, (g, e) in enumerate(zip(banner, BANNER)):
        assert g == e, \
            f"banner byte {i}: got 0x{g:02X} ({chr(g) if 32<=g<127 else '?'}), " \
            f"expected 0x{e:02X} ({chr(e) if 32<=e<127 else '?'})"
    # the banner cannot appear before the slow QSPI boot copy completes
    assert first_cycle >= MIN_BOOT_CYCLES, \
        f"banner appeared at cycle {first_cycle} < {MIN_BOOT_CYCLES} " \
        f"(boot copy was skipped?)"

    done = await wait_done(dut, 5000)
    assert done is not None, "banner printed but GPIO DONE flag never raised"
    assert done == 1, f"DONE heartbeat {done}, expected 1"

    dut._log.info(
        f"CLEAN: booted from QSPI flash -> PSRAM, banner {banner!r} at cycle "
        f"{first_cycle}, DONE raised (heartbeat {done})")
