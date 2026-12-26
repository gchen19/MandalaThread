# How MandalaThread works

## From a run directory to an answer

```
run directory ─► runstate   passed, failed checks, aborted, or never started
                 gates      each LibreLane check: pass, fail, warn, waived, not reported
                 evidence   error.log, the stopped step's own log, memory, utilization, and
                            through `reports` what the step before a checker wrote
                 targets    Tiny Tapeout, wafer.space or generic; what the author may change
                    │
                 settings   what the author changed, and SDC files that differ
                 rules      which change may fix it, and how we know
                    │
                 diagnose   text, Markdown, JSON, GitHub annotation
```

These eight modules use only the standard library, because the CI action runs them on a bare
Python. Everything else that needs to know whether a run is good (`classify`, the iterate
loop, the report card, the regression guard, the MCP tools) asks them.

### What LibreLane leaves behind

These facts are easy to get wrong, and earlier versions did:

- A step writes `state_out.json` only when it returns. A check that fails but lets the flow
  carry on (a *deferred* error) raises, so it has none either. A missing `state_out.json`
  alone is not an abort.
- `final/metrics.json` means the flow reached the end, not that it passed.
  Only `Flow complete.` in `flow.log`, with no step started after it, means that.
- `error.log` is incomplete. OpenROAD steps leave out the log tail, timing checks do not log
  at all, and a killed process writes nothing. It can also hold errors that a script caught
  (`PSM-0069`).
- Timing checks fail only at the corners their wildcards select. On sky130 that is `*tt*` for
  setup, every corner for hold, and none for slew and capacitance. A violation at another
  corner is reported as a warning. If the config narrowed the corners for setup or hold,
  what it then skips counts as waived.
- A resumed run (`--last-run --from`) keeps the directory of the step that failed before. Only
  the last attempt at a step counts.

- A path that is not there has a slack of 1e39 or infinity, and `timing__setup__wns` is then 0.
  Registers without a clock count nowhere: only `checks.rpt` of the signoff timing step has them.
- LibreLane checks the config before it makes a run directory. After a rejected config the newest
  run is an old one. File times do not show that, because a checkout renews them, so the values in
  the config are compared with `resolved.json`.
- Signoff timing uses `PNR_SDC_FILE` if `SIGNOFF_SDC_FILE` is not set.
- A 0 in `GRT_LAYER_ADJUSTMENTS` means the value of `GRT_ADJUSTMENT`, not "no adjustment".

### The author's own settings come first

`settings.py` lists the settings that can cause a failure by themselves, with LibreLane's default
and the direction that does harm. A rule asks `ctx.changed(topic)` and puts such a setting before
any change to the design. Some limits keep this from becoming a guess:

- Only a key that the config file names counts. PDKs and newer versions have other defaults.
- A timing setting is blamed only if it explains at least half of the miss.
- What a shuttle's own template sets is not the author's, and a small core inside a pad ring is
  no mistake.

A fix whose name starts with `check_setting_` switches `auto` off for all fixes of that run: the
value may be deliberate, so the loop asks. `tests/test_settings.py` compares the table with a
LibreLane checkout.

### Fixed-size dies

On Tiny Tapeout and wafer.space the die is fixed (`FP_SIZING: absolute`). LibreLane then
ignores `FP_CORE_UTIL`, and `DIE_AREA` is not the author's to change. More area means a larger
tile or slot, so that is what the rules suggest there.

## Adding a rule

Rules live in `src/mandalathread/rules.py`, one function per cause:

```python
@for_code("GPL-0120")
def _macro_too_big(ctx, err):
    return [Fix("macro_larger_than_core", "Enlarge the die or use a smaller macro.",
                "A macro does not fit inside the core.", INSPECT, evidence=OBSERVED)]
```

1. Match an exact error code (`for_code`), a check (`for_check`) or a step (`for_step`).
2. Return nothing unless the change can act on this target. Check the resolved config first.
3. Give the honest evidence level, and a source link when there is one.
4. Set `auto=True` only if the iterate loop may apply it unasked. Never do that for a change
   to what the chip does, such as the clock.
5. Never propose a waiver. A test enforces this.
6. Add a test in `tests/test_diagnose.py`, on a captured run if you can.

## Other modules

| Module | Role |
|---|---|
| `preflight` | Checks a Tiny Tapeout project before hardening |
| `netlist*` | Yosys JSON or a gate-level netlist to a model of blocks, clocks and resets |
| `views*`, `render*` | That model and the timing path as text, HTML, SVG, Mermaid, DOT |
| `handoff` | Load script and call list for OpenROAD-MCP |
| `flow`, `jobs`, `iterate`, `optimize` | Run LibreLane: once, in the background, in a loop, as a sweep |
| `ingest`, `models` | `metrics.json` as typed objects |
| `patterns`, `guard`, `judgment`, `history` | The iterate loop's routing, regression check, escalation and record |
| `report` | Markdown report cards |
| `lintwarn`, `cdc`, `lec`, `verify` | Pre-hardening checks |
| `pdk`, `ttsubmit` | PDK profiles, Tiny Tapeout submission bundle |
| `mcp_server`, `cli` | The two front ends |

## Tests

`pytest` needs no EDA tools. `tests/fixtures/runs/` holds trimmed captures of four real
hardens, one per outcome. `tests/fixtures/reports/` holds pieces of
reports from the fault-injection runs. To check the gate and settings tables against a LibreLane
checkout, set
`LIBRELANE_REPO` to it.
