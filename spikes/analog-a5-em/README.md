# Arc 4 / A5 — RF / EM assist (openEMS → typed S-parameters, live)

**Status: ✅ EM → Touchstone → typed-ingest pipeline proven (2026-06-21).** The RF half of
the A-track (D-011 / `docs/mixed-signal-analog-rf.md` §5d): drive one **openEMS** FDTD field
solve of a passive, emit **Touchstone** S-parameters, and ingest them into a typed
`RFResult` — the frequency-domain analogue of the ngspice `flow`→`ingest`→`models` path, with
RF figures of merit signed off through the **same** `AnalogSpec` oracle as the analog sizing
loop.

**Boundary (D-011): research-only, sandboxed, best-effort.** This is an opt-in RF *assist* —
MandalaThread never auto-synthesises or auto-closes RF. The EM number is believed only via the
typed spec signoff, never auto-trusted; one geometry passing is not a general guarantee.

## What it shows

`mandalathread.analog.rf` reuses the harness's raw-text→typed-model discipline for an **EM**
signoff:

- `EmRunner` runs one openEMS FDTD solve headlessly (openEMS + Octave pulled ad-hoc from
  nixpkgs — the nixpkgs `openems` package ships the FDTD engine + its **Octave** interface
  `AddMSLPort`/`calcPort`, not Python bindings, so the geometry driver is `msl_ihp.m`).
- `parse_touchstone` ingests the emitted `.s2p` into a typed `Network` (S-matrix, Z₀, freq
  axis), and `two_port_metrics` / `inductor_metrics` derive RF FoMs (insertion / return loss;
  L / Q / self-resonant frequency for a one-port passive).
- An `RFResult` carries those as `AnalogMeasurement`s, so an RF spec ("S21 ≥ −2 dB", "S11 ≤
  −10 dB") signs off through the identical `AnalogSpec`/`MetricSpec.satisfied_by` contract the
  analog sizing loop uses — one signoff oracle for time- and frequency-domain alike.

### The toy passive

A **microstrip transmission line on SiO₂** (εr = 4.1, the IHP SG13G2 back-end dielectric),
strip width tuned for ≈50 Ω. A short matched line is the right *plumbing* check: it solves fast,
is a clean 2-port (→ a natural `.s2p`), and its extracted Z₀ / S-parameters are independently
sanity-checkable, so a broken toolchain is obvious without trusting the tool. Captured results
in `result.json`; signed off against `s21_db ≥ −2 dB`, `s11_db ≤ −10 dB` at 10 GHz.

> The lateral dimensions follow the proven openEMS `MSL_Losses` example so the first FDTD meshes
> reliably; the *dielectric* is the IHP-relevant SiO₂. Validating against the true IHP TopMetal2
> µm-scale stackup (from the PDK techfile) is the follow-on **if** the broader RF track goes
> "in" — exactly the D-010 `validated_pdks` honesty the sizing recipes already carry.

## Run it

```bash
bash spikes/analog-a5-em/run.sh   # pulls openEMS + Octave from nixpkgs; FDTD takes a few minutes
```

## Files

- `msl_ihp.m` — openEMS/Octave geometry + FDTD + `calcPort` → writes `result.s2p`.
- `run_em.py` — drives the solve via `EmRunner`, ingests the Touchstone, signs off, writes JSON.
- `run.sh` — resolves the openEMS + CSXCAD Octave interface paths and runs the spike.
- `result.s2p` — the EM-produced Touchstone (evidence).
- `result.json` — the captured typed `RFResult` (evidence).

The parser, FoM derivations, and the `RFResult` oracle are CI-locked **scikit-rf-free and
openEMS-free** in `tests/test_analog_rf.py` (captured `.s1p`/`.s2p` fixtures generated from
known analytic networks); this demo is the live EM proof.

See `src/mandalathread/analog/rf.py` and `docs/decisions.md` D-011 (and the A4/A5 scope in
`docs/arc4-a4-a5-research-scope.md`).
