# `mandalathread.analog` — analog/mixed-signal assist (A-track, D-011)

The opt-in analog extension (ADR **D-011**, Accepted 2026-06-21; assessment
`docs/mixed-signal-analog-rf.md`). It applies MandalaThread's **structured-data + closed-loop
+ judgment** discipline to open **SPICE** simulation — the analog analogue of the digital
LibreLane quartet (`models`/`ingest`/`flow`/`patterns`).

**Boundary (D-011):** assist-only. MandalaThread never auto-lays-out or auto-closes analog.
Layout automation (A4) and RF/EM (A5) stay sandboxed research and are *not* in this package.

## What's here (A1 scaffold)

| module | role | digital analogue |
|---|---|---|
| `models.py` | typed `AnalogSpec` (targets) + `AnalogResult` (measurements, `clean` oracle, `worst_case` across corners) | `models.RunMetrics`/`Signoff` |
| `ingest.py` | ngspice `meas`/`print` output → typed result | `ingest` |
| `flow.py` | `SpiceRunner` — headless ngspice → typed result | `flow.LibreLaneRunner` |
| `sizing.py` | `SizingRecipe` (detect→propose) + per-PDK caveat hook + a worked gain recipe | `patterns.FixRecipe` |
| `loop.py` | `size_analog` — the closed sizing loop (apply→re-sim→guard→repeat) + `spec_regressions` guard | `iterate.iterate` |
| `corners.py` | corner/MC fan-out → direction-aware `worst_case_result`; `make_corner_run_fn` wraps it into a loop `run_fn` (worst-corner signoff) | worst-PVT-corner signoff |

```python
from mandalathread.analog.flow import SpiceRunner
from mandalathread.analog.models import AnalogSpec, MetricSpec, Direction

spec = AnalogSpec("miller_ota", {
    "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
    "power_w": MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W"),
})
result = SpiceRunner("ota_tb.spice", spec=spec, pdk="ihp-sg13g2", analysis="ac").run(corner="tt")
print(result.clean, result.failures)   # spec-driven analog signoff
```

ngspice is pulled ad-hoc via `nix shell nixpkgs#ngspice` (it's absent from the LibreLane
env/host); set `use_nix=False` when it's already on PATH.

## What's next (A1)

- ✅ **The closed sizing loop** (`loop.size_analog`) — apply a `SizingRecipe` proposal →
  re-sim → regression-guard → repeat to spec/budget, with a `judge` hook for non-recipe
  cases. Proven live in `spikes/analog-a1-ota/` (a behavioral OTA driven 29.5→40.1 dB).
- ✅ **Corner + Monte-Carlo fan-out** (`corners.py`) — `make_corner_run_fn` fans a design
  across corners/samples and merges to a direction-aware `worst_case_result`, so
  `size_analog` sizes the *worst* corner to spec. Proven live in `spikes/analog-a1-ota/`
  (`size_ota_corners.py`: ss/tt/ff, worst-case gain 26→40.5 dB).
- ✅ **A real IHP-device sizing close, across corners** — `spikes/analog-a1-hbt/` sizes a SiGe
  **HBT** CE amp (real `npn13G2`, VBIC — no OpenVAF) to a ≥28 dB gain spec across
  hbt_wcs/typ/bcs (worst-corner gain 17.5→28.35 dB via `boost_device_size`). The `nx`
  (emitter-finger) sizing recipe joins `w_input`.
- ✅ **A real MOS sizing close** — `spikes/analog-a1-mos-ota/` sizes a real PSP-103 **5T OTA**
  (`sg13_lv_nmos`/`pmos`, via **OpenVAF-compiled OSDI**) by channel length `l_dev` across
  mos_ss/tt/ff (worst-corner gain 25.3→28.3 dB via `lengthen_for_gain`).
- ✅ **A two-stage Miller OTA, phase-margin compensated** — `spikes/analog-a1-miller-ota/`
  tunes the Miller cap `c_c` to PM ≥ 60° across mos_ss/tt/ff (worst-corner PM 29→63° via
  `compensate_phase_margin`, gain held ≥ 40 dB) — open-loop AC via a DC-feedback testbench.
  Adds a non-gain (stability) spec + the `c_c` recipe; the recipe detector is now metric-generic.
- ✅ **A Pareto `optimize` frontier** (`optimize.py`, mirrors `mandalathread.optimize`) — sweep
  device params, keep spec-clean points, report the non-dominated frontier + best per
  objective. Proven live in `spikes/analog-a1-miller-ota/optimize_miller.py`: the UGBW-vs-PM
  trade curve (Cc 2→16 pF, 19.4→2.7 MHz vs 47→68°).
- Validate sizing tuning on a process → add it to a recipe's `validated_pdks` (until then
  every proposal carries a caveat — see `sizing.recipe_caveat`).

The A1 module set is the full analog mirror of the digital flow: `models` / `ingest` /
`flow` / `sizing` / `loop` / `corners` / `optimize`.

**A3 — mixed-signal LVS** (`lvs.py`): `NetgenLvsRunner` + `parse_netgen` run Netgen LVS over
a digital + analog-macro netlist and ingest the report into a typed `LvsResult` (the
match-uniquely oracle). Proven live in `spikes/analog-a3-lvs/` (a digital buffer + 5T OTA
macro: clean match vs an injected mirror-miswire mismatch).

**A5 — RF / EM assist** (`rf.py`, research-only, sandboxed per D-011): the frequency-domain
mirror of `flow`→`ingest`→`models`. `EmRunner` drives one **openEMS** FDTD solve headlessly
(via its Octave interface, pulled from nixpkgs), `parse_touchstone` ingests the emitted
`.sNp` into a typed `Network` (S-matrix / Z₀ / freq axis), and `two_port_metrics` /
`inductor_metrics` derive RF FoMs (insertion·return loss; L·Q·SRF). An `RFResult` signs those
off through the **same** `AnalogSpec` oracle as the sizing loop. Proven live in
`spikes/analog-a5-em/` (a SiO₂ microstrip line: S11 −33.9 dB, S21 −0.024 dB at 10 GHz →
`clean`). CI-locked **scikit-rf-free / openEMS-free** in `tests/test_analog_rf.py`. **A4**
(analog auto-layout) remains sandboxed research (see `docs/arc4-a4-a5-research-scope.md`).

CI-locked by `tests/test_analog_{models,ingest,flow,sizing}.py` (all ngspice-free). The A0
spike that proved the pipeline lives at `spikes/analog-a0/`.
