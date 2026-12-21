# UART (TX+RX) — scoped work order

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; 1×1 tile, 2600 inst, 34.4% util) · **Design dir:** designs/uart/ · **Depends on:** none · **Tiles:** 1×1 (measured) · **Loop:** ralph

## Goal

A configurable-baud, 8N1 UART with independent TX and RX paths sitting on the standard Tiny
Tapeout tile interface. TX serializes a loaded byte LSB-first as one start bit, 8 data bits,
and one stop bit at a parameterized baud divisor; RX recovers bytes from an incoming 8N1
waveform using 16× oversampling with start-bit detection, mid-bit sampling, and stop-bit /
framing-error checking. The whole thing is verified by a cocotb loopback testbench and
hardened to a clean LibreLane signoff on a single 1×1 tile.

## Definition of Done

*Local DoD — a session can finish these without dedicated hardware:*
- [x] `src/tt_um_uart.v` implements the spec; lint clean (`iverilog -Wall -g2012` clean; `verilator --lint-only` DEFERRED: runner — no nix in sandbox).
- [x] `test/test_uart.py` covers the listed cases; all 4 pass (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/uart/`
- [x] tile-fit: `fits_tt_tile` true at **1×1** (die 16000 µm² = 1 tile; 2600 inst, 34.4% util).

*Component-specific:*
- [x] TX serializes 8N1 correctly at the configured divisor (start=0, 8 data LSB-first, stop=1). — `test_tx_frame`
- [x] RX with 16× oversampling recovers bytes, sampling each bit at its mid-point. — `test_rx_host_waveform`
- [x] RX raises a framing-error flag when the stop bit is not high. — `test_framing_error`
- [x] Loopback test passes for a byte stream including 0x00, 0xFF, and random values. — `test_loopback`
- [x] Baud divisor is a `localparam` (compile-time parameter), documented in the source.

## Interface (TT pinout)

`BAUD_DIV` is a `localparam` (no register bus on this tile). Default divides the 50 MHz
system clock to a 16× oversample tick, e.g. `BAUD_DIV = 50_000_000 / (115200*16) ≈ 27`, giving
~115200 baud 8N1. Document the resulting baud in the source header.

| Pin | Dir | Name | Meaning |
|---|---|---|---|
| ui_in[7:0] | in | `tx_data[7:0]` | byte loaded into TX when `tx_start` strobes |
| uio_in[0] | in | `tx_start` | load/strobe TX (1-cycle pulse begins a frame) |
| uio_in[1] | in | `uart_rx` | serial RX input (wire externally to `uart_tx` for loopback) |
| uio_out[2] | out | `tx_busy` | high while a TX frame is in flight |
| uo_out[0] | out | `uart_tx` | serial TX output (idle high) |
| uo_out[1] | out | `rx_valid` | 1-cycle pulse when a byte has been received |
| uo_out[2] | out | `frame_err` | high when last RX frame had a bad stop bit |
| uo_out[7:0]→rx | out | `rx_data[7:0]` | see note — last received byte |

Resolve the `uo_out` overlap as: `uo_out[0]=uart_tx`, `uo_out[1]=rx_valid`,
`uo_out[2]=frame_err`, `uo_out[7:3]=rx_data[4:0]` and surface the remaining `rx_data[7:5]`
on `uio_out[5:3]` — i.e. fully pack status into `uo_out` and spill the rest of `rx_data`
onto spare `uio` outputs. Document every bit in `info.yaml`. Drive `uio_oe` per-bit: `0` for
the two `uio` inputs (`tx_start`, `uart_rx`), `1` for every `uio` output. Tie off any truly
unused bit with a `wire _unused = &{...}` line.

## Implementation tasks

- [x] Scaffold `designs/uart/` by copying the structure of `designs/tt_um_tapewright_pwm/`
      (config.yaml, info.yaml, src/, test/Makefile + test, README.md, docs/info.md); swap all
      `tt_um_tapewright_pwm` / `pwm` names to `tt_um_uart` / `uart`.
- [x] Write `src/tt_um_uart.v`:
  - [x] `default_nettype none`, standard TT port list, `localparam BAUD_DIV`.
  - [x] Baud generator: counter dividing `clk` to a 16× oversample tick (`os_tick`).
  - [x] TX FSM: `idle → start (drive 0) → data×8 (LSB-first) → stop (drive 1) → idle`,
        one baud per state, `uart_tx` idle-high, `tx_busy` asserted while not idle.
        (Implemented as a 10-bit LSB-first shift of `{stop,data,start}` — equivalent.)
  - [x] RX: on `os_tick`, detect a falling edge (start bit), wait 8 oversample ticks to land
        mid-bit, then sample every 16 ticks for 8 data bits; check stop bit high → else set
        `frame_err`; pulse `rx_valid` and latch `rx_data` at end of frame.
  - [x] Drive `uio_oe` per-bit; tie off unused inputs.
- [x] Write `config.yaml`: `DESIGN_NAME: tt_um_uart`, `VERILOG_FILES: dir::src/tt_um_uart.v`,
      `CLOCK_PORT: clk`, `CLOCK_PERIOD: 20`, `FP_SIZING: absolute`,
      `DIE_AREA: [0, 0, 160, 100]`, `PL_TARGET_DENSITY_PCT: 50`, `PDK: sky130A`.
- [x] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_uart`, `clock_hz: 50000000`,
      `tiles: "1x1"`, full `pinout` map matching the Interface table above.
- [x] Write `test/test_uart.py` + `test/Makefile` (`TOPLEVEL = tt_um_uart`, `MODULE = test_uart`).
- [x] Lint clean — `iverilog -Wall -g2012` clean (verilator unavailable in sandbox; `verilator --lint-only` DEFERRED: runner).
- [x] Run cocotb — `make SIM=icarus` (verilator unavailable in sandbox): 4/4 PASS.
- [x] Verify: `.venv/bin/mandalathread verify designs/uart/test/results.xml` → pass.
- [x] Harden: `.venv/bin/mandalathread harden designs/uart/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel` → clean (O-0, 2026-06-20).
- [x] Introspect: `.venv/bin/mandalathread metrics designs/uart --latest` and
      `.venv/bin/mandalathread classify designs/uart --latest` → `clean`; DRC 0 / LVS pass / antenna 0; 1×1 tile.
- [x] Write `README.md` (one-paragraph what/how) and `docs/info.md` (TT how-it-works / how-to-test).
- [x] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_uart.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`,
reset via `rst_n`, `ClockCycles` / `RisingEdge`, exact assertions):

- [x] **TX frame timing** — strobe `tx_start` with a known byte; sample `uart_tx` at each baud
      boundary and assert the exact 8N1 frame (start=0, 8 data LSB-first, stop=1) and that
      `tx_busy` is high for the whole frame and low before/after.
- [x] **RX of host waveform** — drive `uart_rx` with a Python-generated 8N1 waveform (bit-bang
      one bit per `BAUD_DIV*16` cycles); assert `rx_valid` pulses once, `rx_data` matches, and
      `frame_err` stays low.
- [x] **Loopback** — wire `uart_rx ← uart_tx` in the testbench; push a byte stream including
      `0x00`, `0xFF`, and several random bytes through TX and assert each is received intact.
- [x] **Framing-error injection** — drive an RX waveform with the stop bit held low; assert
      `frame_err` asserts and the byte is flagged, not silently accepted.

## Out of scope

Parity bits, hardware flow control (RTS/CTS), TX/RX FIFOs, and runtime-configurable baud
(no register bus on this tile — divisor is a `localparam`). Note these as future work.

## References

- Pattern / template: `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src, test).
- Runbook + shared DoD / commands: `docs/work/README.md`.
