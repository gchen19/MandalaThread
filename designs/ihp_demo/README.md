# ihp_demo — multi-PDK breadth (roadmap P4b)

This is **not** a Tiny Tapeout target. It's a small synchronous block
(`src/ihp_counter.v`: an 8-bit counter with a registered compare output) used to
show the closed iterate loop hardening a design clean on a **third PDK**
(**IHP SG13G2**, the open 130nm BiCMOS process) through the *same* recipes and
config machinery that drive sky130 — no per-PDK code forks. SG13G2's strength is
analog/RF (spec §7, D-011); here it is the **digital** LibreLane flow that gets
validated.

## Run it

```bash
.venv/bin/mandalathread harden designs/ihp_demo/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel
```

(IHP SG13G2 must be installed under `--pdk-root`:
`ciel enable --pdk-family ihp-sg13g2 c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c`.)

## Proven live (2026-06-20)

`ihp_counter` hardens **clean** on SG13G2 — DRC 0, LVS clean, antenna 0, signoff
clean; 194 instances, 71% util — under LibreLane 3.0.4 + ciel PDK
`c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c`. The captured close
(`tests/fixtures/ihp_demo_metrics.json`) arms
`tests/test_pdk_validation.py`, which locks in that the close is clean signoff
**and** that `ihp-sg13g2` is `validated=True` — the two land together (D-010).

## What it demonstrates

The harness treats the PDK as **data**, not code (`mandalathread.pdk`):

| | sky130 | gf180mcu | ihp-sg13g2 |
|---|---|---|---|
| family | `sky130` | `gf180mcu` | `ihp-sg13g2` |
| std-cell lib | `sky130_fd_sc_hd` | `gf180mcu_fd_sc_mcu7t5v0` | `sg13g2_stdcell` |
| PDK validated (clean live close) | ✅ | ✅ | ✅ |
| recipe *recovery* tuning | ✅ | ◑ sky130-only | ◑ sky130-only |

The fix recipes (`FP_CORE_UTIL`, `CLOCK_PERIOD`, the resizer/diode passes) act on
OpenROAD/LibreLane flow variables that exist across PDKs, so the loop closes on IHP
unchanged. What is PDK-specific is whether the recipes' *numeric tuning* (the util
step, the +10% clock) has been proven there — only sky130 has, since gf180/ihp both
closed first-pass without any recovery recipe firing. So if a recipe *is* applied on
IHP, the loop records the caveat rather than silently trusting the sky130 number:

```
congestion_lower_util: validated on sky130, not ihp-sg13g2; the proposed
change is a starting point — re-tune/verify on this PDK.
```

Inspect the PDK profiles and warnings without running the flow:

```bash
.venv/bin/mandalathread pdk                       # list known PDK profiles
.venv/bin/mandalathread pdk ihp-sg13g2            # detail one
.venv/bin/mandalathread classify <RUN_dir>        # `pdk_warnings` in the output
```

## See also

- `designs/gf180_demo/` — the GF180MCU sibling demo (same machinery, D-009 fallback).
- `docs/multi-pdk-validation.md` — the live-validation runbook (Arc 2).
- `docs/decisions.md` D-010 (PDK-as-data + validation), D-011 (analog/RF posture).
