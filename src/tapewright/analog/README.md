# `tapewright.analog` — analog/mixed-signal assist (A-track, D-011)

The opt-in analog extension (ADR **D-011**, Accepted 2026-06-21; assessment
`docs/mixed-signal-analog-rf.md`). It applies TapeWright's **structured-data + closed-loop
+ judgment** discipline to open **SPICE** simulation — the analog analogue of the digital
LibreLane quartet (`models`/`ingest`/`flow`/`patterns`).

**Boundary (D-011):** assist-only. TapeWright never auto-lays-out or auto-closes analog.
Layout automation (A4) and RF/EM (A5) stay sandboxed research and are *not* in this package.

## What's here (A1 scaffold)

| module | role | digital analogue |
|---|---|---|
| `models.py` | typed `AnalogSpec` (targets) + `AnalogResult` (measurements, `clean` oracle, `worst_case` across corners) | `models.RunMetrics`/`Signoff` |
| `ingest.py` | ngspice `meas`/`print` output → typed result | `ingest` |
| `flow.py` | `SpiceRunner` — headless ngspice → typed result | `flow.LibreLaneRunner` |
| `sizing.py` | `SizingRecipe` (detect→propose) + per-PDK caveat hook + a worked gain recipe | `patterns.FixRecipe` |

```python
from tapewright.analog.flow import SpiceRunner
from tapewright.analog.models import AnalogSpec, MetricSpec, Direction

spec = AnalogSpec("miller_ota", {
    "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
    "power_w": MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W"),
})
result = SpiceRunner("ota_tb.spice", spec=spec, pdk="ihp-sg13g2", analysis="ac").run(corner="tt")
print(result.clean, result.failures)   # spec-driven analog signoff
```

ngspice is pulled ad-hoc via `nix shell nixpkgs#ngspice` (it's absent from the LibreLane
env/host); set `use_nix=False` when it's already on PATH.

## What's next (A1, not yet built)

- **The closed sizing loop:** apply a `SizingRecipe` proposal → re-sim → re-evaluate, with
  `guard` (no-regression) + `judgment` (escalate non-auto proposals) + a Pareto `optimize`
  frontier — mirroring `iterate`/`optimize` on the digital side.
- **Corner + Monte-Carlo fan-out** feeding `models.worst_case` (the across-corner oracle).
- **Real IHP devices:** the SiGe **HBT** is plain-includable; IHP **MOS is PSP-103/OSDI**,
  so a real transistor needs an OpenVAF-compiled `.osdi` loaded via `.spiceinit`.
- **A Miller-OTA reference design** sized to a written spec across corners (the A1 acceptance
  in `docs/mixed-signal-analog-rf.md` §6).
- Validate sizing tuning on a process → add it to a recipe's `validated_pdks` (until then
  every proposal carries a caveat — see `sizing.recipe_caveat`).

CI-locked by `tests/test_analog_{models,ingest,flow,sizing}.py` (all ngspice-free). The A0
spike that proved the pipeline lives at `spikes/analog-a0/`.
