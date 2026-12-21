# Arc 4 / A1 — analog sizing-loop demo (live)

**Status: ✅ loop proven end-to-end against real ngspice (2026-06-21).** This demo ties the
A1 pieces together — a templated netlist → `SpiceRunner` → typed `AnalogResult` →
`size_analog` closed loop with the `boost_input_pair_gain` recipe — and drives a design to a
gain spec through repeated *real* ngspice simulations. It's the loop analogue of the A0 spike
(which proved the ingest *pipeline*); A0 used an ideal RC, A1 uses a behavioral OTA.

## What it shows

`size_analog` (`src/mandalathread/analog/loop.py`) closes the analog loop the way `iterate`
closes the digital one:

```
run sim → typed AnalogResult → spec clean?  → if not, apply a sizing recipe's
conservative proposal → re-sim → guard against regression → repeat to spec / budget
```

Captured trajectory (`result.json`) — the loop widening the input pair (×1.5/step) until the
≥40 dB gain target is met:

| step | w_input | gain_db | decision |
|---|---|---|---|
| 0 | 1.000 | 29.54 | `boost_input_pair_gain (advisory)` |
| 1 | 1.500 | 33.06 | `boost_input_pair_gain (advisory)` |
| 2 | 2.250 | 36.59 | `boost_input_pair_gain (advisory)` |
| 3 | 3.375 | 40.11 | **accepted** (clean) |

Every advisory move records the unproven-tuning caveat (D-010/D-011 honesty):
*"boost_input_pair_gain: sizing tuning validated on no PDK yet, not ihp-sg13g2 — re-simulate
and verify on this process."* The result is a **proposal**; a human owns the analog sign-off.

## Corner fan-out (`size_ota_corners.py`)

`size_ota_corners.py` sizes the same OTA **across ss/tt/ff** at once: each step runs three
real ngspice sims and signs off on the *worst* one (`make_corner_run_fn` + `worst_case_result`).
The slow (ss) corner gates convergence, so the loop sizes further than the single-corner run:

| step | w_input | worst-case gain | decision |
|---|---|---|---|
| 0 | 1.000 | 26.44 | `boost_input_pair_gain (advisory)` |
| 1 | 1.500 | 29.97 | `boost_input_pair_gain (advisory)` |
| 2 | 2.250 | 33.49 | `boost_input_pair_gain (advisory)` |
| 3 | 3.375 | 37.01 | `boost_input_pair_gain (advisory)` |
| 4 | 5.062 | 40.53 | **accepted** |

→ final `w_input` 5.06 (vs 3.375 for tt-only) — the across-corner oracle in action
(`result_corners.json`). Corners are behavioural here (a per-corner transconductance factor);
real PVT corners select the IHP `.lib` sections once PSP-103/OSDI is wired. **Monte-Carlo is
the same fan-out** with sample labels instead of corner names.

## Run it

```bash
bash spikes/analog-a1-ota/run.sh                  # single-corner sizing
python3 spikes/analog-a1-ota/size_ota_corners.py  # ss/tt/ff fan-out (worst-case signoff)
```

The loop + fan-out logic is CI-locked ngspice-free in `tests/test_analog_loop.py` and
`tests/test_analog_corners.py` (stub `run_fn`s); these demos are the live end-to-end proof.

## Behavioral stand-in — and the real-device next step

`ota_behavioral.spice.tmpl` models the OTA as `Gm` into an `R‖C` load (DC gain = Gm·Rout),
with the sizing knob `w_input` mapped to `Gm = GM0·w_input`. It is **not** a transistor
netlist. The real A1 target is an IHP **Miller OTA** with PSP-103 MOS devices across PVT
corners + Monte-Carlo, feeding `models.worst_case`. That needs the IHP MOS models loaded via
**OSDI** (OpenVAF-compiled Verilog-A) through the PDK's `.spiceinit` — the open task called
out in `src/mandalathread/analog/README.md` and `docs/mixed-signal-analog-rf.md` §6. The SiGe
**HBT** is plain-includable (no OSDI), so an HBT-based stage is an alternative real-device
entry point.
