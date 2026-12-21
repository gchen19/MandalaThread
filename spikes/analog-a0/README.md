# Arc 4 / A0 — analog spike (ngspice → typed result)

**Status: ✅ A0 pipeline proven (2026-06-20).** This is the *throwaway spike* that opens
backlog **Arc 4** (analog / IHP SG13G2 BiCMOS) and is the concrete first step D-011 calls
for: *"wrap one headless ngspice run … ingest its output into a typed result"* before any
larger analog build. It is **not** a MandalaThread design and nothing here ships in the
package — when D-011 is ratified, the A1 build re-implements the parser as real
`src/mandalathread/analog/` modules.

## What it shows

MandalaThread's core discipline is **raw tool text → typed model → JSON** (`mandalathread.ingest`
for LibreLane). A0 proves that same discipline transfers to the analog SPICE flow:

```
ngspice -b rc_lowpass.spice  →  meas output  →  parse_measure.py  →  typed AnalogResult (JSON)
```

The circuit is a deliberately trivial, PDK-independent **RC low-pass** (fc ≈ 1 kHz) so the
spike exercises the *pipeline*, not device models. Captured result:

| measurement | value | expected | check |
|---|---|---|---|
| `gain_dc_db` | ~0.0 dB | 0 dB | ✅ |
| `f_3db` | 997.6 Hz | 1000 Hz (±5%) | ✅ |
| `gain_at_fc` | −3.01 dB | −3 dB | ✅ |

→ `clean: true` (see `result.json`). This mirrors the digital `signoff.clean` idea: a typed
pass/fail against a written spec is what "clean" means for an analog run.

## Run it

```bash
bash spikes/analog-a0/run.sh        # ngspice (via nix) → typed JSON on stdout
```

`tests/test_analog_a0_spike.py` locks the parser in **without ngspice** (feeds captured
output), so CI stays green on stock infra.

## Environment findings (the Arc 4 dependency check)

- **ngspice**: *not* in the LibreLane nix env nor on the host. Pulled ad-hoc via
  `nix shell nixpkgs#ngspice` (ngspice-45) — no sudo, reproducible-ish via the pinned
  nixpkgs registry. A1 should pin it properly (a devshell or flake input).
- **IHP SG13G2 ngspice models** ship in the installed ciel PDK
  (`~/.ciel/ihp-sg13g2/libs.tech/ngspice/models/`): corner libs for MOS (lv/hv), the SiGe
  **HBT** (`cornerHBT.lib` — IHP's RF differentiator), diodes, R, C, varicaps, ESD.
- **MOS models are PSP 103.6 (Verilog-A / OSDI)** → using a real IHP transistor needs an
  OpenVAF-compiled `.osdi` loaded via `.spiceinit`; that's an **A1** task. Diodes / R / C
  are plain `.model` cards (no OSDI), so a real-device A0.5 (e.g. an IHP diode I–V sweep)
  is a cheap next step if wanted before A1.

## Acceptance (A0, per D-011 / `docs/mixed-signal-analog-rf.md` §6)

- [x] One real ngspice sim ingested into a typed result.
- [ ] **ADR (D-011) ratified** Provisional → Accepted, spec §7 amended — a *maintainer
      decision*; this spike is the evidence it asked for. Recommendation: ratify, then start
      A1 (the analog sim-driven sizing loop) per the doc's phasing.

## Files

- `rc_lowpass.spice` — the throwaway testbench (AC analysis + `meas`).
- `parse_measure.py` — stdlib-only ngspice `meas` → typed `AnalogResult` (the A1 seed).
- `run.sh` — `nix shell nixpkgs#ngspice` → parser.
- `result.json` — captured typed output (evidence).

See `docs/decisions.md` D-011 and `docs/mixed-signal-analog-rf.md` (A0–A5 phasing).
