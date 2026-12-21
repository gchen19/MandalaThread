# congestion_demo — placement-overflow recovery (roadmap P1b)

This is **not** a Tiny Tapeout target. It's a deliberately routing-dense design
(`src/dotprod4.v`: four parallel 8×8 multipliers → adder tree → accumulator,
registered I/O) used to exercise the closed iterate loop's **flow-error recovery**:
when the floorplan is packed too tight, OpenROAD placement *hard-aborts* (it produces
no metrics), and the loop now classifies that abort and relaxes utilisation until the
design fits — rather than giving up.

## Run it

```bash
.venv/bin/mandalathread iterate designs/congestion_demo/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
```

## What it demonstrates

`config.yaml` starts at `FP_CORE_UTIL: 90`, which **overflows the core** for this dense
array. The loop recovers via the `placement_overflow_relax_util` recipe (lower
`FP_CORE_UTIL` by 10, then retry):

| Iter | FP_CORE_UTIL | Flow result | Loop decision |
|---|---|---|---|
| 0 | 90 | abort — `GPL-0301` (global placement, achieved util > 100%) | `placement_overflow_relax_util` → 80 |
| 1 | 80 | abort — `DPL-0036` (detailed placement) | `placement_overflow_relax_util` → 70 |
| 2 | 70 | places (~83% achieved util), routes, meets the 20 ns clock | **accepted — CLEAN** |

(Abort codes and the util ceilings are the ones observed on this machine, 2026-06-13,
LibreLane 3.0.4 / SKY130A; achieved placement util runs ≈ 1.19× the `FP_CORE_UTIL`
target, and OpenROAD aborts once it reaches 100%.)

Before P1b, iteration 0's abort collapsed to a generic `FLOW_ERROR` with empty metrics
and the loop **stopped**. Now `flow.classify_flow_error` parses the run's `error.log`
into a typed `FlowErrorKind.PLACEMENT_OVERFLOW`, and `iterate` applies the recovery
recipe and retries.

## How the pieces fit

- `mandalathread.models.FlowError` / `FlowErrorKind` — the abort taxonomy.
- `mandalathread.flow.classify_flow_error` — parses `error.log` (+ stderr tail) → `FlowError`.
- `mandalathread.patterns.FLOW_ERROR_RECIPES` / `match_flow_error_recipe` — maps recoverable
  kinds to a config fix (`placement_overflow` / `route_congestion` → lower `FP_CORE_UTIL`;
  `oom` / `tool_crash` / `unknown` → no recipe, escalate).
- `mandalathread.iterate` — applies the recipe to the live config and retries on a recoverable
  abort; escalates otherwise.

The recovery + escalation behaviour is locked in deterministically by unit tests
(`tests/test_iterate.py::test_flow_error_*`, `tests/test_flow.py::test_classify_flow_error_*`,
`tests/test_patterns.py`). It complements the in-signoff congestion recipe
(`congestion_lower_util`), which handles routing DRCs on runs that *do* complete
(`tests/test_iterate.py::test_congestion_loop_converges_by_lowering_util`).
