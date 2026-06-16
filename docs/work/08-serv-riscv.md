# SERV RV32I — scoped work order

**Status:** NOT STARTED · **Design dir:** designs/serv_riscv/ · **Depends on:** 02-spi (QSPI-style program memory, optional) · **Est. tiles:** 1×1 to 2×1 (measure) · **Loop:** ralph

## Goal

Vendor the **SERV** bit-serial RV32I core (Olof Kindgren, github.com/olofk/serv, ISC license)
and wrap it in `tt_um_serv` with a **minimal program/data memory**. For this first cut, use a
small **on-chip ROM** holding a tiny hand-written firmware — *not* an external loader — to avoid
any off-chip dependency. Expose one **observable output**: a GPIO register the firmware
increments/toggles, surfaced on `uo_out`. Run that firmware in **cocotb** for `K` cycles and
assert the output trace matches the firmware's expected behavior (a counting / blink pattern).
Then harden to clean signoff and **MEASURE the actual tile count** — this is likely the first
**multi-tile** TapeWright design.

SERV uses a **latch/flop-based register file**, so there is **NO SRAM macro** here — that is
the whole point of choosing SERV as the RISC-V on-ramp. This order is **integration of
silicon-proven RTL**, not CPU design. The SRAM-macro problem is deferred to order 09 (Ibex-class).

## Definition of Done

*Local DoD — a session can finish these without dedicated hardware (inherited from backbone):*
- [ ] `src/tt_um_serv.v` wrapper implements the spec; `verilator --lint-only -Wall` clean on the wrapper.
- [ ] `test/test_serv.py` covers the listed cases; all pass; `tapewright verify` → pass.
- [ ] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module `tt_um_serv`).
- [ ] `README.md` + `docs/info.md` written.
- [ ] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD — may defer to the self-hosted runner (inherited from backbone):*
- [ ] `tapewright harden` → clean signoff: DRC 0, LVS pass, antenna 0.
- [ ] tile-fit: `tapewright`'s `fits_tt_tile` true at the **declared** tile count.

*SERV-specific additions:*
- [ ] SERV RTL **vendored** under `designs/serv_riscv/src/serv/`, with `src/serv/PROVENANCE.md`
      recording: upstream repo, the **pinned commit SHA**, the ISC license, and which files were
      copied. Vendored by **copying `rtl/`**, NOT as a git submodule.
- [ ] A **tiny firmware** (hand-written / hand-encoded RV32I, or a few-instruction assembled blob)
      loaded into the on-chip ROM; the encoding method or toolchain is documented.
- [ ] cocotb runs the core for `K` cycles and **asserts the observable output** on `uo_out`
      matches the firmware's expected behavior (e.g. an incrementing / blink pattern).
- [ ] `verilator --lint-only` clean on the wrapper. SERV **upstream may need lint waivers**
      (e.g. width/unused warnings in the vendored sources) — document every waiver applied and why.
- [ ] harden reaches clean signoff.
- [ ] the **ACTUAL** die area + tile count is measured via `tapewright metrics --latest` and
      **recorded**: update `info.yaml` `tiles:` and the **Est. tiles** header line above to the
      measured value.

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

- [ ] **Scaffold** `designs/serv_riscv/` mirroring `designs/tt_um_tapewright_pwm/`:
      `config.yaml`, `info.yaml`, `src/`, `test/Makefile`, `test/test_serv.py`, `README.md`,
      `docs/info.md`.
- [ ] **VENDOR SERV:** clone `github.com/olofk/serv` at a **pinned commit**, copy the `rtl/`
      tree into `designs/serv_riscv/src/serv/`. Write `src/serv/PROVENANCE.md` recording the
      upstream URL, the **commit SHA**, the **ISC license** (copy the upstream LICENSE text), and
      the list of copied files. **Do NOT add a git submodule** — vendor the files directly so the
      design is self-contained and reproducible. (SERV needs only its `rtl/` Verilog; it has no
      hard external deps for a bare instantiation.)
- [ ] **Write `src/tt_um_serv.v`** (`default_nettype none`, standard TT ports) that:
      - instantiates the SERV top (`serv_top` / `serv_rf_top` — pick the variant that bundles the
        register file so no external regfile wiring is needed);
      - attaches a small **on-chip ROM** as instruction (and minimal data) memory, holding the
        firmware blob as a `localparam` / `case`-decoded array (no SRAM macro);
      - implements a tiny **GPIO MMIO**: a write to a fixed address latches a register onto
        `uo_out`; a read from a fixed address returns `ui_in`;
      - ties off unused inputs with `wire _unused = &{...};` and drives `uio_out`/`uio_oe` to 0.
- [ ] **Assemble/encode the firmware:** a minimal RV32I program that increments a register and
      writes it to the GPIO output address in a loop (a counter on `uo_out`), or a blink pattern.
      Document the toolchain (`riscv64-unknown-elf-gcc`/`objcopy` to a hex blob) **or** the
      hand-encoding of each instruction word. Keep it a handful of instructions so it fits the ROM.
- [ ] **`config.yaml`:** start with `FP_SIZING: absolute`, `DIE_AREA: [0, 0, 160, 100]`
      (1×1 tile), `PDK: sky130A`, `CLOCK_PORT: clk`. SERV is bit-serial (deep, narrow) — pick a
      conservative `CLOCK_PERIOD` and relax if timing is tight. **If 1×1 does not fit, grow to a
      2-tile floorplan** (e.g. `DIE_AREA: [0, 0, 320, 100]`) and **note it** — this is the first
      multi-tile floorplan. List all vendored `src/serv/*.v` plus `src/tt_um_serv.v` in
      `VERILOG_FILES`.
- [ ] **`info.yaml`:** `yaml_version: 6`, `top_module: tt_um_serv`, flat `ui[n]/uo[n]/uio[n]`
      pinout per the Interface table; set `tiles:` to a placeholder, then **correct it after
      measuring**.
- [ ] **cocotb firmware test** (`test/test_serv.py`): see Test plan.
- [ ] **Lint:** `verilator --lint-only -Wall` on the wrapper; apply and **document** any waivers
      needed for vendored SERV sources.
- [ ] **cocotb:** run the test under the nix-shell; `tapewright verify` → pass.
- [ ] **verify:** `.venv/bin/tapewright verify designs/serv_riscv/test/results.xml`.
- [ ] **harden:** `.venv/bin/tapewright harden designs/serv_riscv/config.yaml` to clean signoff.
- [ ] **measure tiles:** `.venv/bin/tapewright metrics designs/serv_riscv --latest`; read the die
      area, compute the tile count, and **record** it in `info.yaml` `tiles:` and the Est. header.
- [ ] **tile-fit** at the **measured** tile count (`fits_tt_tile` true); if it overflowed the
      starting die, re-harden at the grown multi-tile `DIE_AREA`.
- [ ] **`README.md` + `docs/info.md`:** what/how, the firmware behavior, the pinout, and the
      vendoring/provenance note.

## Test plan

cocotb (`SIM=verilator`), driving the standard TT ports:

- [ ] **Reset:** hold `rst_n` low for several cycles, release, advance one edge.
- [ ] **Run the core:** clock for `K` cycles — enough for the firmware to execute its loop
      several times (SERV is bit-serial, so each instruction is ~tens of cycles; size `K` generously).
- [ ] **Capture `uo_out` over time** and **assert the firmware's expected output sequence**
      (the incrementing counter / blink pattern). The check should be exact and tolerant of the
      bit-serial latency (sample after the program has had time to issue a write).
- [ ] **Optional:** drive `ui_in`, have the firmware read it back through GPIO MMIO, and check the
      echoed value on `uo_out` — proves the read path.
- [ ] **Liveness:** confirm the core actually **fetches/executes** — `uo_out` changes (or the GPIO
      register advances) and the core is **not stuck in reset** or wedged at PC 0.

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
