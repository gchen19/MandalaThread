# QSPI external memory subsystem — scoped work order (SoC Arc S-1)

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; DIE 340×340 = **8 1×1 tiles** → declared **3×3** TT multi-tile, 22617 inst, 40.6% util) · Local DoD: iverilog lint clean; cocotb clean + both mutants pass (SIM=icarus); `mandalathread verify` + `pytest -q` green · **Design dir:** designs/qspi_mem/ · **Depends on:** none (first SoC arc) · **Tiles:** 8 (MEASURED) / 3×3 declared · **Loop:** ralph

This is the first **SoC capability arc** (`docs/soc-roadmap.md` Arc S-1). It builds
the external-memory subsystem the RISC-V core (S-2) will fetch and run from, under
decision **D-014** (external QSPI, **no on-chip SRAM macro**).

## Goal

A memory-mapped external-memory subsystem on a Tiny Tapeout multi-tile:

- a **QSPI PSRAM controller** (external RAM) and a **QSPI flash controller**
  (external code), single-lane to start (quad deferred), each mapped into a clean
  memory map;
- a small on-chip **boot ROM** and a **scratch register file** — synthesized as
  logic, **no SRAM macro** (D-014);
- a minimal **Wishbone (classic) fabric** wiring them together with a documented
  memory map;
- **behavioral cocotb models** for the external QSPI PSRAM and SPI/QSPI NOR flash
  parts, so the controllers are validated against a part end-to-end.

A **core-stub host port** stands in for the S-2 CPU (a byte-serial command master
over the TT pins) so the subsystem round-trips real Wishbone traffic today.

## Why

With RAM/flash off-chip on QSPI (D-014) the die shrinks to TT-tapeable — the
direct enabler of the Caravel no-go (D-012). The core can't fetch or run until
there is a controller + bus to external memory, so this is the first dependency.

## Definition of Done

*Local DoD (no hardware needed):*
- [x] `src/*.v` implement the spec; lint clean (`iverilog -Wall -g2012`; `verilator --lint-only` DEFERRED: runner).
- [x] `test/test_qspi_mem.py` covers the listed cases; **clean + both mutants pass** (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression — 256 passed, 5 skipped).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/qspi_mem/`
- [x] tile-fit: `fits_tt_tile` true at **8 1×1 tiles** (DIE 340×340 = 115600 µm²; declared **3×3** = 9-tile container, ~80% budget; 22617 inst, 40.6% util).

## Scope checklist (per docs/soc-roadmap.md Arc S-1)

- [x] **QSPI PSRAM controller** (`src/qspi_psram_ctrl.v`) — single-lane, opcode
      `0x02` write / `0x03` read, 24-bit addr, 32-bit word. Mapped at `0x0300_0000`.
- [x] **QSPI flash controller** (`src/qspi_flash_ctrl.v`) — read-only, `0x0B` FAST
      READ with dummy cycles. Mapped at `0x0200_0000`.
- [x] **Behavioral cocotb models** (`test/qspi_models.py`) — `QSPIPSRAMModel`
      (sparse word store, write/read) and `QSPIFlashModel` (byte image, FAST READ +
      dummy), both with a bounded edge budget so a hung bus becomes a checked
      timeout, not an infinite wait.
- [x] **Boot ROM + scratch RF** (`src/boot_rom.v`, `src/scratch_rf.v`) — on-chip,
      logic/flop-based, **no SRAM macro**. Boot ROM at `0x0000_0000` (read-only,
      placeholder boot stub); scratch at `0x0100_0000` (read/write, byte enables).
- [x] **Wishbone fabric** (`src/wb_fabric.v`) + documented memory map (below).
- [ ] *(deferred)* I-cache / line buffer over the slow QSPI path. **TODO — later
      arc; not trivial, intentionally skipped (the roadmap marks it optional).**
- [ ] *(deferred)* Quad-lane (`0xEB`) QSPI; byte-enable granularity on the QSPI
      controllers (word transfers only for now). **TODO.**

## Memory map

| Window | Base | Size | Slave | Access |
|---|---|---|---|---|
| Boot ROM | `0x0000_0000` | 16 MiB | `boot_rom` | read-only (on-chip) |
| Scratch RF | `0x0100_0000` | 16 MiB | `scratch_rf` | read/write (on-chip) |
| QSPI Flash | `0x0200_0000` | 16 MiB | `qspi_flash_ctrl` | read-only (external) |
| QSPI PSRAM | `0x0300_0000` | 16 MiB | `qspi_psram_ctrl` | read/write (external) |

Decode is combinational on `adr[25:24]`; the low 24 bits are the byte offset
within a window (matching the QSPI parts' 24-bit address space).

## Interface (TT pinout)

The host port is the core-stub Wishbone master. It builds a transaction from 8
`load`-strobed bytes (addr LSB-first, then wdata), launches on `go` with `we`, and
exposes the read result byte-by-byte. See `info.yaml`/`docs/info.md` for the full
table. QSPI lives on `uio[0..4]` (sclk, io0, io1, cs_flash_n, cs_psram_n); host
control on `uio[5..7]` (load, go, we).

## The (clean, mutant) oracle — acceptance

Run with `MUTANT={'',A,B}`; the Makefile both compiles the matching `+define+`
into the RTL and exports `MUTANT` so the testbench flips its expectations. Each
mutant gets its own `SIM_BUILD` dir so switching MUTANT never reuses a stale
compiled binary (the `+define+` alone does not invalidate cocotb's build cache).

```bash
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus            # CLEAN
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus MUTANT=A   # alias
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus MUTANT=B   # timing
```

- [x] **Clean:** `test_psram_roundtrip` writes then reads back **every word** of an
      8-word PSRAM region → all match; `test_flash_read` reads 4 image words → match;
      `test_onchip_rom_and_scratch` reads the boot-ROM signature and round-trips the
      scratch RF. (3/3 pass.)
- [x] **Mutant A** (`MUTANT_ADDR_DECODE`): PSRAM/flash windows alias (`adr[25:24]`
      decode collapses PSRAM onto FLASH). The round-trip **fails at the first
      aliased address** — the test catches `0x00000000 != 0xA5A50000` at
      `0x0300_0000`. (3/3 pass — the failure is the expected, caught result.)
- [x] **Mutant B** (`MUTANT_QSPI_TIMING`): the PSRAM read opcode is wrong (`0xBB`)
      and the flash drops its dummy cycles. The PSRAM read returns `0x00000000`
      (caught) and the flash returns `0x00CAFEBA` instead of `0xCAFEBABE` — exactly
      the 8-bit shift a dropped 8-cycle dummy produces (caught). The models' bounded
      edge budget guarantees a **checked timeout, never a hang**. (3/3 pass.)

## Implementation tasks

- [x] Scaffold `designs/qspi_mem/` (src/, test/, config.yaml, info.yaml, README,
      docs/info.md), mirroring the design conventions in `docs/work/README.md`.
- [x] `wb_fabric.v` — 1-master/4-slave Wishbone-classic decode + ack/data mux;
      `MUTANT_ADDR_DECODE` collapses the PSRAM select onto FLASH.
- [x] `qspi_psram_ctrl.v` — single-lane mode-0 command FSM (cmd/addr/[dummy]/data),
      sclk = 2 clk cycles/bit, MOSI presented while sclk low, MISO sampled on the
      falling edge; `MUTANT_QSPI_TIMING` emits the wrong read opcode.
- [x] `qspi_flash_ctrl.v` — read-only FAST READ with dummy cycles;
      `MUTANT_QSPI_TIMING` drops the dummy cycles.
- [x] `boot_rom.v`, `scratch_rf.v` — on-chip logic memories (no SRAM macro).
- [x] `host_port.v` — core-stub Wishbone master driven from the TT pins.
- [x] `tt_um_qspi_mem.v` — wire it all together; share the QSPI bus by chip-select.
- [x] `test/qspi_models.py` + `test/test_qspi_mem.py` + `test/Makefile` (MUTANT flow).
- [x] Lint (`iverilog -Wall -g2012`) clean; cocotb clean+A+B pass; `mandalathread verify` pass.
- [x] `mandalathread harden` → clean signoff; tile-fit. — _see Harden section_

## Harden (signoff)

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
mandalathread harden  designs/qspi_mem/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/qspi_mem --latest
mandalathread classify designs/qspi_mem --latest
```

<!-- HARDEN_RESULTS -->
**Result (O-0, 2026-06-20, in-session host nix daemon, LibreLane 3.0.4, sky130A):**
clean signoff — **DRC 0, LVS pass, antenna 0, WNS 0 ns** (setup violations 0).
DIE 340×340 µm (115600 µm²), **22617 instances, 40.6% utilization**, wirelength
166048 µm (global), max-layer congestion 32.6% (no overflow), power ~3.24 mW.

Tile-fit: 115600 µm² ÷ 16000 µm² (a 160×100 1×1 tile) = **8 tiles**; declared as a
standard **3×3** (9-tile) TT multi-tile (~80% of the 9-tile budget). `fits_tt_tile`
true at 8 (and at 9). First harden attempt at DIE 225×225 / 50% density overflowed
placement (`DPL-0036`); 340×340 / 45% density closes clean.

Durable evidence (runs/ is gitignored): `tests/fixtures/signoff/qspi_mem/` holds
`metrics.json`, `congestion.rpt`, and `report_checks.rpt` from this run.

## Out of scope (TODO — later arcs)

- The real boot ROM **flash→PSRAM copy loop** and XIP (Arc S-3).
- The actual **RISC-V master** replacing the host-port core-stub (Arc S-2).
- **Quad-lane** QSPI, an **I-cache / line buffer**, byte-enable QSPI transfers.

## References

- Roadmap: `docs/soc-roadmap.md` Arc S-1 (Goal/Why/Scope/Acceptance/Gate fixtures).
- Conventions / shared DoD: `docs/work/README.md`; house style: `docs/work/02-spi.md`.
- Provenance: all RTL and part models are **original to MandalaThread** (no vendored
  cores). The QSPI command sets are the public vendor-neutral SPI-mode opcodes
  (`0x02`/`0x03` PSRAM, `0x0B` FAST READ flash); the behavioral part models stand
  in for an AP Memory APS6404L-class PSRAM and a Winbond W25Q-class NOR flash,
  written from the public command set — no vendor model or RTL is copied.
