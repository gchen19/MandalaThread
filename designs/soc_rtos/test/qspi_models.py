"""Behavioral cocotb models for the external QSPI parts (SoC Arc S-1).

Single-lane (SPI-mode), MSB-first, mode-0 parts driven by the controllers in
designs/qspi_mem/src/. Each model is a coroutine that watches the shared QSPI
bus (sclk / io0 / chip-select) sampled in the DUT clk domain and:

  * samples io0 (MOSI) on the SCLK RISING edge   (command + address + wdata),
  * drives io1 (MISO) so it is valid before the SCLK FALLING edge (read data),

matching the controllers, which present MOSI while SCLK is low and sample MISO
on the falling edge.

Both models guard against a hung bus with a bounded edge budget: if the expected
number of SCLK edges never arrives (e.g. a mutant controller stalls), the model
returns having serviced nothing, so the testbench's own timeout turns a hang into
a checked failure rather than an infinite wait.

These are *behavioral part models*, not RTL — they stand in for a real QSPI PSRAM
(e.g. AP Memory APS6404L-class) and a SPI/QSPI NOR flash (e.g. Winbond W25Q-class).
No vendor RTL is used; the protocol is implemented from the public command set.
"""

from cocotb.triggers import RisingEdge

# uio bit positions (must match tt_um_qspi_mem.v)
SCLK, IO0, IO1, CS_FLASH, CS_PSRAM = 0, 1, 2, 3, 4

# Opcodes the models recognize.
PSRAM_READ, PSRAM_WRITE = 0x03, 0x02
FLASH_FAST_READ = 0x0B


def _bit(v, b):
    # X/Z-tolerant single-bit extract: a non-0/1 bit reads as 0 (a controller
    # output should never be X during a real transaction; treating a stray X as 0
    # keeps the model from crashing on a half-driven bus and lets the testbench's
    # bounded budget catch a genuinely stuck mutant as a timeout, not a hang).
    try:
        return (int(v) >> b) & 1
    except ValueError:
        s = str(v)                      # MSB-first string, e.g. "0z1x0"
        bit = s[len(s) - 1 - b] if b < len(s) else "0"
        return 1 if bit == "1" else 0


class QSPIPSRAMModel:
    """Single-lane QSPI PSRAM behavioral model with a sparse word store.

    Implements opcode 0x02 (write) and 0x03 (read), 24-bit address, 32-bit data.
    Storage is a dict keyed by 24-bit byte address (word granular). Unknown
    opcodes / mistimed accesses leave MISO at 0 so the controller reads garbage.
    """

    def __init__(self, dut, cs_bit=CS_PSRAM):
        self.dut = dut
        self.cs_bit = cs_bit
        self.mem = {}
        self.io1 = 0          # value the model drives onto io1 (DUT uio_in[IO1])
        self.last_op = None

    def _drive_io1(self, level):
        self.io1 = level & 1
        v = int(self.dut.uio_in.value)
        v = (v & ~(1 << IO1)) | (self.io1 << IO1)
        self.dut.uio_in.value = v

    async def run(self, max_clks=20000):
        """Service QSPI transactions until max_clks DUT cycles elapse."""
        dut = self.dut
        prev_sclk = 0
        prev_cs = 1
        elapsed = 0
        while elapsed < max_clks:
            await RisingEdge(dut.clk)
            elapsed += 1
            uo = dut.uio_out.value
            oe = dut.uio_oe.value
            cs = _bit(uo, self.cs_bit) if _bit(oe, self.cs_bit) else 1
            sclk = _bit(uo, SCLK)

            if prev_cs == 1 and cs == 0:
                # CS just asserted: start a fresh frame
                self._frame_reset()
            if cs == 0:
                rising = sclk and not prev_sclk
                falling = (not sclk) and prev_sclk
                if rising:
                    self._on_rising(uo)
                if falling:
                    self._on_falling()
            elif prev_cs == 0 and cs == 1:
                self._drive_io1(0)

            prev_sclk = sclk
            prev_cs = cs

    # ---- frame state machine ----
    def _frame_reset(self):
        self.phase = "cmd"
        self.bits = 0
        self.cmd = 0
        self.addr = 0
        self.wdata = 0
        self.rword = 0
        self.is_read = False

    def _on_rising(self, uo):
        """Sample io0 (MOSI) on the rising edge for cmd/addr/wdata."""
        mosi = _bit(uo, IO0)
        if self.phase == "cmd":
            self.cmd = ((self.cmd << 1) | mosi) & 0xFF
            self.bits += 1
            if self.bits == 8:
                self.bits = 0
                self.is_read = (self.cmd == PSRAM_READ)
                self.last_op = self.cmd
                self.phase = "addr"
        elif self.phase == "addr":
            self.addr = ((self.addr << 1) | mosi) & 0xFFFFFF
            self.bits += 1
            if self.bits == 24:
                self.bits = 0
                if self.is_read:
                    self.rword = self.mem.get(self.addr & ~3, 0)
                    self.phase = "rdata"
                elif self.cmd == PSRAM_WRITE:
                    self.phase = "wdata"
                else:
                    self.phase = "ignore"   # unknown opcode -> drive nothing
        elif self.phase == "wdata":
            self.wdata = ((self.wdata << 1) | mosi) & 0xFFFFFFFF
            self.bits += 1
            if self.bits == 32:
                self.bits = 0
                self.mem[self.addr & ~3] = self.wdata
                self.phase = "done"

    def _on_falling(self):
        """Present the next read bit before the controller samples (falling)."""
        if self.phase == "rdata":
            # MSB-first: bit index = bits, present bit (31-bits)
            outbit = (self.rword >> (31 - self.bits)) & 1
            self._drive_io1(outbit)
            self.bits += 1
            if self.bits == 32:
                self.phase = "done"
        else:
            self._drive_io1(0)


class QSPIFlashModel:
    """Single-lane SPI/QSPI NOR flash behavioral model (read-only).

    Implements opcode 0x0B (FAST READ): 24-bit address, `dummy` dummy SCLK
    cycles, then 32 data bits. Backed by a byte image; reads assemble a 32-bit
    big-endian word from image[addr..addr+3].
    """

    def __init__(self, dut, image=b"", dummy=8, cs_bit=CS_FLASH):
        self.dut = dut
        self.image = bytearray(image)
        self.dummy = dummy
        self.cs_bit = cs_bit
        self.io1 = 0
        self.last_op = None

    def _drive_io1(self, level):
        self.io1 = level & 1
        v = int(self.dut.uio_in.value)
        v = (v & ~(1 << IO1)) | (self.io1 << IO1)
        self.dut.uio_in.value = v

    def _word_at(self, addr):
        w = 0
        for i in range(4):
            b = self.image[addr + i] if (addr + i) < len(self.image) else 0
            w = (w << 8) | b
        return w & 0xFFFFFFFF

    async def run(self, max_clks=20000):
        dut = self.dut
        prev_sclk = 0
        prev_cs = 1
        elapsed = 0
        while elapsed < max_clks:
            await RisingEdge(dut.clk)
            elapsed += 1
            uo = dut.uio_out.value
            oe = dut.uio_oe.value
            cs = _bit(uo, self.cs_bit) if _bit(oe, self.cs_bit) else 1
            sclk = _bit(uo, SCLK)

            if prev_cs == 1 and cs == 0:
                self._frame_reset()
            if cs == 0:
                rising = sclk and not prev_sclk
                falling = (not sclk) and prev_sclk
                if rising:
                    self._on_rising(uo)
                if falling:
                    self._on_falling()
            elif prev_cs == 0 and cs == 1:
                self._drive_io1(0)

            prev_sclk = sclk
            prev_cs = cs

    def _frame_reset(self):
        self.phase = "cmd"
        self.bits = 0
        self.cmd = 0
        self.addr = 0
        self.rword = 0
        self.dcount = 0

    def _on_rising(self, uo):
        mosi = _bit(uo, IO0)
        if self.phase == "cmd":
            self.cmd = ((self.cmd << 1) | mosi) & 0xFF
            self.bits += 1
            if self.bits == 8:
                self.bits = 0
                self.last_op = self.cmd
                if self.cmd == FLASH_FAST_READ:
                    self.phase = "addr"
                else:
                    self.phase = "ignore"   # wrong opcode -> garbage
        elif self.phase == "addr":
            self.addr = ((self.addr << 1) | mosi) & 0xFFFFFF
            self.bits += 1
            if self.bits == 24:
                self.bits = 0
                self.rword = self._word_at(self.addr & ~3)
                self.phase = "dummy" if self.dummy > 0 else "rdata"
        elif self.phase == "dummy":
            # dummy cycles counted on rising edges
            self.dcount += 1
            if self.dcount >= self.dummy:
                self.phase = "rdata"

    def _on_falling(self):
        if self.phase == "rdata":
            outbit = (self.rword >> (31 - self.bits)) & 1
            self._drive_io1(outbit)
            self.bits += 1
            if self.bits == 32:
                self.phase = "done"
        else:
            self._drive_io1(0)
