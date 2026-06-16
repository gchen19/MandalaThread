# Δ-Σ ADC (external RC, digital on-chip) — scoped work order

**Status:** NOT STARTED · **Design dir:** designs/ds_adc/ · **Depends on:** 06-pdm-cic (cic_decimator) · **Est. tiles:** 1×1 · **Loop:** ralph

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
- [ ] `src/tt_um_ds_adc.v` implements the spec; `verilator --lint-only -Wall` clean.
- [ ] `test/test_ds_adc.py` covers the listed cases; all pass; `tapewright verify` → pass.
- [ ] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [ ] `README.md` + `docs/info.md` written.
- [ ] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD — may defer to the self-hosted runner:*
- [ ] `tapewright harden` → clean signoff: DRC 0, LVS pass, antenna 0.
- [ ] tile-fit: `tapewright`'s `fits_tt_tile` true at 1×1.

*Component-specific:*
- [ ] On-chip RTL is **100% standard-cell digital** — `verilator --lint-only -Wall` clean,
      synthesizes with **no macros / no analog cells** (confirm in `metrics`/`classify`).
- [ ] The **feedback register** (sampling `COMPARATOR_IN`) + **comparator input pin** +
      **CIC decimator** form a **closed first-order delta-sigma loop** in the cocotb model.
- [ ] A **swept DC input** (Vin 0 → full-scale in the behavioral model) yields a **monotonic**
      decimated code across the range — **no decreasing steps** as Vin rises.
- [ ] Code is **roughly linear** over the range to ≈**8-bit** accuracy (document the metric:
      e.g. max INL/DNL deviation in LSBs over the sweep).
- [ ] The CIC decimator is the **reused `cic_decimator` submodule from order 06**
      (`designs/pdm_cic`) — **instantiated, not reimplemented**; provenance documented.
- [ ] `OSR` / decimation ratio is a `localparam` (compile-time), selectable per the
      `ui_in` OSR-select bits documented below; output code width derives from it.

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

- [ ] Scaffold `designs/ds_adc/` by copying the structure of `designs/tt_um_tapewright_pwm/`
      (config.yaml, info.yaml, src/, test/Makefile + test, README.md, docs/info.md); swap all
      `tt_um_tapewright_pwm` / `pwm` names to `tt_um_ds_adc` / `ds_adc`.
- [ ] **Reuse the decimator:** copy `cic_decimator` from `designs/pdm_cic/src/` into
      `designs/ds_adc/src/cic_decimator.v` and add `src/cic_decimator.v` to `VERILOG_FILES`
      (alongside `src/tt_um_ds_adc.v`). Add a header note + `src/PROVENANCE.md` recording the
      **source convention**: the module is **shared from order 06 (`designs/pdm_cic`)**,
      copied verbatim, not reimplemented; record the source path/commit. (Do not modify the
      decimator's behavior; if order 06 isn't built yet, build/borrow its `cic_decimator`
      first — that is the declared dependency.)
- [ ] Write `src/tt_um_ds_adc.v`:
  - [ ] `default_nettype none`, standard TT port list, `localparam`s for the `OSR` presets
        and `CODE_W` (8–10).
  - [ ] **Feedback register:** sample `COMPARATOR_IN` (`uio_in[0]`) on `clk`; drive
        `FEEDBACK_OUT` (`uio_out[1]`) from that registered bit — this single flop closes the
        first-order delta-sigma loop through the external RC. Document that the comparator
        and DAC are **pins, not circuits**.
  - [ ] **Decimator:** instantiate `cic_decimator` fed by the modulator bitstream
        (the sampled `COMPARATOR_IN`), with its decimation ratio driven by the `osr_sel`-muxed
        `OSR` preset; latch its output to `code_out` and pulse `code_valid` once per window.
  - [ ] **Readout mux:** `byte_sel` selects low/high byte of the `CODE_W`-bit code onto
        `uo_out` (high byte only meaningful when `CODE_W>8`).
  - [ ] Drive `uio_oe` per-bit (`8'b0000_0110`); tie off unused inputs.
- [ ] Write `config.yaml`: `DESIGN_NAME: tt_um_ds_adc`,
      `VERILOG_FILES: [dir::src/tt_um_ds_adc.v, dir::src/cic_decimator.v]`,
      `CLOCK_PORT: clk`, `CLOCK_PERIOD: 20`, `FP_SIZING: absolute`,
      `DIE_AREA: [0, 0, 160, 100]`, `PL_TARGET_DENSITY_PCT: 50`, `PDK: sky130A`.
- [ ] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_ds_adc`, `clock_hz: 50000000`,
      `tiles: "1x1"`, full `pinout` map matching the Interface table — **annotate `uio[0]`
      and `uio[1]` as the off-chip-RC / analog-facing pins**.
- [ ] Write `test/test_ds_adc.py` + `test/Makefile` (`TOPLEVEL = tt_um_ds_adc`, `MODULE = test_ds_adc`).
- [ ] Lint: `nix-shell ~/librelane -p verilator --run 'verilator --lint-only -Wall designs/ds_adc/src/tt_um_ds_adc.v'`
      — confirm **no analog/macro dependencies** (pure standard-cell digital).
- [ ] Run cocotb: `cd ~/librelane && nix-shell --run 'make -C ~/TapeWright/designs/ds_adc/test SIM=verilator'`.
- [ ] Verify: `.venv/bin/tapewright verify designs/ds_adc/test/results.xml` → pass.
- [ ] Harden: `.venv/bin/tapewright harden designs/ds_adc/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel`.
- [ ] Introspect: `.venv/bin/tapewright metrics designs/ds_adc --latest` and
      `.venv/bin/tapewright classify designs/ds_adc --latest`; confirm clean signoff, tile-fit,
      and **no macros**.
- [ ] Write `README.md` (one-paragraph what/how) and `docs/info.md` (TT how-it-works /
      how-to-test) — **document the external RC values, the digital/analog boundary, and a
      short bench-wiring note** (which two pins go to the RC + summing resistors).
- [ ] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_ds_adc.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`, reset
via `rst_n`, `ClockCycles` / `RisingEdge`, exact assertions). **The external analog is the
testbench's job:** model the RC integrator as a discrete **leaky integrator** and the
comparator as a **sign/threshold** on its state; close the loop with the DUT's `FEEDBACK_OUT`:

- [ ] **Closed-loop modulator** — per `clk`, update the Python leaky-integrator
      `v += k*(Vin − feedback)` (feedback ← DUT `FEEDBACK_OUT`), drive
      `COMPARATOR_IN = (v ≥ threshold)`; let the DUT register it and re-drive `FEEDBACK_OUT`.
      Assert the loop is stable (bounded integrator state) and the 1-bit density tracks `Vin`.
- [ ] **DC sweep / monotonicity** — sweep modeled `Vin` from 0 → full-scale in small steps;
      for each, run the closed loop for ≥ one `OSR` window after settling and capture
      `code_out` on `code_valid`; assert the code sequence is **monotonically non-decreasing**.
- [ ] **Linearity (~8-bit)** — fit a line to the swept (Vin, code) points; assert max deviation
      (INL-style) stays within an ≈8-bit bound; report DNL (no missing/duplicated codes beyond
      tolerance). Document the chosen numeric thresholds.
- [ ] **Settling vs OSR** — for each `osr_sel` preset, assert the code settles within the
      expected number of windows and that a **higher OSR → finer resolution** (more code bits
      exercised / lower quantization step), per the first-order Δ-Σ trade-off.

## Out of scope

- **Second-order / MASH** modulators (single integrator, first-order only here).
- An **on-chip comparator or on-chip integrator** — the comparator and loop filter are an
  input pin (slicer) and an external RC by construction.
- A **true on-chip analog ADC** (SAR, pipelined, or Δ-Σ with on-chip analog blocks). That
  needs transistor-level analog design (**xschem/magic**, analog extraction/LVS) and the
  separate **Tiny Tapeout analog flow** — a **different toolchain that TapeWright does NOT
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
