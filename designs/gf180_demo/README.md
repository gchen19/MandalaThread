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
| fixes tried on it | ✅ | none yet | none yet |

The fixes set flow variables that exist on every PDK. Whether their numbers suit GF180 is
unknown: this design passed on its first run, so no fix has been tried on this PDK. If the
loop applies one that was measured on sky130 only, it says so:

```
lower_core_util: measured on sky130, not on gf180mcu; treat the numbers as a
starting point and check the result.
```

Inspect the PDK profiles and warnings without running the flow:

```bash
.venv/bin/mandalathread pdk                       # list known PDK profiles
.venv/bin/mandalathread pdk gf180mcuD             # detail one
.venv/bin/mandalathread classify <RUN_dir>        # `pdk_warnings` in the output
```

## How the pieces fit

- `mandalathread.pdk`: which `PDK` values belong to a family, its standard-cell library and
  its Tiny Tapeout template.
- `mandalathread.patterns`: `recipe_pdk_warning` says when a fix was measured on another PDK.
- `mandalathread.iterate`: records that caveat when it applies such a fix.
- `mandalathread.ttsubmit`: `tt-submit --pdk` starts from the official template for the PDK.

`tt_um_tapewright_pwm` remains the proven sky130 path (D-009); this demo widens the
loop's reach to the fallback PDK so a future GF180 shuttle is a config change, not a
rewrite.
