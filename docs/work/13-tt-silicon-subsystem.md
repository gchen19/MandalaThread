# TT silicon: harden the CPU subsystem to a Tiny Tapeout multi-tile — scoped work order (SoC Arc S-5)

**Status:** SIGNOFF COMPLETE / GL-BOOT BLOCKED — the silicon-bound CPU subsystem
`tt_um_qspi_boot` **hardens clean to a TT multi-tile** (DRC 0 / LVS pass / antenna
0 / WNS 0 ns; **25 1×1 tiles = 5×5**, 51.98% util, 73 728 inst, 0 macros), the
**RTL boot oracle + both S-5 mutants are green**, **tile-fit is true at the
measured 25 tiles** and the **`tapewright tt-submit` bundle is produced**;
**OPEN BLOCKER:** the **GL-sim boot oracle does not yet emit the UART banner** (the
PicoRV32 subsystem traps immediately in gate-level sim — see *Blocker* below) ·
**Design dir:** designs/qspi_boot/ · **Depends on:** S-1 (`designs/qspi_mem`), S-2
(`designs/rv32_core`), S-3 (`designs/qspi_boot`, work order 12) · **Core:**
PicoRV32 RV32IM (ISC; D-015) · **Loop:** ralph

This is **SoC Arc S-5** (`docs/soc-roadmap.md`) — the real-silicon proof of the
cores' functional intent (D-012/D-014). The silicon-bound design is the S-3
bootable SoC top **`tt_um_qspi_boot`** *as it stands*: a PicoRV32 core + the two
S-1 QSPI flash/PSRAM controllers + on-chip boot ROM + UART-TX + GPIO, with code in
external QSPI flash and RAM in external QSPI PSRAM (D-014 — **no on-chip SRAM
macro**). Per D-016 the S-3 subsystem was built as a single self-contained assembly
target precisely so S-5 hardens it directly; the boot flow itself needs no
interrupts, so CLINT/PLIC are not in the silicon-bound top.

## Goal

Harden the **core + QSPI flash/PSRAM controllers + minimal peripherals** subsystem
to a **Tiny Tapeout multi-tile** clean signoff, route the QSPI flash/PSRAM signals
to the TT `uio` pins with a documented pin-mux, measure the tile count and declare
it, prove the QSPI-flash image boots in **gate-level sim**, and produce a
`tapewright tt-submit` bundle.

## Why

With RAM/flash off-chip on QSPI (D-014), the silicon-bound design is just a core +
two QSPI controllers + UART/GPIO — small enough for a **TT multi-tile**, no
full-chip harness, no on-chip SRAM macros. Caravel/full-chip is deferred (D-012
no-go); TT silicon only has to prove the *core* runs from external memory.

## The QSPI pin-mux (routed to TT `uio`)

`tt_um_qspi_boot` shares one single-lane QSPI bus between the two controllers,
muxed by chip-select, and routes it to the bidirectional `uio` pins:

| `uio` | signal | dir | note |
|---|---|---|---|
| `uio[0]` | `qspi_sclk` | out | QSPI clock, shared by both controllers |
| `uio[1]` | `qspi_io0`/mosi | out* | controller→part; `oe` drops during read turnaround |
| `uio[2]` | `qspi_io1`/miso | in | part→controller (the only `uio` input) |
| `uio[3]` | `cs_flash_n` | out | flash chip select, active low |
| `uio[4]` | `cs_psram_n` | out | psram chip select, active low |
| `uio[5]` | `uart_tx` | out | UART banner (idle high) |
| `uio[6]` | `trap` | out | core trapped (observability) |
| `uio[7]` | reserved | out | tied 0 |

`uio_oe = 11111001` (bits 7,6,5,4,3,0 driven; bit 2 input; bit 1 = `qspi_mosi_oe`).
`uo_out[7]` is the boot/run DONE flag, `uo_out[6:0]` the heartbeat.

## Signoff result (MEASURED — in-session harden, 2026-06-20)

Hardened via `config_signoff.yaml` (see D-017): tightened TT-grid floorplan +
bootloader baked into the boot ROM.

| Metric | Value |
|---|---|
| DIE_AREA | 800 × 500 µm = **400 000 µm²** |
| **Tiles (1×1 = 160×100 µm)** | **25 → `5x5`** |
| Utilization | **51.98 %** |
| Instances | 73 728 (0 hard macros — D-014) |
| Route DRC | **0** |
| Magic DRC / KLayout DRC | **0 / 0** |
| Antenna (nets / pins) | **0 / 0** |
| LVS | **pass** (0 errors / 0 device·net·pin diffs) |
| XOR difference | **0** |
| Setup WNS | **0.0 ns** (CLOCK_PERIOD 30 ns, ~33 MHz) |

Durable evidence committed under `tests/fixtures/signoff/qspi_boot/`
(`metrics.json` + `report_checks.rpt` excerpt + `congestion.rpt` + `drc.magic.rpt`)
— `runs/` is gitignored. The `tests/test_signoff_fixtures.py` oracle gates this run
as CLEAN and asserts `tiles_needed(400000) == 25`.

## Definition of Done

- [x] Assemble/confirm the subsystem on the `tt_um_*` interface; QSPI flash/PSRAM
      routed to `uio` with the documented pin-mux (above). *(The S-3 top is the
      assembly target, per D-016.)*
- [x] **Harden to a TT multi-tile clean signoff** (DRC 0 / LVS pass / antenna 0 /
      WNS 0). **Measured 25 tiles (5×5).**
- [x] **Tile-fit** check at the measured count — `fits_tt_tile(400000, 25) is True`;
      and the **tile-overflow Mutant A** fails loudly (`fits_tt_tile(400000, 1) is
      False`) — both deterministic, pure-Python in `tests/test_tiles.py`.
- [x] Set the declared tile size in the TT config — `info.yaml tiles: "5x5"`.
- [ ] **Gate-level cocotb boot** of the QSPI-flash image in GL sim. **OPEN BLOCKER**
      (see below) — the GL harness exists and runs, but the netlist traps immediately
      in GL sim instead of booting.
- [x] **`tapewright tt-submit`** the subsystem → a submission bundle (no warnings).
- [x] RTL boot oracle still green (clean + 3 mutants); `pytest -q` green
      (275 passed, 5 skipped).

## The (clean, mutant) oracle — acceptance

**RTL** (`make -C designs/qspi_boot/test SIM=icarus [MUTANT=…]`):

- [x] **Clean** — banner `TW-BOOT OK\n` on UART-TX at cycle 17420, GPIO DONE raised.
- [x] **Mutant A (tile overflow)** — deterministic, in `tests/test_tiles.py`:
      `fits_tt_tile(400000, 1)` and `fits_tt_tile(400000, 24)` are both **False**
      (an under-declared TT config is rejected *here*, not as a late placement
      abort); `tile_utilisation(400000, 1) > 1.0` quantifies the overflow.
- [x] **Mutant B (QSPI pin-mux misroute)** — `MUTANT=PINMUX`: the top reads MISO off
      `uio[1]` instead of `uio[2]`, so the flash part's data never reaches the
      controller → boot can't fetch the image → caught as a bounded no-boot
      (`MUTANT_PINMUX` in `src/tt_um_qspi_boot.v`, case in `test_qspi_boot.py`).
      Existing S-3 mutants (`BOOT_COPY`, `QSPI_TIMING`) stay green too.

**GL** (`designs/qspi_boot/test/Makefile.gl` for iverilog, `Makefile.gl.vlt` for
Verilator) — **the boot half is the open blocker** (below).

## How to reproduce the harden + GL sim

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh

# 1. Harden (config_signoff.yaml: tight 5x5 floorplan + bootloader baked into the
#    ROM). VERILOG_DEFINES is not dir::-expanded, so substitute the absolute hex
#    path before running (the committed config carries a REPLACE_WITH_ABS placeholder):
WT=$(pwd); HEX="$WT/designs/qspi_boot/test/fw_hex/boot.hex"
sed "s#REPLACE_WITH_ABS/designs/qspi_boot/test/fw_hex/boot.hex#$HEX#" \
    designs/qspi_boot/config_signoff.yaml > designs/qspi_boot/.config_signoff_run.yaml
.venv/bin/tapewright harden designs/qspi_boot/.config_signoff_run.yaml \
    --librelane-repo ~/librelane --pdk-root ~/.ciel
rm designs/qspi_boot/.config_signoff_run.yaml          # temp, do not commit

# 2. GL-sim boot oracle on the hardened netlist (Verilator zero-inits the unreset
#    PicoRV32 flops; needs nix's cocotb so glibc is consistent):
RUN=$(ls -td designs/qspi_boot/runs/RUN_* | head -1)
nix-shell -p verilator gcc python3 python3Packages.cocotb --run \
  "make -C designs/qspi_boot/test -f Makefile.gl.vlt SIM=verilator \
   NETLIST=$RUN/final/nl/tt_um_qspi_boot.nl.v"
```

## tt-submit bundle

```bash
.venv/bin/tapewright tt-submit designs/qspi_boot \
    --out build/tt-submit/qspi_boot --shuttle ttsky26c --pdk sky130A
```

Produces (into `build/`, gitignored — so the **command** is the durable artifact,
not the bundle): the 10 `src/*.v`, `info.yaml` (now `tiles: "5x5"`), `docs/info.md`,
a GL-capable `test/tb.v` + `test/Makefile` + `test/test.py`, the pinned
`.github/workflows/gds.yaml` (`tt-gds-action@ttsky26c`, `sky130A`), and a README —
**zero `validate_info` warnings**.

**Human follow-up (outward-facing).** Pushing the bundle to a repo made from
`TinyTapeout/ttsky-verilog-template` and running `gds`/`precheck`/`gl_test` on
**GitHub-hosted CI** is a deliberate human step (memory `autonomous-pr-merge-blocked`
+ the task's "do NOT push to an external TT repo / trigger external CI without
authorization"). This work order produces the bundle and the local signoff; the
**GitHub-hosted precheck-green is the human follow-up.**

## OPEN BLOCKER — GL-sim boot does not emit the banner (precise)

The hardened netlist **closes clean and is LVS-equivalent to the RTL**, and the
bootloader bake is confirmed in synth (yosys emits the `$meminit` for `u_rom.mem`),
but the GL boot oracle does **not** reproduce the RTL banner: the PicoRV32 subsystem
**traps immediately** in gate-level sim — the `trap` pin (`uio_out[6]`) asserts
within ~50 cycles and the flash chip-select never asserts (no boot copy starts),
under **both** iverilog and Verilator (`--x-initial 0`). Two standard GL fixes were
applied and verified along the way:

1. **Power pins.** This LibreLane netlist instantiates cells **without** `.VPWR`/
   `.VGND`, so defining `USE_POWER_PINS` floats every cell supply → all outputs X.
   Fix: compile with `-DFUNCTIONAL` only (cells use their internal `supply1/supply0`)
   — verified: outputs become valid (`uio_oe=11111001`, not X).
2. **Unreset flops.** PicoRV32's register file / parts of its datapath have no reset,
   so their flops power up to X. Fix: Verilator `--x-initial 0 --x-assign 0` (the
   standard way to functionally boot a no-full-reset core in GL) — verified
   deterministic, no X on the pins.

After both fixes the core **still traps immediately** from an all-zero start with the
bootloader baked in. Root cause is a remaining gate-level functional-model
interaction in the **first-instruction-fetch / synthesized-ROM-read path** that needs
waveform tracing of the flattened netlist (no hierarchy names survive, so this is
non-trivial). This is filed honestly rather than faked. The GL harness
(`Makefile.gl`, `Makefile.gl.vlt`) is committed so the next session resumes directly.

**Suggested next steps:** dump a GL VCD and trace the PC / `mem_addr` / `boot_rom`
read for the first ~30 cycles vs. the RTL; check whether the synthesized ROM read
(register `wb_dat_r <= mem[idx]`, now a constant-logic mux) returns the first word
`020002b7`; and consider an explicit reset of the few PicoRV32 control flops that
gate the first fetch.

## Implementation notes / provenance

- The silicon-bound RTL is `designs/qspi_boot/src/*.v` — unchanged from S-3 except a
  new compile-time `MUTANT_PINMUX` (Mutant B) and a `` `ifdef ROM_INIT_HEX `` bake
  branch in `boot_rom.v` (D-017). Provenance is recorded in `docs/work/12-qspi-boot.md`
  (PicoRV32 ISC, the S-1 controllers, the S-2 bridge/gpio — all same-repo copies).
- `config_signoff.yaml` is **new** (S-5): tight 5×5 floorplan + ROM-bake via
  `VERILOG_DEFINES` (D-017). The S-3 `config.yaml` is left intact.
- No `src/tapewright/` changes; no new Python deps. The `fits_tt_tile` mutant gate is
  pure Python in `tests/test_tiles.py`; the signoff oracle reuses
  `tests/test_signoff_fixtures.py`.

## Harden hygiene

Run ONCE to completion each time; **no detached/background harden left running** —
verified `pgrep -f "harden|openroad|librelane|yosys"` is empty at handoff. The
structural de-risk harden (S-3 `config.yaml`, 900×900) and the signoff harden
(`config_signoff.yaml`, 800×500 + ROM bake) were sequential single runs, never
concurrent (the host nix daemon is single-threaded for this work).

## References

- Roadmap: `docs/soc-roadmap.md` Arc S-5.
- Decisions: D-017 (this harden's two config choices + the GL blocker), D-016 (the
  boot subsystem), D-014/D-012 (off-chip QSPI / TT-silicon vehicle), D-015 (PicoRV32).
- Upstream: `docs/work/12-qspi-boot.md` (S-3), `docs/work/11-rv32-core.md` (S-2),
  `docs/work/10-qspi-memory.md` (S-1); `docs/arc1-first-silicon.md` + `src/tapewright/
  ttsubmit.py` (tt-submit), `src/tapewright/tiles.py` (`fits_tt_tile`).
