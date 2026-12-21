# tt_um_qspi_mem — external QSPI memory subsystem (SoC Arc S-1)

The first SoC capability arc (`docs/soc-roadmap.md` Arc S-1, work order
`docs/work/10-qspi-memory.md`): the **external-memory subsystem** the RISC-V core
(S-2) will fetch and run from. A Wishbone-classic fabric ties together two QSPI
controllers and two small on-chip memories behind a documented memory map. There
is **no on-chip SRAM macro** (D-014) — RAM and code live off-chip on QSPI parts;
the on-chip boot ROM and scratch register file are synthesized as logic.

## Blocks

- **`wb_fabric`** — single-master Wishbone B4 (classic) interconnect. Combinational
  address decode on `adr[25:24]` selects exactly one of four slaves; ACK/read-data
  muxed back to the master.
- **`qspi_psram_ctrl`** — Wishbone slave fronting an external QSPI PSRAM part.
  Single-lane (SPI-mode), MSB-first, mode-0. One Wishbone access = one 32-bit word:
  opcode `0x02` write / `0x03` read, 24-bit address, data.
- **`qspi_flash_ctrl`** — Wishbone slave fronting a SPI/QSPI NOR flash (read-only).
  FAST READ (`0x0B`): opcode, 24-bit address, **dummy cycles**, then 32 data bits —
  exercising the dummy-cycle path a plain `0x03` read does not.
- **`boot_rom`** — on-chip read-only boot ROM (logic, no SRAM macro). Holds a
  placeholder boot stub; the real flash→PSRAM copy loop arrives with Arc S-3.
- **`scratch_rf`** — on-chip read/write scratch register file (flop-based, byte
  enables from `wb_sel`).
- **`host_port`** — the **core-stub** Wishbone master. Stands in for the S-2 CPU:
  a byte-serial command port driven over the TT pins that issues single-word
  reads/writes and exposes the read result.

## Memory map

| Window | Base | Size | Slave | Access |
|---|---|---|---|---|
| Boot ROM | `0x0000_0000` | 16 MiB | `boot_rom` | read-only (on-chip) |
| Scratch RF | `0x0100_0000` | 16 MiB | `scratch_rf` | read/write (on-chip) |
| QSPI Flash | `0x0200_0000` | 16 MiB | `qspi_flash_ctrl` | read-only (external) |
| QSPI PSRAM | `0x0300_0000` | 16 MiB | `qspi_psram_ctrl` | read/write (external) |

Decode is on `adr[25:24]`; the low 24 address bits are the byte offset within a
window (matching the QSPI parts' 24-bit address).

## Host command protocol (core-stub)

The host builds a transaction by pushing 8 bytes via the `load` strobe (`uio[5]`):
bytes 0–3 = address (LSB first), bytes 4–7 = write data. `go` (`uio[6]`) launches
the cycle; `we` (`uio[7]`) selects write vs read. Completion is polled via the
**STATUS escape**: drive `ui_in[7:2]=111111` and read `uo_out[0]` = `busy`. After a
read, the 32-bit result is read back one byte at a time with `ui_in[1:0]` as the
byte index on `uo_out`. See `info.yaml` for the full pinout.

## QSPI pin sharing

Both controllers share `sclk`/`io0`/`io1`; each has its own chip-select
(`uio[3]`=flash, `uio[4]`=psram). Only the controller whose CS is asserted drives
the shared lines; `io0`'s output-enable drops during a read turnaround so the part
can drive `io1`.

## Testbench — the (clean, mutant) oracle

`test/test_qspi_mem.py` drives the host port and runs **behavioral part models**
(`test/qspi_models.py`) for the external PSRAM and flash. Run with Icarus (sandbox)
or Verilator (nix). The mutant is selected by `MUTANT={'',A,B}`, which both
compiles the matching `+define+` into the RTL **and** flips the test's expectations:

```bash
# CLEAN — round-trips pass
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus
# MUTANT A — PSRAM/flash windows alias -> caught at the first aliased address
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus MUTANT=A
# MUTANT B — wrong opcode / dropped dummy cycles -> garbage caught (mismatch/timeout)
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus MUTANT=B
mandalathread verify designs/qspi_mem/test/results.xml
```

- **Clean:** the PSRAM round-trip writes then reads back every word of a region;
  the flash read returns the expected image bytes; the on-chip ROM/scratch read back.
- **Mutant A** (`MUTANT_ADDR_DECODE`): the PSRAM window aliases onto the flash
  window — the round-trip fails at the **first** aliased address.
- **Mutant B** (`MUTANT_QSPI_TIMING`): the PSRAM read opcode is wrong and the flash
  drops its dummy cycles — the part models return garbage, **caught as a checked
  mismatch or a bounded timeout, never a hang.**

## Harden (signoff)

```bash
mandalathread harden  designs/qspi_mem/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/qspi_mem --latest
mandalathread classify designs/qspi_mem --latest
```

Target: clean signoff (DRC 0, LVS pass, antenna 0) fitting a TT multi-tile (see
`docs/work/10-qspi-memory.md` for the measured tile count).

## Provenance

All RTL in `src/` is **original to MandalaThread** (no vendored cores). The QSPI
command sets implemented are the public, vendor-neutral SPI-mode opcodes (`0x02`
write / `0x03` read for PSRAM; `0x0B` FAST READ for NOR flash). The behavioral
part models in `test/` are likewise original, written from the public command set
to stand in for an AP Memory APS6404L-class PSRAM and a Winbond W25Q-class NOR
flash; no vendor model or RTL is copied.

## Out of scope (TODO, later arcs)

- Quad-lane (`0xEB`) QSPI and an I-cache / line buffer over the slow QSPI path.
- Byte-enable granularity on the QSPI controllers (word transfers only for now).
- The real boot ROM flash→PSRAM copy loop and XIP (Arc S-3).
- The actual RISC-V master replacing the host-port core-stub (Arc S-2).
