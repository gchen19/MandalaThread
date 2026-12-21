# tt_um_tdm — parameterized N-slot TDM framer/deframer (work order 05)

A parameterized **N-slot TDM** serial framer/deframer on the Tiny Tapeout tile,
acting as TDM **clock master**. A bit clock (BCLK) and a frame-sync (FSYNC)
delimit a frame of `NUM_SLOTS` samples time-division-multiplexed onto one data
line. The **TX** muxes `NUM_SLOTS` per-slot registers into a serial stream
(slot 0 first, MSB-first within each slot); the **RX** demuxes it back.

## Single-clock design (reuses the I²S clock-gen)

BCLK and FSYNC are produced by **counter division of `clk`** and emitted as
output waveforms, but **no flop is clocked by a divided signal** — every register
runs on `clk` gated by one-cycle enables (`bclk_rise`/`bclk_fall`). FSYNC is the
I²S LRCLK generalized: instead of toggling every `WIDTH` BCLKs (2 slots), it
pulses once per frame of `NUM_SLOTS·SLOT_WIDTH` BCLKs, marking the first bit of
slot 0. No second clock tree, no CDC.

## Parameterization (the sweep candidate)

`NUM_SLOTS` (default 4) and `SLOT_WIDTH` (default 8) are **compile-time
parameters** that drive the frame length (`FSYNC` period) and the slot mux/demux
array widths — changing `NUM_SLOTS` re-shapes the whole peripheral. This is the
designated `mandalathread optimize --sweep` candidate (area vs slot count). The
cocotb suite is generic over `NUM_SLOTS` and passes at both 4 and 2 (the
functional companion to the area sweep).

`load`/`slot_idx`/`slot_val` write the TX slot registers; `slot_idx` also selects
which recovered RX slot is read back, packed across `uio_out[7:4]` (low nibble)
and `uo_out[7:4]` (high nibble). `rx_frame_done` pulses once per recovered frame.
See `info.yaml` for the full pinout.

## Testbench

`test/test_tdm.py` is a cocotb suite (run in a verilator+cocotb env):

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/tdm/test SIM=verilator'
mandalathread verify designs/tdm/test/results.xml
# re-run at a 2nd slot count (parameter override):
make -C designs/tdm/test SIM=verilator NUM_SLOTS=2
```

Cases: **frame timing** (BCLK = clk/BCLK_DIV, FSYNC = NUM_SLOTS·SLOT_WIDTH BCLKs),
**TX slot-order** (slots 0…N−1 MSB-first, framed by FSYNC), and **RX demux +
full-frame loopback** (`0x00`/`0xFF`/random slot values round-trip intact, with
`rx_frame_done`). Verified at NUM_SLOTS = 4 and 2.

## Harden + area/throughput sweep

```bash
mandalathread harden  designs/tdm/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread optimize --sweep ...   # over NUM_SLOTS (4, 8) -> area vs slots
```

Target: clean signoff (DRC 0, LVS pass, antenna 0) fitting a single TT 1×1 tile
at the default `NUM_SLOTS`. The area-vs-slots Pareto table is captured in
`docs/info.md` (a runner deliverable — see the note there).

## Out of scope

Variable per-slot widths, multi-data-line TDM, runtime-configurable slot count
(it is a compile-time parameter — re-shaping is what the sweep exercises),
DSP-Mode-A/B framing nuances, and slave mode — all future work.
