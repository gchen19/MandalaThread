# tt_um_tapewright_pwm — first TapeWright TT-tile target (spec §6)

An 8-bit PWM peripheral on the Tiny Tapeout tile interface, driven RTL→GDSII by
TapeWright on this machine. First real target after the `spm` smoke test.

- **Function:** a free-running 8-bit counter; `pwm_out` (`uo_out[0]`) is high while
  `counter < ui_in`, so the duty cycle = `ui_in/256`. `uo_out[7:1]` expose
  `counter[7:1]` for observability. `uio_*` unused.
- **Interface:** the fixed `tt_um_*` wrapper (8 in / 8 out / 8 bidir + `clk`,
  `rst_n`, `ena`). See `info.yaml` for the pinout.

## Verified result (LibreLane 3.0.4, SKY130A, 2026-06-13)

Hardened through TapeWright's own flow wrapper:

```bash
tapewright harden designs/tt_um_tapewright_pwm/config.yaml \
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
Run it in a sim env that has **both** cocotb and verilator (cocotb is not bundled
in the LibreLane nix-shell):

```bash
make -C designs/tt_um_tapewright_pwm/test SIM=verilator
tapewright verify designs/tt_um_tapewright_pwm/test/results.xml
```

## Remaining for a real tapeout

- Run under the actual Tiny Tapeout wrapper/PDN via `tt-gds-action` (the real
  acceptance gate, D-004) and, if desired, submit to a SKY130 shuttle.
- A live multi-iteration convergence demo (DoD #3) — the loop logic is unit-tested
  (antenna→fix→clean); this design hardens clean first try, so a forced,
  resizer-closeable violation is needed to show improvement live.
