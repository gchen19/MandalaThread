# Arc 4 / A1 — two-stage Miller OTA, phase-margin compensation (live)

**Status: ✅ canonical Miller compensation across corners (2026-06-21).** A textbook
two-stage **Miller OTA** on real IHP PSP-103 MOS, whose **phase margin** the sizing loop
tunes by growing the compensation cap `Cc` until PM ≥ 60° holds in every corner — the
classic analog stabilization move, driven by the harness with worst-corner signoff.

## What it shows

Beyond the single-stage 5T OTA (`../analog-a1-mos-ota/`), this is a real two-stage amp with
the full A1 stack and a *stability* spec. Captured trajectory (`result.json`) — worst-corner
phase margin across `mos_ss/tt/ff` (3 live ngspice sims/step):

| step | Cc (pF) | worst-corner PM | gain | decision |
|---|---|---|---|---|
| 0 | 1.000 | 29.4° | 47.3 dB | `compensate_phase_margin (advisory)` |
| 1 | 1.500 | 39.1° | 47.3 dB | `compensate_phase_margin (advisory)` |
| 2 | 2.250 | 47.8° | 47.3 dB | `compensate_phase_margin (advisory)` |
| 3 | 3.375 | 54.6° | 47.3 dB | `compensate_phase_margin (advisory)` |
| 4 | 5.062 | 59.6° | 47.3 dB | `compensate_phase_margin (advisory)` |
| 5 | 7.594 | 63.1° | 47.3 dB | **accepted** (PM ≥ 60° & gain ≥ 40 dB, all corners) |

The `compensate_phase_margin` recipe grows `Cc` ×1.5/step: a larger Miller cap pulls the
dominant pole down and pole-splits, raising PM (at the cost of UGBW). Gain (47.3 dB) is
spec-met throughout, so PM gates. Each advisory move carries the unproven-tuning caveat
(D-010/D-011); the result is a proposal for human sign-off.

## The circuit + measurement

Two-stage Miller OTA: NMOS diff pair + PMOS mirror load (stage 1) → PMOS common-source
(stage 2), Miller cap `Cc` from `vout` to the stage-1 output. Bias from a 10 µA reference
mirrored to the tail and second-stage load.

**Open-loop AC via a DC-feedback testbench:** a 1 TH inductor closes the loop at DC (so the
output self-biases to the input common mode — robust across corners, avoiding the degenerate
DC equilibrium) and opens it at AC; a 1 TF cap grounds the feedback input at AC. So
`vdb(out)`/`vp(out)` are the open-loop gain/phase. Phase margin = 180° + ∠A at unity-gain
frequency (ngspice `vp()` is radians, converted in the deck). PSP-103 OSDI models load via a
`.spiceinit` the driver writes beside the netlist.

## Pareto frontier (`optimize_miller.py`)

Beyond *closing* a phase-margin spec, `optimize_analog` sweeps `Cc` and reports the **Pareto
frontier** of the classic Miller trade — UGBW vs phase margin — among spec-clean points
(gain ≥ 40 dB, PM ≥ 45°). Nominal corner, live PSP-103 sims (`result_pareto.json`):

| Cc (pF) | UGBW | phase margin | gain |
|---|---|---|---|
| 2.0 | 19.38 MHz | 47.4° | 49.2 dB |
| 3.0 | 13.55 MHz | 54.6° | 49.2 dB |
| 4.0 | 10.36 MHz | 58.5° | 49.2 dB |
| 6.0 | 7.02 MHz | 62.6° | 49.2 dB |
| 8.0 | 5.30 MHz | 64.7° | 49.2 dB |
| 12.0 | 3.55 MHz | 66.8° | 49.2 dB |
| 16.0 | 2.67 MHz | 67.9° | 49.2 dB |

Every point is non-dominated (each Cc buys phase margin by giving up UGBW) → the frontier *is*
the trade curve. `best UGBW` = Cc 2 pF (19.4 MHz); `best PM` = Cc 16 pF (67.9°). Cc = 1/1.5 pF
fall below the PM floor and are excluded. This is the design choice a human picks from — the
loop closes a point, `optimize` shows the whole trade.

## Run it

```bash
bash spikes/analog-a1-miller-ota/run.sh                  # close a PM spec (sizing loop)
python3 spikes/analog-a1-miller-ota/optimize_miller.py   # the UGBW-vs-PM Pareto frontier
```

Needs OSDI models compiled (see `../analog-a1-mos-ota`); ngspice via nix.

The loop/recipe/fan-out logic is CI-locked ngspice-free in `tests/test_analog_*`
(`test_phase_margin_recipe_matches_on_cc_knob` covers the new recipe); this demo is the live
proof.
