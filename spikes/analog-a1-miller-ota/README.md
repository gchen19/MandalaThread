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

## Run it

```bash
bash spikes/analog-a1-miller-ota/run.sh   # needs OSDI models compiled (see ../analog-a1-mos-ota); ngspice via nix
```

The loop/recipe/fan-out logic is CI-locked ngspice-free in `tests/test_analog_*`
(`test_phase_margin_recipe_matches_on_cc_knob` covers the new recipe); this demo is the live
proof.
