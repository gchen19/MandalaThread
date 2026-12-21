# tt_um_pdm_cic — PDM mic front-end + CIC decimator (work order 06)

A PDM (pulse-density-modulation) microphone front-end on the Tiny Tapeout tile.
It generates the PDM clock, samples the 1-bit PDM data stream, and runs it
through a **CIC (cascaded integrator–comb) decimation filter** to produce a
multi-bit PCM sample.

## Reusable artifact: `cic_decimator.v`

The CIC is a clean, **standalone, PDM-agnostic** submodule (`src/cic_decimator.v`)
with documented ports and parameters `N` (stages), `R` (decimation), `M`
(differential delay), `IN_W` (input width). **Order 07 (Δ-Σ ADC) instantiates the
exact same block** on its modulator output. `tt_um_pdm_cic` is just the first
consumer.

## Design

- **Single clock domain.** `pdm_clk` is produced by counter division of `clk` and
  emitted as an output waveform, plus a one-cycle `pdm_sample_en` enable — no
  second clock tree. `pdm_data` is sampled on the `pdm_clk` rising edge.
- **CIC** (`R=32, N=2, M=1`): N integrator stages at the PDM rate, a 1-in-R
  decimation strobe, then N comb stages (each with M-deep differential delay) at
  the decimated rate. DC gain = `(R·M)^N = 1024`.
- **No overflow.** All integrator/comb registers are sized to
  `ACC_W = IN_W + ceil(N·log2(R·M)) = 11` bits (Hogenauer bit-growth), so the
  output never wraps.
- **Two-byte readback.** The 11-bit PCM sample is read over `uo_out` in two bytes
  selected by `byte_sel` (`ui_in[0]`): low byte when 0, `{5'b0, sample[10:8]}` when 1.

## Testbench

`test/test_pdm_cic.py` is a cocotb suite (run in a verilator+cocotb env; the
Makefile compiles both source files):

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/pdm_cic/test SIM=verilator'
mandalathread verify designs/pdm_cic/test/results.xml
```

Cases: **DC / constant density** (all-ones → 1024, all-zeros → 0, 1/2 → 512, 1/4 →
256 — the CIC gain), **low-frequency tracking** (output rises monotonically with
density: `[128,256,512,768,1024]`), and **saturation / no overflow** (sustained
all-ones holds full-scale and never wraps).

## Harden (signoff)

```bash
mandalathread harden  designs/pdm_cic/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/pdm_cic --latest
mandalathread classify designs/pdm_cic --latest
```

Target: clean signoff (DRC 0, LVS pass, antenna 0) fitting a single TT 1×1 tile.
(The chain of N wide integrator adders can pressure timing — relax density or
pipeline an adder before widening the die if STA fails on the runner.)

## Out of scope

Droop-compensation FIR, half-band post-filter, stereo PDM, and runtime-configurable
`R`/`N`/`M` (all `localparam`) — future work. The `cic_decimator` submodule is
consumed verbatim by order 07 (Δ-Σ ADC).
