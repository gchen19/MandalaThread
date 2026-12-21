# Δ-Σ ADC (external RC, digital on-chip) — scoped work order

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; **2×1 tile**, 3372 inst, 85.0% util — grown from 1×1, see below) · **Design dir:** designs/ds_adc/ · **Depends on:** 06-pdm-cic (cic_decimator) · **Tiles:** 2×1 (measured) · **Loop:** ralph

## Goal

A **first-order delta-sigma ADC** whose entire on-chip portion is **100% standard-cell
digital** — no analog cells, no macros. The analog loop filter lives **off-chip** as an
external RC integrator on the test board. On-chip logic is just (a) a **1-bit feedback
register** that samples the comparator input and re-drives the feedback bit, and (b) the
**CIC decimator reused from order 06** that integrates the bitstream over `OSR` cycles into
an **8–10-bit code** tracking a DC input. Resolution/bandwidth are modest by design
(≈8–10 bits, low-kHz), but it is a **real ADC**.

The clean digital/analog split — and which physical pins cross it — is the whole point of
this order, so make that boundary prominent everywhere (Interface, README, `docs/info.md`):

- **Comparator** = a digital **input pin** (`COMPARATOR_IN`) used as a 1-bit slicer; its logic
  threshold ≈ V<sub>DD</sub>/2 *is* the comparison. **No analog comparator on-chip.**
- **DAC / feedback** = a digital **output pin** (`FEEDBACK_OUT`) driving the 1-bit feedback.
- **Loop filter / integrator** = the **external RC** that sums `FEEDBACK_OUT` against V<sub>in</sub>
  through resistors. **Off-chip, on the board.**

Verified by a cocotb suite in which the **external RC integrator and the comparator are
MODELED behaviorally in Python** (a leaky-integrator + sign/threshold loop), the **on-chip
RTL is the DUT**, and the loop is closed through the DUT's `FEEDBACK_OUT` → model →
`COMPARATOR_IN`. A swept DC input must produce a **monotonic, roughly-linear** code.
Hardened to a clean LibreLane signoff on a single 1×1 tile.

## System diagram

```
            OFF-CHIP ANALOG (test board)                |          ON-CHIP DIGITAL
                                                        |
   Vin ──[ R ]──┐                                       |
                ├── summing node ──[ external RC ]──► COMPARATOR_IN (input pin = 1-bit slicer,
   FEEDBACK ─[ R ]┘   (integrator / loop filter)        |              threshold ≈ VDD/2)
       ▲                                                |                   │
       │                                                |                   ▼
       │                                                |        ┌──────────────────────┐
   FEEDBACK_OUT (output pin = 1-bit DAC) ◄──────────────┼────────┤ 1-bit feedback reg    │
                                                        |        │  (samples COMPARATOR_IN)│
                                                        |        └───────────┬────────────┘
                                                        |                    │ bitstream
                                                        |                    ▼
                                                        |        ┌──────────────────────┐
                                                        |        │ cic_decimator         │  → digital code out
                                                        |        │  (REUSED from order 06)│    (uo_out, 8–10 bit)
                                                        |        └──────────────────────┘
```

On-chip = the feedback register + the CIC decimator (pure digital). Off-chip = the two
summing resistors and the RC integrator. The comparator and DAC are *pins*, not circuits.

## Definition of Done

*Local DoD — a session can finish these without dedicated hardware:*
- [x] `src/tt_um_ds_adc.v` implements the spec; lint clean (`iverilog -Wall -g2012`; `verilator --lint-only` DEFERRED: runner).
- [x] `test/test_ds_adc.py` covers the listed cases; all 3 pass (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/ds_adc/`
- [x] tile-fit: `fits_tt_tile` true at **2×1** (die 32000 µm² = 2 tiles; 3372 inst, 85.0% util). **Does NOT fit 1×1.**

> **O-0 measured outcome (2026-06-20).** Two real findings: (1) inherits the
> `cic_decimator.v` synth-check fix (order 06) — without it the harden aborts at
> `YosysSynthChecks`. (2) The **Est. tiles 1×1 was wrong**: four parallel CIC instances
> (one per OSR preset, up to 15-bit accumulators) overflow a 1×1 tile — global placement
> aborts at **167% utilization** (`[GPL-0301]`). Lowering `FP_CORE_UTIL` cannot help an
> `FP_SIZING: absolute` die, so `DIE_AREA` was grown to **2×1 (320×100)**; closes clean at
> 85% util. `mandalathread iterate`'s placement_overflow recipe (lower util) was tried first and
> correctly judged insufficient for an absolute-sized die.

*Component-specific:*
- [x] On-chip RTL is **100% standard-cell digital** — `iverilog -Wall` clean, no macros/analog
      cells (feedback flop + reused CIC only); `verilator`/synth confirmation DEFERRED: runner.
- [x] The **feedback register** (sampling `COMPARATOR_IN`) + **comparator input pin** + **CIC
      decimator** form a **closed first-order delta-sigma loop** in the cocotb model. — `test_closed_loop`
- [x] A **swept DC input** (Vin 0 → full-scale) yields a **monotonic** decimated code — no
      decreasing steps (`[0,64,128,…,1024]`). — `test_dc_sweep`
- [x] Code is **roughly linear** to ≈8-bit accuracy: **max INL ≈ 1.0 LSB** over the sweep
      (threshold 6% FS = 61 LSB at R=32). — `test_dc_sweep`
- [x] The CIC is the **reused `cic_decimator` from order 06** — copied verbatim, instantiated not
      reimplemented; provenance in `src/PROVENANCE.md`.
- [x] `OSR`/decimation is a `localparam` preset set selectable via `osr_sel` (`ui_in[1:0]`); code
      width derives from it (higher OSR → larger gain). — `test_osr_resolution`

## Interface (TT pinout)

`OSR` (oversampling / decimation ratio) is a `localparam` with a small set of presets; a
2-bit `osr_sel` on `ui_in` picks among them at runtime (mux of compile-time presets — no
register bus on this tile). Output code is `CODE_W` bits (8–10); if `CODE_W > 8` the code is
read out as **high byte then low byte** muxed by `byte_sel`, else the low 8 bits sit on
`uo_out` directly. **Annotated below: which pins wire to external analog passives.**

| Pin | Dir | Name | Meaning |
|---|---|---|---|
| uio_in[0] | in | `COMPARATOR_IN` | **← EXTERNAL RC integrator output.** 1-bit slicer input (threshold ≈ VDD/2). **Analog-facing pin.** |
| uio_out[1] | out | `FEEDBACK_OUT` | **→ EXTERNAL summing resistor.** 1-bit DAC / delta-sigma feedback bit. **Analog-facing pin.** |
| ui_in[1:0] | in | `osr_sel[1:0]` | select OSR/decimation preset (00=lowest … 11=highest) |
| ui_in[2] | in | `byte_sel` | when `CODE_W>8`: 0 = low byte on `uo_out`, 1 = high byte (top `CODE_W-8` bits) |
| uo_out[7:0] | out | `code_out[7:0]` | decimated ADC code byte selected by `byte_sel` |
| uio_out[2] | out | `code_valid` | 1-cycle pulse when a fresh decimated code is latched (one per `OSR` window) |

Drive `uio_oe` per-bit: `0` for `uio[0]` (`COMPARATOR_IN`, an **input**), `1` for `uio[1]`
(`FEEDBACK_OUT`) and `uio[2]` (`code_valid`) outputs → `uio_oe = 8'b0000_0110`. Tie off all
unused `ui_in` / `uio_in` bits with a `wire _unused = &{...}` line. Document every bit in
`info.yaml`, and **mark `uio[0]` and `uio[1]` as the two pins that connect to the off-chip
RC + summing resistors** (the only analog-facing nets in the whole design).

## Implementation tasks

- [x] Scaffold `designs/ds_adc/` from the PWM template; swap `tt_um_tapewright_pwm`/`pwm` →
      `tt_um_ds_adc`/`ds_adc`.
- [x] **Reuse the decimator:** copied `cic_decimator` from `designs/pdm_cic/src/` verbatim into
      `designs/ds_adc/src/cic_decimator.v`, added to `VERILOG_FILES`, with `src/PROVENANCE.md`
      recording source path + commit (`908f5385…`). Instantiated, not reimplemented; unmodified.
- [x] Write `src/tt_um_ds_adc.v`:
  - [x] `default_nettype none`, standard TT ports, `localparam`s for the OSR presets (16/32/64/128).
  - [x] **Feedback register:** samples `COMPARATOR_IN` (`uio_in[0]`) on `clk`, drives
        `FEEDBACK_OUT` (`uio_out[1]`) — single flop closing the first-order loop through the
        external RC. Comparator and DAC documented as **pins, not circuits**.
  - [x] **Decimator:** instantiates `cic_decimator` (one per OSR preset) fed the modulator bit;
        `osr_sel` muxes the selected code + `code_valid`.
  - [x] **Readout mux:** `byte_sel` selects low/high code byte onto `uo_out`.
  - [x] `uio_oe = 8'b0000_0110`; unused inputs tied off.
- [x] Write `config.yaml` (both source files; CLOCK_PERIOD 20; DIE_AREA [0,0,160,100]; sky130A).
- [x] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_ds_adc`, `tiles: "1x1"`, full pinout
      with `uio[0]`/`uio[1]` annotated as the off-chip-RC / analog-facing pins.
- [x] Write `test/test_ds_adc.py` + `test/Makefile` (compiles both sources).
- [x] Lint clean — `iverilog -Wall -g2012` (no analog/macro deps; `verilator --lint-only` DEFERRED: runner).
- [x] Run cocotb: `make SIM=icarus`: 3/3 PASS.
- [x] Verify: `.venv/bin/mandalathread verify designs/ds_adc/test/results.xml` → pass.
- [x] Harden: `.venv/bin/mandalathread harden designs/ds_adc/config.yaml ...` → clean at 2×1 (O-0, 2026-06-20).
- [x] Introspect: `mandalathread metrics`/`classify designs/ds_adc --latest` → `clean`, no macros; 2×1.
- [x] Write `README.md` + `docs/info.md` (external RC values, digital/analog boundary, bench-wiring note).
- [x] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_ds_adc.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`, reset
via `rst_n`, `ClockCycles` / `RisingEdge`, exact assertions). **The external analog is the
testbench's job:** model the RC integrator as a discrete **leaky integrator** and the
comparator as a **sign/threshold** on its state; close the loop with the DUT's `FEEDBACK_OUT`:

- [x] **Closed-loop modulator** — Python leaky-integrator `v += k*(Vin − feedback)` (feedback ←
      DUT `FEEDBACK_OUT`), `COMPARATOR_IN = (v ≥ 0)`; loop closed through the DUT. Loop stable
      (integrator state bounded) and 1-bit density tracks `Vin` (0.25/0.5/0.75 within 0.05). — `test_closed_loop`
- [x] **DC sweep / monotonicity** — swept `Vin` 0→1 in 1/16 steps; code monotonically
      non-decreasing (`[0,64,…,1024]`). — `test_dc_sweep`
- [x] **Linearity (~8-bit)** — deviation from the ideal line `Vin·gain`: **max INL ≈ 1.0 LSB**
      (threshold 6% FS = 61 LSB at R=32; gain 1024). — `test_dc_sweep`
- [x] **Settling vs OSR** — per preset the code settles and a **higher OSR → larger gain / finer
      resolution** (full-scale codes `[192,768,3072,12288]` for R=16/32/64/128). — `test_osr_resolution`

## Out of scope

- **Second-order / MASH** modulators (single integrator, first-order only here).
- An **on-chip comparator or on-chip integrator** — the comparator and loop filter are an
  input pin (slicer) and an external RC by construction.
- A **true on-chip analog ADC** (SAR, pipelined, or Δ-Σ with on-chip analog blocks). That
  needs transistor-level analog design (**xschem/magic**, analog extraction/LVS) and the
  separate **Tiny Tapeout analog flow** — a **different toolchain that MandalaThread does NOT
  drive**. See the *"ADC — yes, with a precise boundary"* section of
  [`../toy-problems.md`](../toy-problems.md) for the rationale.
- Higher-order modulators, on-chip self-calibration, and dynamic-element-matching are noted
  as **future work**, not part of this order.

## References

- Pattern / template: `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src, test).
- Reused submodule: **`cic_decimator`** from order `06-pdm-cic` (`designs/pdm_cic/src/`) —
  copied per the source convention, instantiated not reimplemented.
- Boundary rationale (digital vs analog ADC): the *"ADC — yes, with a precise boundary"*
  section of [`../toy-problems.md`](../toy-problems.md).
- Runbook + shared Definition of Done / commands: `docs/work/README.md`.
