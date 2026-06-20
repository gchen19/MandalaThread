## How it works

`tt_um_qspi_boot` is a PicoRV32 RV32IM SoC that boots from external QSPI memory
(SoC Arc S-3). At reset the core fetches a **first-stage bootloader** from the
on-chip **boot ROM** at `0x0000_0000`. The bootloader:

1. reads the application image **header** from the **QSPI flash** window
   (`0x0200_0000`) — magic / entry / load-address / length;
2. verifies the magic word (`"TWB1"`);
3. copies `length` bytes of payload from flash into the **QSPI PSRAM** window
   (`0x0300_0000`), one 32-bit word per loop iteration, through the single-lane
   QSPI controllers;
4. jumps to the application entry point in PSRAM.

The application runs from PSRAM, prints a UART banner (`TW-BOOT OK\n`) on the
UART-TX line, and raises a GPIO DONE flag. No on-chip SRAM macro is used (D-014):
the application's code and RAM live in external QSPI; the boot ROM is a small
synthesized logic array.

### Memory map

| Window | Base | Slave | Access |
|---|---|---|---|
| Boot ROM | `0x0000_0000` | `boot_rom` | read-only (on-chip bootloader; reset vector) |
| QSPI Flash | `0x0200_0000` | `qspi_flash_ctrl` | read-only (external; app image) |
| QSPI PSRAM | `0x0300_0000` | `qspi_psram_ctrl` | read/write (external; app runs here) |
| GPIO | `0x1000_0000` | `gpio` | read/write (DONE flag / heartbeat) |
| UART-TX | `0x1002_0000` | `uart_tx` | read/write (banner transmit) |

### Flash boot-image format

The QSPI flash holds a 16-byte header followed by the application payload (built
by `boot/bin2img.py`):

| Offset | Field | Value |
|---|---|---|
| `0x00` | MAGIC | `0x54574231` (`"TWB1"`) |
| `0x04` | ENTRY | PSRAM entry address (`0x0300_0000`) |
| `0x08` | LOAD | PSRAM load address (`0x0300_0000`) |
| `0x0C` | LENGTH | payload byte count |
| `0x10..` | payload | the application image |

## How to test

Run the cocotb suite (`test/test_qspi_boot.py`) with the QSPI flash + PSRAM
behavioral part models (`test/qspi_models.py`). The clean test asserts the banner
bytes appear on the UART-TX line at/after the expected boot cycle and the DONE
flag is raised. Two single-fault mutants are caught and localized: a bootloader
copy bug (`MUTANT=BOOT_COPY`, banner diverges at the first wrong byte) and a QSPI
read-timing bug (`MUTANT=QSPI_TIMING`, flash returns nothing → bounded timeout,
no hang).

## External hardware

A QSPI NOR flash (e.g. Winbond W25Q-class) on `uio[0..4]` holding the boot image,
and a QSPI PSRAM (e.g. AP Memory APS6404L-class) sharing the same bus by chip
select. A UART receiver on `uio[5]` to observe the banner.
