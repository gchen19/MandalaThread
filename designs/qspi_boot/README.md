# qspi_boot — Boot from QSPI (SoC Arc S-3)

A PicoRV32 RV32IM SoC that **boots from external QSPI flash into external QSPI
PSRAM** via an on-chip **boot ROM**, then runs the booted application (which
prints a UART banner). This is the silicon-path boot flow under decision **D-014**
(code in external QSPI flash, RAM in external QSPI PSRAM, no on-chip SRAM macro).

**What:** at reset the core fetches a first-stage **bootloader** from the on-chip
boot ROM (`0x0000_0000`). The bootloader reads the application image header from
the **QSPI flash model** (`0x0200_0000`), copies the payload into the **QSPI PSRAM
model** (`0x0300_0000`) word-by-word through the S-1 controllers, then jumps to the
entry in PSRAM. The application prints `TW-BOOT OK\n` over UART-TX and raises a
GPIO DONE flag.

**How it integrates:** this is a *new* `designs/` subsystem that **assembles** the
S-1 QSPI flash + PSRAM controllers (`designs/qspi_mem`) and an S-2-class PicoRV32
core (`designs/rv32_core`) behind a new boot ROM + UART-TX. The shared RTL is
copied in (`picorv32.v`, `pico_wb_bridge.v`, the QSPI controllers, `gpio.v`) with
provenance noted in the work order; the boot ROM, UART-TX, bus fabric, SoC top,
the bootloader (`boot/boot.S`) and the application (`fw/hello.c`) are new.

**Run (sim, no nix needed):**

```bash
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus               # clean boot
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus MUTANT=BOOT_COPY
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus MUTANT=QSPI_TIMING
```

**Rebuild the boot artifacts** (only when the bootloader/app sources change; needs
the riscv32 toolchain — the resulting hex/bin are committed):

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
    --run 'make -C designs/qspi_boot/boot all'
```

See `docs/work/12-qspi-boot.md` for the full work order, memory map, and the
(clean, mutant) oracle.
