# PDM mic + CIC decimator — scoped work order

**Status:** NOT STARTED · **Design dir:** designs/pdm_cic/ · **Depends on:** none · **Est. tiles:** 1×1 · **Loop:** ralph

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
- [ ] `src/tt_um_pdm_cic.v` (+ `src/cic_decimator.v`) implements the spec; `verilator --lint-only -Wall` clean.
- [ ] `test/test_pdm_cic.py` covers the listed cases; all pass; `tapewright verify` → pass.
- [ ] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [ ] `README.md` + `docs/info.md` written.
- [ ] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD — may defer to the self-hosted runner:*
- [ ] `tapewright harden` → clean signoff: DRC 0, LVS pass, antenna 0.
- [ ] tile-fit: `tapewright`'s `fits_tt_tile` true at 1×1.

*Component-specific:*
- [ ] **PDM clock generated** at the correct rate by counter division of the system `clk`
      (output waveform + a 1-cycle sample enable — no second clock tree; sample on the spec'd edge).
- [ ] CIC has **N integrator stages running at the high (PDM) rate** followed by **N comb
      stages running at the decimated rate**, each comb with **differential delay M**.
- [ ] A **decimation strobe** (1-in-R sample enable) gates the comb section and emits one PCM
      sample per R input samples.
- [ ] Internal register width is sized to **`ceil(N·log2(R·M)) + input_width`** so the
      integrators **cannot overflow**; assert this width in the source (`localparam` + a comment
      deriving it) — there is **no wrap** anywhere in the pipeline.
- [ ] A **constant PDM stream** (fixed density) decimates to the **expected DC code** after the
      pipeline settles (allow N·M input samples of group delay before checking).
- [ ] `cic_decimator` is a **standalone module** with **documented ports** (parameters `N`, `R`,
      `M`, `IN_W`; clocked input, sample-in valid, sample-out + sample-out valid/strobe) and is
      **instantiated by** `tt_um_pdm_cic` — reusable verbatim by order 07.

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

- [ ] Scaffold `designs/pdm_cic/` by copying the structure of `designs/tt_um_tapewright_pwm/`
      (config.yaml, info.yaml, src/, test/Makefile + test, README.md, docs/info.md); swap all
      `tt_um_tapewright_pwm` / `pwm` names to `tt_um_pdm_cic` / `pdm_cic`.
- [ ] Write `src/cic_decimator.v` **first** (the reusable artifact):
  - [ ] `default_nettype none`; parameters `N` (stages), `R` (decimation), `M` (diff delay),
        `IN_W` (input width, 1 for PDM). Document every port in a header block.
  - [ ] `localparam ACC_W = IN_W + $clog2( (R*M) ** N )` (i.e. `IN_W + ceil(N·log2(R·M))`);
        comment the Hogenauer bit-growth derivation. Size **all** integrator/comb regs to `ACC_W`.
  - [ ] **N integrator stages** at the input (high) rate: each `acc <= acc + stage_in` every
        input-valid cycle; cascade stage to stage. (Two's-complement wrap is harmless *inside*
        integrators if `ACC_W` is correct, but size so the *output* never overflows.)
  - [ ] **Decimation strobe**: a 1-in-`R` enable derived from an input-sample counter.
  - [ ] **N comb stages** at the decimated rate: each `y <= x - x_delayed_by_M` (M registers
        deep), clocked only on the decimation strobe; cascade. Emit `sample_out` (`ACC_W` bits)
        with a `sample_out_valid` strobe once per R inputs.
  - [ ] No second clock — everything on the wrapper's `clk`, gated by valid/strobe enables.
- [ ] Write `src/tt_um_pdm_cic.v`:
  - [ ] `default_nettype none`, standard TT port list, `localparam R=32, N=2, M=1` (tunable).
  - [ ] **PDM clock-gen**: counter on `clk` dividing to a `pdm_clk` output waveform plus a
        1-cycle `pdm_sample_en` enable; document the rate (`clk / PDM_DIV`).
  - [ ] **1-bit sampler**: latch `pdm_data` on the spec'd `pdm_clk` edge; present it (as a 1-bit
        unsigned/signed value per the chosen convention) with `pdm_sample_en` to the decimator.
  - [ ] Instantiate **`cic_decimator #(.N(N), .R(R), .M(M), .IN_W(1))`**; feed sampled bit +
        `pdm_sample_en`; capture `sample_out` into a holding register on `sample_out_valid`.
  - [ ] **Readout mux**: `uo_out = byte_sel ? sample_hi : sample_lo` (high byte zero-padded
        above the true MSB). Optional `sample_ready` strobe. Drive `uio_oe` per-bit; tie off unused.
- [ ] Write `config.yaml`: `DESIGN_NAME: tt_um_pdm_cic`,
      `VERILOG_FILES:` listing **both** `dir::src/tt_um_pdm_cic.v` and `dir::src/cic_decimator.v`,
      `CLOCK_PORT: clk`, `CLOCK_PERIOD: 20`, `FP_SIZING: absolute`,
      `DIE_AREA: [0, 0, 160, 100]`, `PL_TARGET_DENSITY_PCT: 50`, `PDK: sky130A`.
      **Note:** the chain of N wide integrator adders may pressure timing — if STA fails, run a
      mild iterate exerciser (relax `PL_TARGET_DENSITY_PCT`, or pipeline an adder) before widening die.
- [ ] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_pdm_cic`, `clock_hz: 50000000`,
      `tiles: "1x1"`, full `pinout` map matching the Interface table above.
- [ ] Write `test/test_pdm_cic.py` + `test/Makefile` (`TOPLEVEL = tt_um_pdm_cic`,
      `MODULE = test_pdm_cic`; ensure the Makefile compiles **both** source files).
- [ ] Lint: `nix-shell ~/librelane -p verilator --run 'verilator --lint-only -Wall designs/pdm_cic/src/tt_um_pdm_cic.v designs/pdm_cic/src/cic_decimator.v'`.
- [ ] Run cocotb: `cd ~/librelane && nix-shell --run 'make -C ~/TapeWright/designs/pdm_cic/test SIM=verilator'`.
- [ ] Verify: `.venv/bin/tapewright verify designs/pdm_cic/test/results.xml` → pass.
- [ ] Harden: `.venv/bin/tapewright harden designs/pdm_cic/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel`.
- [ ] Introspect: `.venv/bin/tapewright metrics designs/pdm_cic --latest` and
      `.venv/bin/tapewright classify designs/pdm_cic --latest`; confirm clean signoff + tile-fit.
- [ ] Write `README.md` (one-paragraph what/how) and `docs/info.md` (TT how-it-works / how-to-test;
      explain PDM clocking, the CIC structure, bit growth, and the two-byte readout).
- [ ] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_pdm_cic.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`, reset
via `rst_n`, `ClockCycles` / `RisingEdge`, exact assertions). A small Python helper drives the
`pdm_data` pin on the sampled edge and reads back the PCM sample via the two-byte mux:

- [ ] **DC / constant density** — drive a constant-density PDM bitstream (e.g. all-ones → full,
      a fixed 1-in-k pattern → mid-scale). After the pipeline settles (allow ≥ `N·M·R` input
      samples of group delay), assert the decimated code **equals the expected DC level** for
      that density (computed from the CIC gain `(R·M)^N`).
- [ ] **Low-frequency tone** — model a slow sinusoid as time-varying PDM density (a simple
      1-bit Δ-Σ encode in the testbench). Step the density up and down; assert the decimated
      output **tracks** the input level monotonically (output rises when density rises, falls
      when it falls) — coarse tracking, not a bit-exact reconstruction.
- [ ] **Saturation / no overflow** — drive an **all-ones** input for long enough to fully load
      the integrators; assert the output **saturates to full-scale and does not wrap** (the
      `ACC_W` sizing must prevent any rollover). Sweep a couple of `(R, N, M)` settings via
      `localparam` if practical.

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
