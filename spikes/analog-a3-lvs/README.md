# Arc 4 / A3 — mixed-signal LVS (typed Netgen, live)

**Status: ✅ mixed-signal LVS oracle proven (2026-06-21).** The mixed-signal half of the
A-track (D-011 / `docs/mixed-signal-analog-rf.md` §5a): run **Netgen** LVS over a netlist
that mixes digital standard cells and an analog macro, and ingest its report into a typed
`LvsResult`. "Clean" = the layout-extracted and schematic netlists match uniquely.

## What it shows

`mandalathread.analog.lvs` reuses the harness's raw-text→typed-model discipline for a *non-sim*
signoff: `NetgenLvsRunner` runs `netgen -batch lvs` (wrapped in `nix-shell`, since Netgen
ships in the LibreLane env) and `parse_netgen` ingests the report. The demo block
(`mixed_signal.spice`, top `msblock`) is a two-inverter digital buffer **plus a 5T OTA
macro** sharing supplies — genuinely digital + analog. Captured (`result.json`):

| case | matched | devices | nets | net mismatches |
|---|---|---|---|---|
| schematic vs (correct) layout | ✅ True | 3 / 3 | 8 / 8 | 0 |
| schematic vs bugged extraction | ❌ False | 7 / 7 | 10 / 10 | 4 |

The bug (`mixed_signal_bug.spice`) mis-wires the OTA's mirror device `M4` (gate `n1` → `out`),
breaking the current mirror; Netgen catches it as net mismatches and `clean` flips to False —
the LVS oracle behaving correctly on both a clean and a broken extraction.

## Run it

```bash
bash spikes/analog-a3-lvs/run.sh   # needs the LibreLane checkout (Netgen); set LIBRELANE_REPO if not ~/librelane
```

The parser + runner are CI-locked **Netgen-free** in `tests/test_analog_lvs.py` (captured
reports + a stubbed runner); this demo is the live proof.

## Files

- `mixed_signal.spice` — the digital-buffer + OTA-macro block (schematic/source).
- `mixed_signal_bug.spice` — same block with an injected extraction bug (mirror miswire).
- `run_lvs.py` — runs Netgen LVS clean (vs a copy) + bugged, prints typed `LvsResult`s.
- `result.json` — captured typed results (evidence).

See `src/mandalathread/analog/lvs.py` and `docs/decisions.md` D-011.
