# tt_um_ds_adc

## How it works

A first-order delta-sigma ADC whose on-chip portion is 100% standard-cell
digital. The comparator and DAC are **pins, not circuits**, and the loop filter
is an **external RC** on the board.

The on-chip logic is just two things. (1) A **1-bit feedback register** samples
`COMPARATOR_IN` (`uio[0]`, a slicer whose threshold ≈ V<sub>DD</sub>/2) every
clock and re-drives `FEEDBACK_OUT` (`uio[1]`). With the external RC summing
`FEEDBACK_OUT` against V<sub>in</sub>, this single flop closes a first-order
delta-sigma loop, so the density of 1s on the bitstream tracks V<sub>in</sub>.
(2) The **`cic_decimator`** (reused verbatim from order 06) integrates that 1-bit
stream over `OSR` samples and decimates it to a multi-bit code that tracks the DC
input. `osr_sel` (`ui_in[1:0]`) selects among compile-time OSR presets
(16/32/64/128) via a mux over independent decimator instances; a higher OSR gives
a larger gain and finer resolution. `code_valid` (`uio[2]`) pulses once per OSR
window, and the code is read over `uo_out` low/high byte by byte via `byte_sel`
(`ui_in[2]`).

`uio[0]` (`COMPARATOR_IN`) and `uio[1]` (`FEEDBACK_OUT`) are the **only
analog-facing pins**; everything else is ordinary digital I/O.

## How to test

On the bench, wire two equal resistors from V<sub>in</sub> and `FEEDBACK_OUT` into
an RC integrator whose output drives `COMPARATOR_IN`. Sweep V<sub>in</sub> and
read `code_out` on each `code_valid`: the code rises monotonically with
V<sub>in</sub>. In simulation the RC integrator and comparator are modeled in
Python and the loop is closed through the DUT; a DC sweep yields a monotonic,
near-linear code (max INL ≈ 1 LSB).

## External hardware

Two summing resistors (e.g. 10 kΩ) and an RC integrator (e.g. 10 kΩ + 10 nF)
between `FEEDBACK_OUT`/V<sub>in</sub> and `COMPARATOR_IN`. No on-chip analog.

## Pinout

| Bus | Bit | Function |
|---|---|---|
| ui_in | [1:0] | `osr_sel` (OSR/decimation preset) |
| ui_in | 2 | `byte_sel` (0=low code byte, 1=high) |
| uo_out | [7:0] | `code_out` byte (per `byte_sel`) |
| uio | 0 | `COMPARATOR_IN` — **analog-facing**, ← external RC |
| uio | 1 | `FEEDBACK_OUT` — **analog-facing**, → external summing resistor |
| uio | 2 | `code_valid` (1-cycle pulse per OSR window) |
