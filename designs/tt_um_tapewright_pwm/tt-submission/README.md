# Tiny Tapeout submission gate (tt-gds-action)

> **Out of date.** This bundle is pinned to shuttle TTSKY26c, which closed on 2026-09-07. Run
> `mandalathread tt-submit` for a bundle from the current template.

This wires the **real Tiny Tapeout acceptance gate** for `tt_um_tapewright_pwm`.
A Tiny Tapeout project is its own repo created from the official template, so this
folder holds the pieces to drop in — MandalaThread's monorepo root can't itself be a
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
   The repo **must** be created from the template so the `tt` submodule is present
   — copying files into a bare repo fails the `gds` job (which checks out with
   `submodules: recursive`).
2. Copy this design in (everything is now staged in the correct shape):
   - `src/tt_um_tapewright_pwm.v`  ← `../src/tt_um_tapewright_pwm.v`
   - `info.yaml`                   ← `../info.yaml`  (already `yaml_version: 6`, flat pinout)
   - `docs/info.md`               ← `../docs/info.md`
   - `test/tb.v`                   ← `test/tb.v`      (this folder)
   - `test/test.py`                ← `test/test.py`   (this folder)
   - `test/Makefile`               ← `test/Makefile`  (this folder)
   - Delete the template's example stubs (`src/project.v`, the template `test/*`).
   - Do **not** add `test/gate_level_netlist.v` — the action injects it.
3. Replace the template's `.github/workflows/gds.yaml` with **this folder's
   `gds.yaml`** (already pinned to `@ttsky26c` / `sky130A`).
4. Push. The four jobs above run automatically.
5. When green, commit the design in the Tiny Tapeout web app for the shuttle.

## What's staged here (gate-level harness — done)

The `gl_test` job runs a Tiny-Tapeout gate-level cocotb sim on **Icarus**: it
copies the hardened netlist to `test/gate_level_netlist.v`, then runs
`GATES=yes make` with toplevel `tb` and test module `test`. The ported harness is
staged in [`test/`](test/):

- **`test/tb.v`** — the `tb` wrapper; instantiates `tt_um_tapewright_pwm` and wires
  `VPWR`/`VGND` under `` `ifdef GL_TEST ``.
- **`test/test.py`** — the duty-cycle cocotb test (`test_project`), ported from the
  repo's RTL test `../test/test_pwm.py` to drive the TT pins via `tb`. Same logic;
  runs identically against RTL and the gate-level netlist.
- **`test/Makefile`** — Icarus-based, with the RTL and `GATES=yes` paths.

The repo's local `../test/{test_pwm.py,Makefile}` stays as the Verilator-based
harness for the MandalaThread dev loop; only this `test/` folder goes to the TT repo.

## Remaining at submission time

- Confirm `@ttsky26c` is still the open shuttle tag (deadline ~2026-09-07 — see
  O-B / D-009 in `docs/decisions.md`); bump the tag if a newer shuttle is current.
- Optionally set `project.discord` in `info.yaml` (precheck warns on empty, does
  not fail).
