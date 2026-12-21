# tt_um_serv — SERV bit-serial RV32I core (work order 08)

Vendors the **SERV** bit-serial RV32I core (Olof Kindgren,
[github.com/olofk/serv](https://github.com/olofk/serv), **ISC license**) and
wraps it for a Tiny Tapeout tile with a small on-chip ROM and a GPIO. This is
**integration of silicon-proven RTL**, not CPU design — MandalaThread's RISC-V
on-ramp.

## What it does

- `tt_um_serv` instantiates **`serv_rf_top`** (the SERV variant that bundles its
  **latch/flop register file** — so there is **NO SRAM macro**; that is deferred
  to order 09).
- SERV has separate instruction and data buses (Harvard split):
  - **Instruction bus → on-chip ROM** holding a tiny hand-encoded RV32I firmware
    (`RESET_PC = 0`). No external loader.
  - **Data bus → GPIO MMIO**: a store to `GPIO_BASE` (`0x8000_0000`) latches the
    low byte onto `uo_out`; a load from `GPIO_BASE+4` returns `ui_in`.
- Both buses use SERV's single-cycle-delayed ack convention (`ack <= cyc & ~ack`),
  matching upstream `servant_ram`.

### Firmware (hand-encoded — no RISC-V toolchain needed)

```asm
    lui  x1, 0x80000     ; x1 = 0x80000000 (GPIO base)
    addi x2, x0, 0       ; counter = 0
L:  sw   x2, 0(x1)       ; *GPIO = counter   -> uo_out = counter[7:0]
    addi x2, x2, 1       ; counter++
    jal  x0, L           ; loop forever
```

Each instruction word is computed and documented in `src/tt_um_serv.v`'s ROM
(`lui`→`0x800000B7`, `addi`→`0x00000113`, `sw`→`0x0020A023`, `addi`→`0x00110113`,
`jal`→`0xFF9FF06F`). `uo_out` therefore counts `0,1,2,3,…` (wrapping at 256).

## Vendoring / provenance

The SERV `rtl/` tree is copied verbatim into `src/serv/` (pinned commit
`4dd429ab4b73a622995ba44373d680ca327f03f9`, **not** a git submodule). Full
provenance and the ISC license text are in `src/serv/PROVENANCE.md`. The sources
are unmodified.

## Testbench

`test/test_serv.py` is a cocotb suite (run in a verilator+cocotb env):

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/serv_riscv/test SIM=verilator'
mandalathread verify designs/serv_riscv/test/results.xml
```

Cases: **counter firmware** (reset, run the core ~12k cycles, assert `uo_out`
steps `0,1,2,3,4,5,…` — proving fetch/execute end-to-end through the vendored
core) and **reset liveness** (output stays 0 while held in reset, advances after
release — not wedged at PC 0).

## Lint waivers

`iverilog -Wall -g2012` is clean on the wrapper and the vendored tree. The
`verilator --lint-only -Wall` pass (deferred to the runner) may surface
width/unused **warnings inside the vendored SERV sources** — these are upstream
style and should be **waived**, not edited (the sources are vendored verbatim).
No waivers are needed for `tt_um_serv.v` itself.

## Harden + tile measurement

```bash
mandalathread harden  designs/serv_riscv/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/serv_riscv --latest      # read die area -> tile count
```

SERV is the likely **first multi-tile** MandalaThread design. The config starts at a
1×1 die (`160×100`); the **actual** tile count is measured on the runner and
recorded back into `info.yaml` `tiles:` and the order header. If 1×1 overflows,
re-harden at a 2-tile `DIE_AREA` (e.g. `320×100`).

## Out of scope

RV32IM (MDU), the C extension, interrupts/CSRs beyond SERV's bare-loop minimum,
external QSPI program loading (a future follow-up that pairs with order 02-spi —
`uio` is reserved for it), caches, and **any SRAM macro** (deliberately avoided —
order 09 takes that on).
