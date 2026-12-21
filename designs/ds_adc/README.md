# tt_um_ds_adc — first-order Δ-Σ ADC, digital-on-chip (work order 07)

A **first-order delta-sigma ADC** whose entire on-chip portion is **100%
standard-cell digital** — no analog cells, no macros. The analog loop filter
lives **off-chip** as an external RC integrator on the test board.

## The digital / analog boundary (the whole point)

| Block | Where | What |
|---|---|---|
| **Comparator** | `COMPARATOR_IN` = **input pin** `uio[0]` | a 1-bit slicer; its logic threshold ≈ V<sub>DD</sub>/2 *is* the comparison. No analog comparator on-chip. |
| **DAC / feedback** | `FEEDBACK_OUT` = **output pin** `uio[1]` | the 1-bit feedback bit. |
| **Loop filter** | **external RC** | sums `FEEDBACK_OUT` against V<sub>in</sub> through resistors, off-chip. |

`uio[0]` and `uio[1]` are the **only analog-facing nets** in the design.

On-chip is just: (a) a **1-bit feedback register** that samples `COMPARATOR_IN`
and re-drives `FEEDBACK_OUT` (this single flop closes the first-order Δ-Σ loop
through the external RC), and (b) the **`cic_decimator` reused verbatim from order
06** (see `src/PROVENANCE.md`) which integrates the 1-bit bitstream over `OSR`
cycles into a multi-bit code tracking the DC input.

`osr_sel` (`ui_in[1:0]`) picks among compile-time OSR presets (16/32/64/128),
implemented as a mux over independent `cic_decimator` instances. The code is read
over `uo_out` in two bytes via `byte_sel` (`ui_in[2]`); `code_valid` (`uio[2]`)
pulses once per OSR window.

## Bench wiring

```
Vin ──[ R ]──┬── summing node ──[ external RC ]──► uio[0] COMPARATOR_IN
 uio[1] ─[ R ]┘   (integrator / loop filter)
 FEEDBACK_OUT
```

Two equal summing resistors (e.g. 10 kΩ) from `Vin` and `FEEDBACK_OUT` into an RC
integrator (e.g. R 10 kΩ, C 10 nF) whose output drives `COMPARATOR_IN`. Pick the
RC time constant ≫ the modulator sample period and choose `OSR` for the desired
bandwidth/resolution trade-off.

## Testbench

`test/test_ds_adc.py` models the external RC integrator (leaky integrator) and
comparator (threshold) in Python and **closes the loop through the DUT**:

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/ds_adc/test SIM=verilator'
mandalathread verify designs/ds_adc/test/results.xml
```

Cases: **closed-loop modulator** (stable, 1-bit density tracks V<sub>in</sub>),
**DC sweep monotonicity** (code non-decreasing as V<sub>in</sub> rises), **linearity**
(max INL ≈ 1 LSB over the sweep, well within a 6%-FS bound), and **OSR resolution**
(higher OSR preset → larger gain / finer resolution).

## Harden (signoff)

```bash
mandalathread harden  designs/ds_adc/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/ds_adc --latest
mandalathread classify designs/ds_adc --latest
```

Target: clean signoff (DRC 0, LVS pass, antenna 0), fitting a single TT 1×1 tile,
with **no macros** (pure standard-cell digital).

## Out of scope

Second-order / MASH modulators, an on-chip comparator or integrator, a true
on-chip analog ADC (needs the separate Tiny Tapeout analog flow — xschem/magic —
which MandalaThread does not drive), self-calibration, and DEM — all future work.
