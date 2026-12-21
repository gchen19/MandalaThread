# PDM mic + CIC decimator — scoped work order

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; 1×1 tile, 2241 inst, 52.6% util — after a `cic_decimator.v` synth-check fix, see below) · **Design dir:** designs/pdm_cic/ · **Depends on:** none · **Tiles:** 1×1 (measured) · **Loop:** ralph

## Goal

A **PDM (pulse-density-modulation) microphone front-end** on the standard Tiny Tapeout tile
interface. The block generates the **PDM clock**, samples the incoming **1-bit PDM data**
stream on the right edge, and runs it through a **CIC (cascaded integrator–comb) decimation
filter** to produce a multi-bit **PCM** sample. The filter is parameterized by **decimation
ratio R**, **stages N**, and **differential delay M**.

The CIC is the reusable artifact: it is written as a **clean, standalone `cic_decimator`
submodule** (its own file, documented ports, no PDM-specific assumptions) so that **order 07
(Δ-Σ ADC)** can instantiate the *exact same block* on the output of its modulator. Treat
`cic_decimator.v` as a deliverable in its own right — the PDM wrapper (`tt_um_pdm_cic.v`) is
just the first consumer.

Verified by cocotb (a constant-density DC stream and a low-frequency tone modeled as PDM
density), and hardened to a clean LibreLane signoff on a single 1×1 tile.

## Definition of Done

*Local DoD — a session can finish these without dedicated hardware:*
- [x] `src/tt_um_pdm_cic.v` (+ `src/cic_decimator.v`) implements the spec; lint clean (`iverilog -Wall -g2012`; `verilator --lint-only` DEFERRED: runner).
- [x] `test/test_pdm_cic.py` covers the listed cases; all 5 pass (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/pdm_cic/`
- [x] tile-fit: `fits_tt_tile` true at **1×1** (die 16000 µm² = 1 tile; 2241 inst, 52.6% util).

> **O-0 synth-check fix (2026-06-20).** First harden aborted at yosys `YosysSynthChecks`
> (`synthesis__check_error__count = 2`, "Drivers conflicting with a constant driver"). Root
> cause in the shared `src/cic_decimator.v`: the comb cascade ran a `for` loop over an
> `integer` index inside `always @(*)`, which yosys infers as a 32-bit register with
> constant high bits. Refactored that cascade to a `genvar generate` of continuous assigns
> (behaviourally identical — cocotb 5/5 still pass) and sized the decimation counter to
> `$clog2(R)` bits. Now `0 problems`. The same file is reused by `ds_adc` (order 07).

*Component-specific:*
- [x] **PDM clock generated** by counter division of `clk` (output waveform + 1-cycle
      `pdm_sample_en` enable — no second clock tree; sampled on the `pdm_clk` rising edge).
- [x] CIC has **N integrator stages at the high (PDM) rate** then **N comb stages at the
      decimated rate**, each comb with **differential delay M**.
- [x] A **decimation strobe** (1-in-R enable) gates the comb section, one PCM sample per R inputs.
- [x] Internal width = **`IN_W + ceil(N·log2(R·M))`** (= `ACC_W` localparam, =11; Hogenauer
      derivation commented) so integrators **cannot overflow** — verified by `test_no_overflow`.
- [x] A **constant PDM stream** decimates to the **expected DC code** after settling
      (all-ones→1024, 1/2→512, 1/4→256, 0→0). — `test_dc_*`
- [x] `cic_decimator` is a **standalone module** with documented ports (params `N`,`R`,`M`,`IN_W`;
      `in_valid`/`in_data`, `sample_out`/`sample_out_valid`) **instantiated by** `tt_um_pdm_cic` —
      reusable verbatim by order 07.

## Interface (TT pinout)

The block drives `PDM_CLK` out and reads `PDM_DATA` in. `R`, `N`, `M` are `localparam`s
(recommended defaults **R = 32, N = 2 or 3, M = 1**). The decimated PCM sample is wider than
8 bits (with the defaults the output is ~`N·log2(R·M) + 1` bits), so it is read back over
`uo_out` in **two bytes**, selected by a `ui_in` byte-select bit: low byte when the select is
0, high byte (zero-padded above the true MSB) when 1.

| Pin | Dir | Name | Meaning |
|---|---|---|---|
| ui_in[0] | in | `byte_sel` | 0 = present low 8 bits of last sample on `uo_out`; 1 = present high bits |
| ui_in[7:1] | in | `_unused` | tie off (`wire _unused = &{...}`) |
| uio_in[0] | in | `pdm_data` | 1-bit PDM data stream from the mic (sampled on the spec'd `pdm_clk` edge) |
| uio_in[7:1] | in | `_unused` | tie off |
| uio_out[0] | out | `pdm_clk` | generated PDM clock (output waveform, divided from `clk`) |
| uio_out[7:1] | out | (driven 0) | unused outputs |
| uo_out[7:0] | out | `pcm_byte[7:0]` | low or high byte of the most-recent decimated PCM sample, per `byte_sel` |

Drive `uio_oe` per-bit: `uio[0]` is an input (`pdm_data`) → `uio_oe[0] = 0`; `pdm_clk` is on
`uio[0]`? No — keep them distinct: place **`pdm_clk` on `uio_out[0]`** as an *output* and
**`pdm_data` on a separate input pin**. Concretely: `pdm_data` on `uio_in[1]`
(`uio_oe[1] = 0`), `pdm_clk` on `uio_out[0]` (`uio_oe[0] = 1`); all other `uio` are unused
outputs driven 0 (`uio_oe = 8'b1111_1101`, adjust to final packing). A 1-cycle
`sample_ready` strobe is **optional** on a spare `uo`/`uio` bit (document it if added); the
testbench can also poll by watching the readback change. Tie off every truly unused input bit.

## Implementation tasks

- [x] Scaffold `designs/pdm_cic/` by copying the structure of `designs/tt_um_tapewright_pwm/`;
      swap all `tt_um_tapewright_pwm` / `pwm` names to `tt_um_pdm_cic` / `pdm_cic`.
- [x] Write `src/cic_decimator.v` **first** (the reusable artifact):
  - [x] `default_nettype none`; parameters `N`,`R`,`M`,`IN_W`. Every port documented in a header.
  - [x] `localparam ACC_W = IN_W + $clog2((R*M)**N)`; Hogenauer derivation commented; all
        integrator/comb regs sized to `ACC_W`.
  - [x] **N integrator stages** at the input rate (cascaded `acc <= acc + stage_in`).
  - [x] **Decimation strobe**: 1-in-`R` enable from an input-sample counter.
  - [x] **N comb stages** at the decimated rate (`y = x − x_delayed_by_M`, M-deep), cascaded;
        emits `sample_out` (`ACC_W` bits) + `sample_out_valid` once per R inputs.
  - [x] No second clock — everything on `clk`, gated by valid/strobe enables.
- [x] Write `src/tt_um_pdm_cic.v`:
  - [x] `default_nettype none`, standard TT ports, `localparam R=32, N=2, M=1`.
  - [x] **PDM clock-gen**: counter on `clk` → `pdm_clk` output waveform + 1-cycle `pdm_sample_en`.
  - [x] **1-bit sampler**: latch `pdm_data` on the `pdm_clk` rising edge.
  - [x] Instantiate **`cic_decimator #(.N(N), .R(R), .M(M), .IN_W(1))`**; capture `sample_out`
        into a holding register on `sample_out_valid`.
  - [x] **Readout mux**: `uo_out = byte_sel ? sample_hi : sample_lo` (high byte zero-padded).
        `uio_oe` per-bit (`8'b1111_1101`); unused inputs tied off.
- [x] Write `config.yaml` (both source files listed; CLOCK_PERIOD 20; DIE_AREA [0,0,160,100]; sky130A;
      with the integrator-adder timing note).
- [x] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_pdm_cic`, `tiles: "1x1"`, full pinout.
- [x] Write `test/test_pdm_cic.py` + `test/Makefile` (compiles **both** source files).
- [x] Lint clean — `iverilog -Wall -g2012` on both files (verilator unavailable in sandbox; `verilator --lint-only` DEFERRED: runner).
- [x] Run cocotb: `make SIM=icarus`: 5/5 PASS.
- [x] Verify: `.venv/bin/mandalathread verify designs/pdm_cic/test/results.xml` → pass.
- [x] Harden: `.venv/bin/mandalathread harden designs/pdm_cic/config.yaml ...` → clean (O-0, 2026-06-20).
- [x] Introspect: `mandalathread metrics`/`classify designs/pdm_cic --latest` → `clean`; 1×1.
- [x] Write `README.md` and `docs/info.md` (PDM clocking, CIC structure, bit growth, two-byte readout).
- [x] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_pdm_cic.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`, reset
via `rst_n`, `ClockCycles` / `RisingEdge`, exact assertions). A small Python helper drives the
`pdm_data` pin on the sampled edge and reads back the PCM sample via the two-byte mux:

- [x] **DC / constant density** — drove all-ones → 1024, all-zeros → 0, 1/2 → 512, 1/4 → 256
      (exactly the CIC gain `(R·M)^N`) after settling. — `test_dc_full`/`test_dc_zero`/`test_dc_fractions`
- [x] **Low-frequency tone** — stepped density up across patterns; asserted the decimated output
      tracks monotonically (`[128,256,512,768,1024]`). — `test_tracking`
- [x] **Saturation / no overflow** — sustained all-ones across several output windows; output
      holds full-scale (1024) and never wraps (`ACC_W` sizing prevents rollover). — `test_no_overflow`

## Out of scope

- **Droop-compensation FIR** (CIC passband droop correction) — future.
- **Half-band / decimation-by-2 post-filter** stages after the CIC — future.
- **Stereo PDM** (two mics on one clock, channel interleave) — future.
- **Runtime-configurable R / N / M** (no register bus on this tile — all `localparam`) — future.

List the above as future work. The **`cic_decimator` submodule is consumed by order 07
(`07-delta-sigma-adc.md`)**: order 07 instantiates it verbatim on its Δ-Σ modulator output, so
keep it PDM-agnostic and clean.

## References

- Pattern / template: `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src, test).
- CIC theory: Hogenauer, *An economical class of digital filters for decimation and
  interpolation* — bit growth = `N·log2(R·M)`; gain = `(R·M)^N`.
- Reused by **order `07-delta-sigma-adc.md`** (same `cic_decimator` on the modulator output).
- Runbook + shared DoD / commands: `docs/work/README.md`.
