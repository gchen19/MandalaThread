# gf180_demo — multi-PDK breadth (roadmap P4b)

This is **not** a Tiny Tapeout target. It's a small synchronous block
(`src/gf180_counter.v`: an 8-bit counter with a registered compare output) used to
show the closed iterate loop hardening a design clean on a **second PDK**
(**GF180MCU**, the D-009 fallback) through the *same* recipes and config machinery
that drive sky130 — no per-PDK code forks.

## Run it

```bash
.venv/bin/mandalathread iterate designs/gf180_demo/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
```

(GF180MCU must be installed under `--pdk-root`. Live LibreLane runs are
flaky/sandbox-only on the dev box — see memory `tt-gate-local-runner` — so the
loop's PDK-agnostic behaviour is locked in deterministically by
`tests/test_iterate.py::test_second_pdk_converges_through_same_loop`.)

## What it demonstrates

The harness treats the PDK as **data**, not code (`mandalathread.pdk`):

| | sky130 | gf180mcu | ihp-sg13g2 |
|---|---|---|---|
| family | `sky130` | `gf180mcu` | `ihp-sg13g2` |
| std-cell lib | `sky130_fd_sc_hd` | `gf180mcu_fd_sc_mcu7t5v0` | `sg13g2_stdcell` |
| PDK validated (clean live close) | ✅ | ✅ | ✅ |
| recipe *recovery* tuning | ✅ | ◑ sky130-only | ◑ sky130-only |

The fix recipes (`FP_CORE_UTIL`, `CLOCK_PERIOD`, the resizer/diode passes) act on
OpenROAD/LibreLane flow variables that exist across PDKs, so the loop closes on
GF180 unchanged. What is PDK-specific is whether the recipes' *numeric tuning* (the
util step, the +10% clock) has been proven there — only sky130 has, so on GF180 the
loop applies the fix **and records the caveat**:

```
congestion_lower_util: validated on sky130, not gf180mcu; the proposed
change is a starting point — re-tune/verify on this PDK.
```

Inspect the PDK profiles and warnings without running the flow:

```bash
.venv/bin/mandalathread pdk                       # list known PDK profiles
.venv/bin/mandalathread pdk gf180mcuD             # detail one
.venv/bin/mandalathread classify <RUN_dir>        # `pdk_warnings` in the output
```

## How the pieces fit

- `mandalathread.pdk` — `PdkProfile` registry: which LibreLane `PDK` values map to a
  family, the std-cell library, the gate-level cell models (for `tt-submit`'s
  cocotb `gl_test` Makefile), and a `validated` flag.
- `mandalathread.patterns` — recipes carry `validated_pdks`; `recipe_pdk_warning` /
  `pdk_recipe_warnings` surface (never block) recipes applied off their proven PDK.
- `mandalathread.iterate` — records the caveat in the trajectory when it applies a
  recipe on an unvalidated PDK.
- `mandalathread.ttsubmit` — `tt-submit --pdk` emits the right gate-level cell models
  per PDK (sky130/gf180/ihp), warning when they're best-effort.

`tt_um_tapewright_pwm` remains the proven sky130 path (D-009); this demo widens the
loop's reach to the fallback PDK so a future GF180 shuttle is a config change, not a
rewrite.
