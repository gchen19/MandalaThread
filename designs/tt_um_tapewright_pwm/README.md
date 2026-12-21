# tt_um_tapewright_pwm — first MandalaThread TT-tile target (spec §6)

An 8-bit PWM peripheral on the Tiny Tapeout tile interface, driven RTL→GDSII by
MandalaThread on this machine. First real target after the `spm` smoke test.

- **Function:** a free-running 8-bit counter; `pwm_out` (`uo_out[0]`) is high while
  `counter < ui_in`, so the duty cycle = `ui_in/256`. `uo_out[7:1]` expose
  `counter[7:1]` for observability. `uio_*` unused.
- **Interface:** the fixed `tt_um_*` wrapper (8 in / 8 out / 8 bidir + `clk`,
  `rst_n`, `ena`). See `info.yaml` for the pinout.

## Verified result (LibreLane 3.0.4, SKY130A, 2026-06-13)

Hardened through MandalaThread's own flow wrapper:

```bash
mandalathread harden designs/tt_um_tapewright_pwm/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel
```

| Metric | Value |
|---|---|
| success / signoff_clean | true / **true** |
| DRC (magic+klayout) | **0** |
| LVS | **pass** |
| antenna | **0** |
| setup WNS | 0.0 ns (met) |
| die area | 16000 µm² = **1 TT 1×1 tile** (`fits_tt_tile: true`) |

This satisfies spec §6 definition-of-done #1 (headless single entrypoint → GDSII),
#2 (ingest from structured surfaces), #4 (DRC+LVS+antenna clean), #5 (fits a tile),
#6 (reproducible: checked-in RTL + config + command).

## Testbench

`test/test_pwm.py` is a cocotb testbench (exact, phase-independent duty check).
**Verified passing** on Verilator (`mandalathread verify` → `passed: true`, 1/1: duty
0/1/64/128/200/255 all correct). cocotb is not bundled in the LibreLane nix-shell,
so run it in a sim env that has both cocotb and verilator:

```bash
# inside the LibreLane nix-shell (has verilator), with cocotb available:
python3 -m venv --system-site-packages /tmp/ttcocotb && /tmp/ttcocotb/bin/pip install cocotb
cd designs/tt_um_tapewright_pwm/test && PATH=/tmp/ttcocotb/bin:$PATH make SIM=verilator
mandalathread verify results.xml
```

## Closed iterate loop, live (DoD #3)

`config_speed.yaml` tightens the clock to 3.6 ns to induce a real setup violation
(`SETUP_VIOLATION_CORNERS: [""]` lets the flow report it instead of quitting), then:

```bash
mandalathread iterate designs/tt_um_tapewright_pwm/config_speed.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 3
```

| iter | WNS (ns) | setup violations | decision |
|---|---|---|---|
| 0 | −0.292 | 6 | `setup_slack_resizer` → enable post-GRT resizer + design repair |
| 1 | −0.282 | **3** | `escalate` (recipe applied, gap persists → judgment) |

The loop detected a real violation, applied a fix recipe, re-ran the full flow, and
the metric **improved (6 → 3 violations)** — then correctly escalated to the judgment
layer rather than looping, because the post-GRT resizer's gain is marginal for this
logic depth (an honest EDA outcome, not a harness bug). Full fix→clean convergence is
covered by unit tests (`tests/test_iterate.py`, antenna→diode→clean).

## Tiny Tapeout submission gate

`tt-submission/` holds the real `tt-gds-action@ttsky26c` workflow (harden + DRC + LVS
+ precheck + gate-level) and a runbook for submitting this design to the SKY130
shuttle. That CI run is the faithful acceptance oracle (D-004).
