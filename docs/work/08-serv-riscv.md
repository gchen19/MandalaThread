# SERV RV32I — scoped work order

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; **~11 1×1 tiles** (DIE 410×410), 29253 inst, 55.7% util — far over the 1×1–2×1 estimate, see below) · **Design dir:** designs/serv_riscv/ · **Depends on:** 02-spi (QSPI-style program memory, optional) · **Tiles:** ~11 (MEASURED) · **Loop:** ralph

## Goal

Vendor the **SERV** bit-serial RV32I core (Olof Kindgren, github.com/olofk/serv, ISC license)
and wrap it in `tt_um_serv` with a **minimal program/data memory**. For this first cut, use a
small **on-chip ROM** holding a tiny hand-written firmware — *not* an external loader — to avoid
any off-chip dependency. Expose one **observable output**: a GPIO register the firmware
increments/toggles, surfaced on `uo_out`. Run that firmware in **cocotb** for `K` cycles and
assert the output trace matches the firmware's expected behavior (a counting / blink pattern).
Then harden to clean signoff and **MEASURE the actual tile count** — this is likely the first
**multi-tile** MandalaThread design.

SERV uses a **latch/flop-based register file**, so there is **NO SRAM macro** here — that is
the whole point of choosing SERV as the RISC-V on-ramp. This order is **integration of
silicon-proven RTL**, not CPU design. The SRAM-macro problem is deferred to order 09 (Ibex-class).

## Definition of Done

*Local DoD — a session can finish these without dedicated hardware (inherited from backbone):*
- [x] `src/tt_um_serv.v` wrapper implements the spec; lint clean (`iverilog -Wall -g2012` on wrapper + vendored tree; `verilator --lint-only` DEFERRED: runner — see waiver note).
- [x] `test/test_serv.py` covers the listed cases; all 2 pass (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module `tt_um_serv`).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/serv_riscv/`
- [x] tile-fit: `fits_tt_tile` true at the **measured** tile count (**~11** 1×1 tiles; die 168100 µm²). **Does NOT fit 1×1 or 2×1.**

> **O-0 measured tile count (2026-06-20).** A 1×1 tile overflows hard — global placement
> aborts at **617% utilization** (`[GPL-0301]`). SERV's flop-based register file
> (`serv_rf_ram`) + the on-chip ROM make the core far larger than the 1×1–2×1 estimate. Grown
> to **`DIE_AREA: [0,0,410,410]`** (~10.5 1×1 tiles, rounds to **11**); closes clean at 55.7%
> util, 29253 instances. This is the honest answer to "1×1 vs 2×1": **neither — ~11 tiles.**

*SERV-specific additions:*
- [x] SERV RTL **vendored** under `src/serv/` with `src/serv/PROVENANCE.md` (upstream repo, pinned
      commit `4dd429ab4b73a622995ba44373d680ca327f03f9`, ISC license text, copied files). Copied
      `rtl/` verbatim, NOT a submodule.
- [x] A **tiny firmware** (hand-encoded RV32I counter loop) in the on-chip ROM; each instruction
      word computed + documented in `tt_um_serv.v` (no riscv toolchain in sandbox).
- [x] cocotb runs the core ~12k cycles and **asserts `uo_out`** counts `0,1,2,3,4,5,…` (the
      firmware's incrementing pattern) + reset liveness. — `test_counter_firmware`/`test_not_stuck_in_reset`
- [x] `iverilog --Wall` clean on the wrapper + vendored sources. `verilator --lint-only` DEFERRED:
      runner — SERV upstream may need width/unused waivers there; **waive, do not edit** the
      vendored sources (documented in README). `tt_um_serv.v` itself needs no waivers.
- [x] harden reaches clean signoff (O-0, 2026-06-20).
- [x] the **ACTUAL** die area + tile count measured via `mandalathread metrics --latest`: die 168100 µm²
      = ~11 1×1 tiles (DIE 410×410). Recorded in the header above + config.yaml comment.

## Interface (TT pinout)

Standard Tiny Tapeout port list. The ROM-based first cut leaves `uio` reserved for a future
QSPI program loader (input / unused for now).

| Bus | Bit(s) | Dir | Function |
|---|---|---|---|
| clk | — | in | system clock (standard TT pin) |
| rst_n | — | in | active-low reset (standard TT pin) |
| ena | — | in | design-selected (standard TT pin, unused) |
| ui_in | [7:0] | in | firmware-readable GPIO input byte (memory-mapped, read by the program) |
| uo_out | [7:0] | out | firmware-visible GPIO **output byte** (the observable: counting / blink) |
| uio_in | [7:0] | in | **reserved** for future QSPI program loader — unused (ROM cut) |
| uio_out | [7:0] | out | driven 0 (ROM cut; QSPI loader would drive these later) |
| uio_oe | [7:0] | out | driven 0 = all `uio` inputs (ROM cut; QSPI loader would drive dynamically) |

## Implementation tasks

- [x] **Scaffold** `designs/serv_riscv/` mirroring the PWM template.
- [x] **VENDOR SERV:** cloned `github.com/olofk/serv` at pinned commit
      `4dd429ab4b73a622995ba44373d680ca327f03f9`, copied `rtl/` verbatim into `src/serv/`.
      `src/serv/PROVENANCE.md` records the URL, SHA, ISC license text, and copied files. No submodule.
- [x] **`src/tt_um_serv.v`** (`default_nettype none`, standard TT ports): instantiates
      `serv_rf_top` (bundles the latch/flop regfile — no external regfile); on-chip ROM as
      instruction memory (firmware as an `initial` array, no SRAM macro); GPIO MMIO (store to
      `0x8000_0000` → `uo_out`, load from `+4` → `ui_in`); `_unused` tie-off; `uio_out`/`uio_oe`=0.
- [x] **Firmware:** hand-encoded RV32I counter loop (`lui`/`addi`/`sw`/`addi`/`jal`), each word
      computed and documented in the ROM (no toolchain needed).
- [x] **`config.yaml`:** `FP_SIZING: absolute`, `DIE_AREA: [0,0,160,100]` (1×1 start), `sky130A`,
      `CLOCK_PERIOD: 25` (conservative for bit-serial). All vendored `src/serv/*.v` + wrapper listed.
- [x] **`info.yaml`:** `yaml_version: 6`, `top_module: tt_um_serv`, flat pinout; `tiles:` placeholder
      1×1 (to be corrected after measuring on the runner).
- [x] **cocotb firmware test** (`test/test_serv.py`).
- [x] **Lint:** `iverilog -Wall -g2012` clean on wrapper + vendored tree; `verilator --lint-only`
      DEFERRED: runner (waive vendored-SERV warnings, don't edit — documented in README).
- [x] **cocotb:** 2/2 PASS (SIM=icarus); `mandalathread verify` → pass.
- [x] **verify:** `.venv/bin/mandalathread verify designs/serv_riscv/test/results.xml` → pass.
- [x] **harden:** `mandalathread harden designs/serv_riscv/config.yaml` → clean signoff (O-0, 2026-06-20).
- [x] **measure tiles:** `mandalathread metrics --latest` → die 168100 µm² ≈ 11 1×1 tiles; recorded in header + config.
- [x] **tile-fit** at the measured tile count; re-hardened at `DIE_AREA [0,0,410,410]` after the 1×1 overflow (617%).
- [x] **`README.md` + `docs/info.md`:** what/how, firmware behavior, pinout, vendoring/provenance.

## Test plan

cocotb (`SIM=verilator`), driving the standard TT ports:

- [x] **Reset:** hold `rst_n` low ~12 cycles, release, advance. — both tests
- [x] **Run the core:** clock ~12k cycles (bit-serial; generous). — `test_counter_firmware`
- [x] **Capture `uo_out` over time** and **assert the incrementing sequence** `0,1,2,3,4,5,…`
      (observed `[0,1,2,3,4,5,6,7,8,9,10,11]`), tolerant of bit-serial latency. — `test_counter_firmware`
- [~] **Optional:** GPIO read-back of `ui_in` — the load path exists in the wrapper (load from
      `GPIO_BASE+4`); the counter firmware does not exercise it (left as the documented optional).
- [x] **Liveness:** `uo_out` advances (core fetches/executes); stays 0 while held in reset and
      moves only after release — not wedged at PC 0. — `test_not_stuck_in_reset`

## Out of scope (future)

- **RV32IM** — hardware multiply/divide (SERV's `MDU` extension). Future.
- **Compressed (C) extension.** Future.
- **Interrupts / CSRs** beyond the minimal set SERV needs to run a bare loop. Future.
- **External program loading over QSPI** — streaming firmware in over a serial/quad interface.
  Future follow-up that **pairs with order 02-spi**; this order deliberately uses an on-chip ROM
  instead.
- **Caches.** Future.
- **Any SRAM macro.** This order **deliberately AVOIDS the SRAM-macro problem** (SERV's
  latch/flop regfile + on-chip ROM need no macro). **Order 09 (SRAM macro / Ibex-class) takes it on.**

## References

- Pattern / layout to mirror: `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src,
  test, docs/info.md).
- SERV upstream: `github.com/olofk/serv` — bit-serial RV32I, **ISC license** (pin a commit;
  vendor `rtl/`, no submodule).
- RISC-V tiers (SERV = the "Easy"/flagship tier, latch-based regfile, no SRAM): `docs/toy-problems.md`.
- Multi-tile `DIE_AREA` note: grow `DIE_AREA` to a 2-tile size (e.g. `320x100`) if 1×1 overflows;
  record the **measured** tile count.
- Runbook + shared Definition of Done / commands: `docs/work/README.md`.
