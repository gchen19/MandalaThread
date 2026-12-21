# Scoped work orders — peripherals, RISC-V, ADC

This directory holds **self-contained, executable work orders**, one per component from
[`../toy-problems.md`](../toy-problems.md). Each is written to be picked up by a **ralph
loop** (`/ralph-loop`) and driven to completion autonomously: every order has an ordered task
list and a machine-checkable **Definition of Done** so the loop knows when to stop.

## How a ralph loop consumes these

Point the loop at one order at a time, e.g.:

```
/ralph-loop  Execute docs/work/01-uart.md to its Definition of Done. After each step,
             update the Status line and check off completed DoD items in the file itself.
             Stop when every DoD box is checked.
```

The loop re-reads the order each iteration, sees the checked boxes (progress is persisted
**in the doc**), and continues from the first unchecked item. The **Local DoD** is what a
single session can finish without hardware; the **Signoff DoD** needs a LibreLane `harden` run,
which **now runs in-session** (host nix is a Determinate multi-user daemon as of 2026-06-17 —
see memory `tt-gate-local-runner`; ~3 min/run) or on the self-hosted runner. The nine existing
orders' Signoff DoD was deferred under the *old* sandbox-only nix and is picked up by Arc O-0 in
[`../observability-roadmap.md`](../observability-roadmap.md).

## Build order / dependency graph

```
01-uart ─┐
02-spi ──┤ (independent peripherals — any order)
03-i2c ──┤   03-i2c unlocks tristate/bidir, the biggest untested I/O path
04-i2s ──┤
05-tdm ──┘
06-pdm-cic ─────► 07-delta-sigma-adc   (ADC reuses the CIC decimator)
04-i2s ─────────► (audio path pairs with PDM/ADC)
02-spi ─► 08-serv-riscv  (QSPI-style program memory; SERV is the flagship)
                08-serv-riscv ─► 09-sram-macro  (only when committing to Ibex-class cores)
```

| Order | Component | Tiles | Depends on | New harness capability |
|---|---|---|---|---|
| [01](01-uart.md) | UART (TX+RX) | 1×1 | — | full loop on a real protocol |
| [02](02-spi.md) | SPI (master+slave) | 1×1 | — | CPOL/CPHA, slave input-clock domain |
| [03](03-i2c.md) | I²C (master+slave) | 1×1 | — | **tristate/open-drain on `uio` pins** |
| [04](04-i2s.md) | I²S (TX/RX) | 1×1 | — | **multi-clock** (BCLK/LRCLK) |
| [05](05-tdm.md) | TDM (n-slot) | 1×1 | 04 | parameterized frame-sync; `--sweep` |
| [06](06-pdm-cic.md) | PDM mic + CIC decimator | 1×1 | — | decimation filter |
| [07](07-delta-sigma-adc.md) | Δ-Σ ADC (external RC) | 1×1 | 06 | mixed-signal-adjacent, still pure digital |
| [08](08-serv-riscv.md) | SERV RV32I | 1–2 | 02 | **multi-tile**, real firmware in sim |
| [09](09-sram-macro.md) | SRAM macro integration | n | 08 | **macro placement + PDN** (capability arc) |

## Shared conventions (all orders inherit these)

**Design layout** — mirror `designs/tt_um_tapewright_pwm/` exactly:

```
designs/<slug>/
  config.yaml            # LibreLane config (DESIGN_NAME, VERILOG_FILES, CLOCK_*, DIE_AREA/FP_*, PDK)
  info.yaml              # TT metadata, yaml_version 6, flat ui[n]/uo[n]/uio[n] pinout
  src/<top>.v            # `default_nettype none; module tt_um_<slug> (...standard TT ports...)
  test/Makefile          # cocotb classic flow, SIM=verilator (copy PWM's, swap names)
  test/test_<slug>.py    # cocotb suite -> results.xml (JUnit)
  README.md              # one-paragraph what/how
  docs/info.md           # TT-style how-it-works / how-to-test
```

**Top-module interface** — every peripheral uses the fixed Tiny Tapeout port list:

```verilog
module tt_um_<slug> (
    input  wire [7:0] ui_in, output wire [7:0] uo_out,
    input  wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe,
    input  wire ena, input wire clk, input wire rst_n);
```

Tie off unused inputs with a `wire _unused = &{...}` line. Drive `uio_oe` per-bit: `1` =
this `uio` pin is an output, `0` = input. **Open-drain / bidirectional protocols (I²C, SPI
slave, QSPI) drive `uio_oe` dynamically** — that is the capability being exercised.

**Commands the loop runs** (from repo root; LibreLane steps need a nix shell — see NEXT.md):

```bash
# lint (fast, local, no nix):
nix-shell ~/librelane -p verilator --run 'verilator --lint-only -Wall designs/<slug>/src/<top>.v'
# cocotb (local, needs nix's verilator+cocotb):
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/<slug>/test SIM=verilator'
.venv/bin/mandalathread verify designs/<slug>/test/results.xml          # JUnit -> typed pass/fail
# harden + introspect (the slow ~3 min signoff step; runner-friendly):
.venv/bin/mandalathread harden  designs/<slug>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
.venv/bin/mandalathread metrics  designs/<slug> --latest
.venv/bin/mandalathread classify designs/<slug> --latest
# harness regression (always must stay green):
.venv/bin/pytest -q
```

**Universal Definition of Done** (each order restates these, plus component specifics):

*Local DoD — a session can finish these without dedicated hardware:*
- [ ] `src/<top>.v` implements the spec; `verilator --lint-only -Wall` clean.
- [ ] `test/test_<slug>.py` covers the listed cases; all pass; `mandalathread verify` → pass.
- [ ] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [ ] `README.md` + `docs/info.md` written.
- [ ] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD — may defer to the self-hosted runner:*
- [ ] `mandalathread harden` → clean signoff: DRC 0, LVS pass, antenna 0.
- [ ] tile-fit: `mandalathread`'s `fits_tt_tile` true at the declared tile count.

*Multi-clock / async-reset DoD — additional, for any design with a second clock
domain or an open-drain/async-reset path (`i2c`, `i2s`, `tdm`; observability arc O-6):*
- [ ] `mandalathread cdc --netlist <captured.json>` is **silent** (zero findings) — every
      clock-domain crossing goes through a 2-FF synchronizer and every state register
      has a reset path. The check is structural over a captured yosys netlist (the
      generic-FF `write_json`), so it runs on CI where yosys is not on PATH; regenerate
      the netlist in-session via `mandalathread.cdc.netlist_from_verilog` when yosys is
      available. Any `CdcFinding` is a silent metastability / reset-init bug — fix the
      RTL (add the synchronizer / the reset branch), don't suppress the finding.

*DSP DoD — additional, for numeric designs (filters, ADC/DAC, CIC/FIR/decimators;
observability Arc O-3):* a coarse pass/fail cocotb test can't tell a 1-LSB
rounding bug from a broken filter, so DSP designs add a **golden-model
co-simulation** gate on top of the cocotb suite:
- [ ] `designs/<slug>/model.py` — a numpy reference that is **bit-exact** to the
  RTL (model the two's-complement accumulator wrap, not a float approximation);
  reuse the shared cores in [`designs/_common/`](../../designs/_common) (e.g.
  `cic_decimate`) where one exists.
- [ ] Capture the RTL output stream **offline** with iverilog and commit it under
  `tests/fixtures/cosim/` (see `tests/fixtures/cosim/capture/`). **CI runs no
  simulator at pytest time** — the gate diffs the numpy model against the
  committed stream, it does *not* shell out to iverilog/cocotb.
- [ ] A `tests/test_*` (clean, mutant) **oracle**: the clean twin matches the
  model with **no** divergence; one single-fault mutant per numeric failure class
  (wrong decimation factor, 1-LSB rounding, missing saturation) is caught **and
  localized** to its first-divergence sample + error magnitude via
  `mandalathread.verify.diff_streams` → typed `CosimResult`. Localization (the exact
  sample) is part of the gate — "it diverged" is too weak.

`pdm_cic` and `ds_adc` are the reference implementations of this pattern
(`tests/test_cosim.py`).

**Non-negotiables for every order:** permissive licenses only (note provenance for any
vendored RTL); no changes to `src/mandalathread/` unless the order explicitly calls for harness
work; keep `tt_um_*` naming and `yaml_version: 6`; convert any relative dates to absolute.
