# Boot from QSPI (flash → PSRAM, on-chip boot ROM) — scoped work order (SoC Arc S-3)

**Status:** LOCAL DOD COMPLETE (iverilog lint clean; cocotb clean + both mutants pass via SIM=icarus; `mandalathread verify` + `pytest -q` green — 268 passed, 5 skipped) · Signoff: **DEFERRED — optional for S-3** (acceptance is sim; the TT-silicon harden is S-5) · **Design dir:** designs/qspi_boot/ · **Depends on:** S-1 (designs/qspi_mem QSPI flash + PSRAM controllers + part models) and S-2 (designs/rv32_core PicoRV32 + bridge) · **Core:** PicoRV32 RV32IM (vendored, ISC; ADR D-015) · **Boot:** copy-boot via on-chip bootloader ROM (ADR D-016) · **Loop:** ralph

This is **SoC Arc S-3** (`docs/soc-roadmap.md`) — the QSPI boot path. It
**assembles** the S-1 QSPI flash + PSRAM controllers (work order 10) and an
S-2-class PicoRV32 core (work order 11) behind a new on-chip **boot ROM** that
copies the application from external QSPI flash into external QSPI PSRAM and jumps
to it. This is the silicon-path boot flow under **D-014** (code in external QSPI
flash, RAM in external QSPI PSRAM, no on-chip SRAM macro).

## Goal

Boot the SoC from **external QSPI flash into external QSPI PSRAM**:

- an on-chip **boot ROM** holding a first-stage bootloader at the reset vector;
- the bootloader **reads the flash image header**, verifies it, **copies the
  payload** from the QSPI flash window into the QSPI PSRAM window via the S-1
  controllers, then **jumps** to the application entry in PSRAM;
- the booted application **prints a UART banner** (the clean oracle) and raises a
  GPIO DONE flag;
- a **linker script + image-builder** so a firmware `.bin` lands in the flash
  model; the resulting `$readmemh`/image fixtures are **committed** so the cocotb
  gate runs without the toolchain.

## Why

There is **no on-chip flash or SRAM on the silicon path** (D-014) — code lives in
external QSPI flash, RAM in external QSPI PSRAM. Without a boot ROM + the S-1
controllers the chip has nothing to run after reset. Copy-flash-to-PSRAM is the
simplest correct first step; XIP is a later optimization (deferred).

## Integration choice (ADR D-016)

A **new `designs/qspi_boot/` subsystem**, not an extension of `rv32_core`. S-2
boots from a flop RAM preloaded by `$readmemh` (a sim/signoff convenience, not the
silicon path); S-3 is a structurally different top (boot ROM + two QSPI
controllers + UART-TX, no flop firmware RAM). A new subsystem keeps S-2's clean
signoff intact and gives S-5 a single self-contained assembly target. The boot is
a **software copy** (a RISC-V bootloader in ROM) over a hardware FSM: auditable
(~25 instructions), reuses the memory-mapped controllers verbatim, and needs no
writable on-chip RAM (pure-register assembly, no stack). See D-016 for the full
rationale and the flash-image word-endianness convention.

## Toolchain

A RISC-V bare-metal toolchain is available in-session via nix
(`riscv32-none-elf-gcc` 15.2.0 from `pkgsCross.riscv32-embedded`). The bootloader
and the application are built **from source** (`boot/`, `fw/`), and the resulting
boot-ROM `$readmemh` hex + the QSPI flash boot image `.bin` are **committed**
(`test/fw_hex/`, `test/flash_img/`) so the cocotb gate runs **without** the
toolchain in CI. No fake tests.

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
    --run 'make -C designs/qspi_boot/boot all'
```

## Definition of Done

*Local DoD (no hardware needed):*
- [x] `src/*.v` implement the spec; lint clean (`iverilog -Wall -g2012`; the only
      note is the benign per-module time-unit notice the other designs also emit).
- [x] `test/test_qspi_boot.py` covers the listed cases; **clean + both mutants
      pass** (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (268 passed, 5 skipped — no harness regression).

*Signoff DoD (OPTIONAL for S-3 — acceptance is sim; harden is Arc S-5):*
- [ ] `mandalathread harden` → clean signoff (DRC 0 / LVS pass / antenna 0 / WNS).
      **Deferred to S-5** per the roadmap (S-3's bar is "boots in sim"). A
      `config.yaml` is provided (DIE 900×900, ~33 MHz) so S-5 can pick it up.
- [ ] tile-fit at the declared tile count. **Deferred to S-5.**

## Scope checklist (per docs/soc-roadmap.md Arc S-3)

- [x] **Boot ROM**: reset vector → read flash header → copy `.text`/`.data` from
      QSPI flash to QSPI PSRAM via the S-1 controllers → jump (`src/boot_rom.v` +
      the bootloader `boot/boot.S`).
- [x] A **linker script + image-builder** so a firmware `.bin` lands in the flash
      model (`fw/app.ld`, `boot/bin2img.py`); the boot-ROM hex + flash image are
      committed under `test/`.
- [x] Integrate the core + both QSPI controllers + boot ROM into one bootable SoC
      top (`src/qspi_boot_soc.v`, `src/tt_um_qspi_boot.v`).
- [ ] *(Deferred)* **XIP** + a tiny I-cache over the slow QSPI flash. **TODO —
      copy-boot proven first, per the roadmap.**

## Memory map

| Window | Base | Slave | Access |
|---|---|---|---|
| Boot ROM | `0x0000_0000` | `boot_rom` | read-only (on-chip bootloader; reset vector) |
| QSPI Flash | `0x0200_0000` | `qspi_flash_ctrl` | read-only (external; app image) |
| QSPI PSRAM | `0x0300_0000` | `qspi_psram_ctrl` | read/write (external; app runs here) |
| GPIO | `0x1000_0000` | `gpio` | read/write (DONE flag / heartbeat) |
| UART-TX | `0x1002_0000` | `uart_tx` | read/write (banner transmit) |

Reset vector `0x0000_0000` (boot ROM); application entry `0x0300_0000` (PSRAM).
The flash/PSRAM/ROM windows reuse the S-1 `adr[25:24]` decode precedent; GPIO/UART
live in the `0x1000_0000` MMIO block like the S-2 fabric. CLINT/PLIC/timer are
carried by the S-2 core and reassembled at S-5 (the boot flow itself needs no
interrupts).

### Flash boot-image format (built by `boot/bin2img.py`)

| Offset | Field | Value |
|---|---|---|
| `0x00` | MAGIC | `0x54574231` (`"TWB1"`) |
| `0x04` | ENTRY | PSRAM entry address (`0x0300_0000`) |
| `0x08` | LOAD | PSRAM load address (`0x0300_0000`) |
| `0x0C` | LENGTH | payload byte count |
| `0x10..` | payload | the application image |

## The (clean, mutant) oracle — acceptance

Run with `MUTANT={'',BOOT_COPY,QSPI_TIMING}`; each gets its own `SIM_BUILD`.

```bash
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus                # CLEAN
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus MUTANT=BOOT_COPY
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus MUTANT=QSPI_TIMING
```

- [x] **Clean:** the "hello" image in the flash model boots → the bootloader
      copies it to PSRAM, jumps, and the banner `TW-BOOT OK\n` appears on the
      UART-TX line. The test asserts every banner byte matches **and** the first
      byte arrives at/after the expected boot cycle (~**cycle 17420**, well after
      the slow QSPI copy — a banner "too early" means the copy was skipped). The
      GPIO DONE flag is raised. Localization: the assertion reports the first wrong
      banner byte index + value on divergence.
- [x] **Mutant A — copy length/offset bug** (`MUTANT=BOOT_COPY`,
      `boot_copybug.hex`): the bootloader shifts the source by a word and pads the
      length → the app lands misaligned in PSRAM → the banner is garbled. **Caught
      at the first wrong byte** (observed: banner diverges at byte 0, `b'OOT OK\n'`).
- [x] **Mutant B — QSPI read mismatch** (`MUTANT=QSPI_TIMING`): the flash
      controller drops its dummy cycles → the flash model never reaches its data
      phase and returns nothing → the boot copy stalls/reads garbage. **Caught as a
      bounded TIMEOUT** (no banner, no DONE within the 200k-cycle sim budget), never
      an infinite hang.

## Implementation tasks

- [x] Scaffold `designs/qspi_boot/` (src/, boot/, fw/, test/, config.yaml,
      info.yaml, README, docs/info.md), mirroring `docs/work/README.md`.
- [x] `boot_rom.v` (read-only logic ROM, `$readmemh` bootloader, no SRAM macro);
      `uart_tx.v` (8N1 banner transmitter); `qspi_boot_bus.v` (decode + map);
      `qspi_boot_soc.v` + `tt_um_qspi_boot.v` (integration, shared QSPI bus muxed
      by chip-select).
- [x] `boot/boot.S` (first-stage bootloader: header read + magic check + copy loop
      + jump; `MUTANT_BOOT_COPY` variant) + `boot/boot.ld`; `fw/hello.c` +
      `fw/app_start.S` + `fw/app.ld` (the banner app, linked to run from PSRAM).
- [x] `boot/bin2img.py` (app `.bin` → QSPI flash boot image), `boot/bin2hex.py`
      (bootloader `.bin` → boot-ROM `$readmemh`); build via nix riscv toolchain →
      commit `test/fw_hex/{boot,boot_copybug}.hex` + `test/flash_img/hello_flash.bin`.
- [x] `test/test_qspi_boot.py` + `test/qspi_models.py` (reused from S-1, made
      X-tolerant) + `test/Makefile` (MUTANT flow).
- [x] iverilog lint clean; cocotb clean + 2 mutants pass; `mandalathread verify` pass.
- [ ] `mandalathread harden` → clean signoff. **Deferred to S-5** (S-3 acceptance is sim).

## Provenance (vendored / copied RTL)

All RTL is original to MandalaThread or copied **within this same repo** (no external
vendoring beyond what S-1/S-2 already noted):

- `picorv32.v` — copied from `designs/rv32_core/src/picorv32/picorv32.v` (PicoRV32,
  YosysHQ, **ISC**, pinned commit per ADR D-015; unmodified).
- `pico_wb_bridge.v`, `gpio.v` — copied from `designs/rv32_core/src/` (original to
  MandalaThread, S-2).
- `qspi_flash_ctrl.v`, `qspi_psram_ctrl.v` — copied from `designs/qspi_mem/src/`
  (original to MandalaThread, S-1; carry the `MUTANT_QSPI_TIMING` define used by S-3's
  Mutant B).
- `test/qspi_models.py` — copied from `designs/qspi_mem/test/` (the QSPI flash +
  PSRAM behavioral part models), with one local hardening: `_bit()` is X/Z-tolerant
  so a transient on the half-driven shared bus doesn't crash the model (a stuck
  mutant still surfaces as the bounded timeout, not a hang).
- `boot_rom.v`, `uart_tx.v`, `qspi_boot_bus.v`, `qspi_boot_soc.v`,
  `tt_um_qspi_boot.v`, `boot/boot.S`, `boot/bin2img.py`, `fw/*` — **new**, original
  to MandalaThread.

## Out of scope (TODO — later arcs)

- **XIP + a tiny I-cache** over the slow QSPI flash — deferred (this arc).
- Re-adding **CLINT / PLIC / timer / WFI** into the boot subsystem and the
  full-system **GL-sim boot** — Arc S-5 (TT silicon assembly).
- **Spike instruction-lockstep co-sim** + a full **RTOS port** booting via this
  flow — Arc S-4.
- `mandalathread harden` clean signoff + tile-fit for `qspi_boot` — Arc S-5 (a
  `config.yaml` is provided so S-5 can pick it up directly).

## References

- Roadmap: `docs/soc-roadmap.md` Arc S-3 (Goal/Why/Scope/Acceptance/Gate fixtures).
- Decisions: `docs/decisions.md` D-016 (boot architecture), D-014/D-012 (memory/
  vehicle scope), D-015 (the PicoRV32 core).
- Conventions / shared DoD: `docs/work/README.md`; upstream arcs:
  `docs/work/10-qspi-memory.md` (S-1), `docs/work/11-rv32-core.md` (S-2).
- Provenance: `designs/rv32_core/src/picorv32/PROVENANCE.md` (PicoRV32, ISC).
