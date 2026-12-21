# TDM (n-slot) — scoped work order

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; 1×1 tile, 2290 inst, 49.9% util at default NUM_SLOTS; slot-count sweep still open) · **Design dir:** designs/tdm/ · **Depends on:** 04-i2s (clock-gen pattern) · **Tiles:** 1×1 (measured) · **Loop:** ralph

## Goal

A **parameterized N-slot TDM serial framer/deframer** on the standard Tiny Tapeout tile
interface. A bit clock (BCLK) and a frame-sync (FSYNC) delimit a frame of `NUM_SLOTS` samples
that are **time-division-multiplexed onto one data line**. The **TX** muxes `NUM_SLOTS`
per-slot sample registers into a single serial stream, slot 0 first, **MSB-first** within each
slot; the **RX** demuxes the incoming stream back into `NUM_SLOTS` per-slot registers. FSYNC
marks the start of the frame (slot 0). `NUM_SLOTS` is a **compile-time `localparam`** that
drives both the frame length and the slot muxing — changing it is a one-line edit that
re-shapes the whole peripheral.

This order is the designated **`mandalathread optimize --sweep` candidate**: it generalizes the
I²S frame to N slots so the harness can sweep `NUM_SLOTS` and capture **area vs slot count
(throughput)** as a small Pareto. Emphasis is therefore on **clean parameterization** plus a
**reproducible area/throughput sweep**, not on protocol exotica.

**Reuse 04-i2s clock generation — single clock domain, BCLK as an enable.** Generate BCLK and
FSYNC by **counter division of the system `clk`**, exactly as 04-i2s derives BCLK/LRCLK: all
sequential logic is clocked by `clk` and *gated on BCLK edge ticks* (`bclk_rise` / `bclk_fall`
enables). FSYNC is just LRCLK generalized — instead of toggling every `WIDTH` BCLKs (2 slots),
a slot counter pulses FSYNC once every `NUM_SLOTS · SLOT_WIDTH` BCLKs. **Do NOT** clock any
flop from a divided signal (no second clock tree, no CTS/CDC). Call this single-clock rationale
out in the source header and `docs/info.md`. The block is the TDM **clock master** for the
first cut (it drives BCLK and FSYNC out).

## Definition of Done

*Local DoD — a session can finish these without dedicated hardware:*
- [x] `src/tt_um_tdm.v` implements the spec; lint clean (`iverilog -Wall -g2012`; `verilator --lint-only` DEFERRED: runner).
- [x] `test/test_tdm.py` covers the listed cases; all 3 pass at NUM_SLOTS=4 and 2 (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/tdm/`
- [x] tile-fit: `fits_tt_tile` true at **1×1** (die 16000 µm² = 1 tile; 2290 inst, 49.9% util).

*Component-specific:*
- [x] `NUM_SLOTS` is a compile-time parameter driving **frame length** (`FSYNC` period =
      `NUM_SLOTS·SLOT_WIDTH` BCLKs) **and** the **slot muxing** (TX mux + RX demux arrays).
- [x] BCLK and FSYNC generated **by division of `clk`** (enables off a single domain — no second
      clock tree), reusing the 04-i2s clock-gen pattern.
- [x] FSYNC marks **slot 0**: it pulses at the first bit of slot 0 every frame. — `test_frame_timing`
- [x] TX emits slots in **order (0 → NUM_SLOTS−1), MSB-first** within each slot. — `test_tx_order`
- [x] RX **demuxes every slot bit-exactly** back into its per-slot register. — `test_loopback`
- [x] A **TX→RX loopback round-trips a full frame** of distinct values (0x00/0xFF/random) intact. — `test_loopback`
- [~] Hardens clean at default `NUM_SLOTS` + **area-vs-slots sweep** table — functional
      parameterization proven locally at NUM_SLOTS=4 AND 2; the hardened area table is DEFERRED:
      runner (placeholder in `docs/info.md`).

## Interface (TT pinout)

`NUM_SLOTS` defaults to **4** and `SLOT_WIDTH` to **8** (a slot value fits in one `ui_in` load).
Both are `localparam`s; BCLK/FSYNC divisors are derived from them. The block is **TDM
clock-master** for the first cut (it generates and drives BCLK + FSYNC). Per-slot TX values are
loaded one at a time via a **{slot index, value} load scheme** on `ui_in`; recovered RX values
are read back one slot at a time via a **slot-select index** on `uio_in`.

**Load scheme (TX):** `ui_in[7:0]` carries the 8-bit slot value; the target slot index and a
load strobe come in on `uio_in`. **Readout scheme (RX):** a slot-select index on `uio_in`
selects which recovered slot register is muxed onto `uo_out`.

| Pin | Dir | Name | Meaning |
|---|---|---|---|
| ui_in[7:0] | in | `slot_val[7:0]` | 8-bit value to load into the selected TX slot register |
| uio_in[1:0] | in | `slot_idx[1:0]` | TX load target / RX readout slot index (2 bits ⇒ up to 4 slots at default) |
| uio_in[2] | in | `load` | 1-cycle strobe: latch `slot_val` into TX slot `slot_idx` |
| uio_in[3] | in | `sd_in` | RX serial data input (wire externally to `sd_out` for loopback) |
| uo_out[0] | out | `bclk` | generated bit clock (output waveform, divided from `clk`) |
| uo_out[1] | out | `fsync` | generated frame-sync; pulses at the first bit of slot 0 each frame |
| uo_out[2] | out | `sd_out` | TX serial data: slots 0…NUM_SLOTS−1, MSB-first within each slot |
| uo_out[3] | out | `rx_frame_done` | 1-cycle pulse when a full RX frame has been demuxed |
| uo_out[7:4] | out | — | reserved / 0 (tie low) |
| uio_out[7:0] | out | `rx_slot_val[7:0]` | recovered value of the slot selected by `slot_idx` |

Drive `uio_oe` per-bit: `uio_in[3:0]` are inputs (`slot_idx`, `load`, `sd_in`), `uio_out[7:0]`
carry the RX readout — set `uio_oe = 8'b1111_0000` (adjust to the final bit packing). Tie off
any truly unused bit with a `wire _unused = &{...}` line. If a swept `NUM_SLOTS` exceeds 4,
widen `slot_idx` to the required bits (document the chosen width in `info.yaml`). **Slave mode**
(accepting external BCLK/FSYNC on inputs) is out of scope; master only.

## Implementation tasks

- [x] Scaffold `designs/tdm/` from the PWM template; swap `tt_um_tapewright_pwm`/`pwm` →
      `tt_um_tdm`/`tdm`. Reused the 04-i2s clock-gen block for BCLK/FSYNC.
- [x] Write `src/tt_um_tdm.v`:
  - [x] `default_nettype none`, standard TT ports, `parameter NUM_SLOTS` (4), `parameter
        SLOT_WIDTH` (8), `localparam BCLK_DIV`, `localparam FRAME_BITS = NUM_SLOTS*SLOT_WIDTH`.
  - [x] **Clock generator** (reused from 04-i2s): counter → `bclk_rise`/`bclk_fall` enables +
        registered `bclk`; a frame bit counter spanning `FRAME_BITS`; `fsync` pulses at bit 0 of
        slot 0. **All flops on `clk`, gated on enables — no divided clock drives any flop.**
  - [x] **TX mux**: `reg [SLOT_WIDTH-1:0] tx_slot [0:NUM_SLOTS-1]`, written by `load`/`slot_idx`/
        `slot_val`; serialize MSB-first, slot 0 → NUM_SLOTS−1, onto `sd_out`.
  - [x] **RX demux**: sample `sd_in` MSB-first into `reg [SLOT_WIDTH-1:0] rx_slot [0:NUM_SLOTS-1]`
        indexed by the slot counter; pulse `rx_frame_done` at end of frame; mux `rx_slot[slot_idx]`
        onto `{uo_out[7:4], uio_out[7:4]}`.
  - [x] `uio_oe = 8'b1111_0000`; unused inputs tied off; single-clock + parameterization documented.
- [x] Write `config.yaml` (CLOCK_PERIOD 20; DIE_AREA [0,0,160,100]; sky130A; sweep note).
- [x] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_tdm`, `tiles: "1x1"`, full pinout
      with the load / slot-select schemes noted.
- [x] Write `test/test_tdm.py` + `test/Makefile` (with a `NUM_SLOTS` compile override).
- [x] Lint clean — `iverilog -Wall -g2012` (verilator unavailable in sandbox; `verilator --lint-only` DEFERRED: runner).
- [x] Run cocotb: `make SIM=icarus` (and `NUM_SLOTS=2`): 3/3 PASS each.
- [x] Verify: `.venv/bin/mandalathread verify designs/tdm/test/results.xml` → pass.
- [x] Harden at default `NUM_SLOTS`: `mandalathread harden designs/tdm/config.yaml ...` → clean (O-0, 2026-06-20).
- [x] Introspect: `mandalathread metrics`/`classify designs/tdm --latest` → `clean`; 1×1.
- [ ] **Slot-count sweep** (`mandalathread optimize --sweep` over NUM_SLOTS, area vs slots table in
      `docs/info.md`). — still open (functional parameterization proven locally at 4 and 2; default NUM_SLOTS hardened clean).
- [x] Tile-fit at default `NUM_SLOTS` → 1×1.
- [x] Write `README.md` and `docs/info.md` (single-clock design, `NUM_SLOTS` parameterization,
      area/throughput sweep table placeholder).
- [x] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_tdm.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`, reset via
`rst_n`, `ClockCycles` / `RisingEdge`, exact assertions). A small behavioral TDM source/sink in
Python drives/samples the serial waveform on BCLK edges, parameterized by `NUM_SLOTS`:

- [x] **Frame timing** — FSYNC period == `NUM_SLOTS·SLOT_WIDTH` BCLKs; FSYNC pulses at slot 0;
      BCLK divides `clk` by `BCLK_DIV` exactly. — `test_frame_timing`
- [x] **TX slot-order correctness** — loaded distinct values into all slots; `sd_out` is
      **slot 0 → NUM_SLOTS−1, MSB-first**, framed by FSYNC. — `test_tx_order`
- [x] **RX demux** — every recovered `rx_slot[i]` is bit-exact and `rx_frame_done` pulses once
      per frame. — `test_loopback`
- [x] **Full-frame loopback** — `sd_in ← sd_out`; a frame of distinct values (`0x00`/`0xFF`/random)
      round-trips intact and in order. — `test_loopback`
- [x] **Re-run at a 2nd `NUM_SLOTS`** — rebuilt with `NUM_SLOTS=2` (compile override) and re-ran
      timing/order/demux/loopback — 3/3 PASS, proving the parameterization holds.

## Out of scope

- **Variable per-slot widths** — all slots are `SLOT_WIDTH` bits in this cut.
- **Multi-data-line TDM** — single serial data line only (no parallel lanes).
- **Runtime-configurable slot count** — `NUM_SLOTS` is a compile-time `localparam`; there is no
  register bus to change it on-chip (re-shaping the design is what the sweep exercises).
- **DSP-Mode-A / Mode-B framing nuances** (FSYNC-width and bit-delay variants) — future work.
- **Slave mode** (external BCLK/FSYNC in) — master only for the first cut.

List the above as future work.

## References

- Pattern / template: `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src, test).
- **Clock generation reused from `docs/work/04-i2s.md`** — FSYNC is LRCLK generalized to an
  N-slot frame sync; same single-clock / BCLK-as-enable rationale.
- Sweep capability: `mandalathread optimize --sweep` over `NUM_SLOTS` (area vs slots) — see
  `docs/roadmap.md` / `docs/toy-problems.md` (this is the flagged `--sweep` candidate).
- Runbook + shared DoD / commands: `docs/work/README.md`.
