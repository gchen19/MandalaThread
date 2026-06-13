# Tiny Tapeout submission gate (tt-gds-action)

This wires the **real Tiny Tapeout acceptance gate** for `tt_um_tapewright_pwm`.
A Tiny Tapeout project is its own repo created from the official template, so this
folder holds the pieces to drop in — TapeWright's monorepo root can't itself be a
TT project (its `.github/workflows/ci.yml` runs the *harness* test suite instead).

## What the gate does (`gds.yaml`)

`TinyTapeout/tt-gds-action@ttsky26c` (PDK `sky130A`) runs, in CI and for free
without submitting to a shuttle:

| Job | Check |
|---|---|
| `gds` | harden RTL → GDS via LibreLane, **DRC + LVS** |
| `precheck` | Tiny Tapeout design-rule / pinout precheck |
| `gl_test` | **gate-level** cocotb simulation of the hardened netlist |
| `viewer` | publishes a GDS viewer / datasheet |

A green run is the spec §6 / D-004 acceptance oracle — the same checks a real
shuttle uses. `@ttsky26c` targets shuttle **TTSKY26c** (SkyWater SKY130 via
ChipFoundry; submission deadline **~2026-09-07** — re-confirm on tinytapeout.com).

## How to submit

1. Create a repo from the template **`TinyTapeout/ttsky-verilog-template`**
   (provides the `tt` submodule = `tt-support-tools`, and `.github/workflows/`).
2. Copy this design in:
   - `src/tt_um_tapewright_pwm.v`  (from `../src/`)
   - `info.yaml`                   (from `../info.yaml`)
   - `docs/info.md`               (from `../docs/info.md`)
   - `test/`                       (adapt — see note below)
3. Replace the template's `.github/workflows/gds.yaml` with **this folder's
   `gds.yaml`** (already pinned to `@ttsky26c` / `sky130A`).
4. Push. The four jobs above run automatically.
5. When green, commit the design in the Tiny Tapeout web app for the shuttle.

## Remaining adaptation

- **`gl_test`** expects a Tiny-Tapeout-style gate-level testbench (`tb.v` + a
  `test.py` driving the `tt_um_*` wrapper through the TT harness). The local
  `../test/test_pwm.py` is an RTL-level cocotb test (passes — see the design
  README); port it to the TT gate-level harness for the `gl_test` job.
- Confirm `@ttsky26c` is still the open shuttle tag at submission time; bump if a
  newer shuttle is current.
