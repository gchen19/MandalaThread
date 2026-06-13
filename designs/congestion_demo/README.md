# congestion_demo — exercising the `congestion_lower_util` recipe live

This is **not** a Tiny Tapeout target. It is a deliberately routing-dense design
(`src/dotprod4.v`: four parallel 8×8 multipliers → adder tree → accumulator,
registered I/O) used to drive the closed iterate loop's congestion recipe on a
real, congestion-prone design — NEXT.md action #3.

## Run it

```bash
.venv/bin/tapewright iterate designs/congestion_demo/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 6
```

## What the live run shows (2026-06-13, LibreLane 3.0.4 / SKY130A)

Starting at `FP_CORE_UTIL: 70`, the loop engaged `congestion_lower_util` and
stepped utilisation down on each pass:

| Iter | Achieved util | DRC | wns (ns) | Decision |
|---|---|---|---|---|
| 0 | 87.8% | 0 | −5.26 | `congestion_lower_util` → FP_CORE_UTIL 70→65 |
| 1 | 81.6% | 0 | −4.77 | `congestion_lower_util` → FP_CORE_UTIL 65→60 |
| 2 | 75.3% | 0 | −4.50 | **escalate** (large setup gap → judgment) |

The congestion heuristic (util ≥ 80%) fired and the recipe relaxed utilisation
twice (87.8% → 81.6% → 75.3%) before the remaining **large setup gap** — this MAC
is too deep for the 10 ns clock — was correctly handed to judgment (relaxing the
clock is a PPA tradeoff, `auto=False`). This is the expected "improves but doesn't
fully close" behaviour noted in NEXT.md: the recipe does its job; the residual
issue is a deliberate human/LLM decision.

## Why a *fully*-closing live congestion→clean demo is finicky

Two flow realities, both confirmed here, make a live `converged=True` purely from
congestion hard to stage on a small design:

1. **`classify()` short-circuits to CLEAN.** It returns CLEAN as soon as signoff
   is clean **and** setup is met — *before* it ever looks at utilisation. So high
   utilisation **alone** (clean DRC, met setup) is already CLEAN; the congestion
   recipe only engages as a *secondary* remediation alongside a routing-DRC or
   timing fault. See `src/tapewright/patterns.py::classify`.
2. **The placeable-but-DRC-dirty window is thin.** Achieved util ≈ 1.19 × the
   `FP_CORE_UTIL` target for this design, and OpenROAD aborts before emitting
   ingestible routing DRCs at high util:
   - target 90 → 106% achieved → global-placement abort (`GPL-0301`)
   - target 80 → 95% achieved → detailed-placement abort (`DPL-0036`)
   - target 70 → 88% achieved → places & **routes clean** (DRC 0)
   The router simply copes at every util that placement survives, so `drc > 0`
   never appears in the legal range for this design.

Because the *deterministic* convergence (DRCs present → lower util → clean) is the
behaviour worth guaranteeing, it is locked in as a unit test —
`tests/test_iterate.py::test_congestion_loop_converges_by_lowering_util` — exactly
as the antenna→clean path is. The live run above demonstrates the recipe engaging
on real silicon-flow output.
