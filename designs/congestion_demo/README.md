# congestion_demo: recovering from a design that does not fit

Not a Tiny Tapeout target. `src/dotprod4.v` (four 8×8 multipliers, an adder tree and an
accumulator) is packed too tightly on purpose, so OpenROAD's placement stops. The iterate loop
diagnoses that, makes room and tries again.

## Run it

```bash
.venv/bin/mandalathread iterate designs/congestion_demo/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
```

## What happens

`config.yaml` starts at `FP_CORE_UTIL: 90`. Its die is sized from that number
(`FP_SIZING: relative`), so lowering it makes the die larger.

| Iteration | `FP_CORE_UTIL` | Result | Decision |
|---|---|---|---|
| 0 | 90 | stops at global placement: `GPL-0301`, 107 % utilization | `lower_core_util` → 68 |
| 1 | 68 | finishes; DRC, LVS, antenna, setup and hold are clean | accepted |

Run on 2026-12-22 with LibreLane 3.0.4 and sky130A; both iterations together took 3 min 25 s.
The new value comes from the areas that placement measured: at 68, the movable cells fill
about 80 % of the core that fixed cells leave free.
Before, the loop lowered it by 10 each time and needed a third run.

On a Tiny Tapeout tile or a wafer.space slot the die is fixed and this setting does nothing;
there the doctor suggests a larger tile or slot instead.
