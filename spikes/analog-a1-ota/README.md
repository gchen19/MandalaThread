# Arc 4 / A1 — analog sizing-loop demo (live)

**Status: ✅ loop proven end-to-end against real ngspice (2026-06-21).** This demo ties the
A1 pieces together — a templated netlist → `SpiceRunner` → typed `AnalogResult` →
`size_analog` closed loop with the `boost_input_pair_gain` recipe — and drives a design to a
gain spec through repeated *real* ngspice simulations. It's the loop analogue of the A0 spike
(which proved the ingest *pipeline*); A0 used an ideal RC, A1 uses a behavioral OTA.

## What it shows

`size_analog` (`src/tapewright/analog/loop.py`) closes the analog loop the way `iterate`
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

## Run it

```bash
bash spikes/analog-a1-ota/run.sh     # pulls ngspice via nix; prints the SizingRun trajectory
```

The loop logic itself is CI-locked ngspice-free in `tests/test_analog_loop.py` (stub
`run_fn`); this demo is the live end-to-end proof.

## Behavioral stand-in — and the real-device next step

`ota_behavioral.spice.tmpl` models the OTA as `Gm` into an `R‖C` load (DC gain = Gm·Rout),
with the sizing knob `w_input` mapped to `Gm = GM0·w_input`. It is **not** a transistor
netlist. The real A1 target is an IHP **Miller OTA** with PSP-103 MOS devices across PVT
corners + Monte-Carlo, feeding `models.worst_case`. That needs the IHP MOS models loaded via
**OSDI** (OpenVAF-compiled Verilog-A) through the PDK's `.spiceinit` — the open task called
out in `src/tapewright/analog/README.md` and `docs/mixed-signal-analog-rf.md` §6. The SiGe
**HBT** is plain-includable (no OSDI), so an HBT-based stage is an alternative real-device
entry point.
