# TDM (n-slot) — scoped work order

**Status:** NOT STARTED · **Design dir:** designs/tdm/ · **Depends on:** 04-i2s (clock-gen pattern) · **Est. tiles:** 1×1 · **Loop:** ralph

## Goal

A **parameterized N-slot TDM serial framer/deframer** on the standard Tiny Tapeout tile
interface. A bit clock (BCLK) and a frame-sync (FSYNC) delimit a frame of `NUM_SLOTS` samples
that are **time-division-multiplexed onto one data line**. The **TX** muxes `NUM_SLOTS`
per-slot sample registers into a single serial stream, slot 0 first, **MSB-first** within each
slot; the **RX** demuxes the incoming stream back into `NUM_SLOTS` per-slot registers. FSYNC
marks the start of the frame (slot 0). `NUM_SLOTS` is a **compile-time `localparam`** that
drives both the frame length and the slot muxing — changing it is a one-line edit that
re-shapes the whole peripheral.

This order is the designated **`tapewright optimize --sweep` candidate**: it generalizes the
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
- [ ] `src/tt_um_tdm.v` implements the spec; `verilator --lint-only -Wall` clean.
- [ ] `test/test_tdm.py` covers the listed cases; all pass; `tapewright verify` → pass.
- [ ] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [ ] `README.md` + `docs/info.md` written.
- [ ] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD — may defer to the self-hosted runner:*
- [ ] `tapewright harden` → clean signoff: DRC 0, LVS pass, antenna 0.
- [ ] tile-fit: `tapewright`'s `fits_tt_tile` true at 1×1.

*Component-specific:*
- [ ] `NUM_SLOTS` is a compile-time `localparam` that drives **frame length** (`FSYNC` period =
      `NUM_SLOTS · SLOT_WIDTH` BCLKs) **and** the **slot muxing** (TX mux + RX demux array width).
- [ ] BCLK and FSYNC are generated **by division of the system clock** (as enables off a single
      `clk` domain — no second clock tree), reusing the 04-i2s clock-gen pattern.
- [ ] FSYNC marks **slot 0**: it pulses at the first bit of slot 0 every frame.
- [ ] TX emits slots in **correct order (0 → NUM_SLOTS−1), MSB-first** within each slot.
- [ ] RX **demuxes every slot bit-exactly** back into its per-slot register.
- [ ] A **TX→RX loopback round-trips a full frame** of distinct per-slot values intact.
- [ ] Design **hardens clean at the default `NUM_SLOTS`**, AND a **sweep over ≥2 `NUM_SLOTS`
      values (area vs slots)** is run and the area/throughput table is captured in `docs/info.md`.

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

- [ ] Scaffold `designs/tdm/` by copying the structure of `designs/tt_um_tapewright_pwm/`
      (config.yaml, info.yaml, src/, test/Makefile + test, README.md, docs/info.md); swap all
      `tt_um_tapewright_pwm` / `pwm` names to `tt_um_tdm` / `tdm`. **Reuse the 04-i2s clock-gen
      block** as the starting point for BCLK/FSYNC generation.
- [ ] Write `src/tt_um_tdm.v`:
  - [ ] `default_nettype none`, standard TT port list, `localparam NUM_SLOTS` (default 4),
        `localparam SLOT_WIDTH` (default 8), `localparam BCLK_DIV`, and
        `localparam FRAME_BITS = NUM_SLOTS*SLOT_WIDTH` derived from them.
  - [ ] **Clock generator** (reused from 04-i2s): counter on `clk` dividing to a BCLK enable;
        produce `bclk_rise` / `bclk_fall` one-cycle ticks and a registered `bclk` output. Add a
        **slot/bit counter** spanning `FRAME_BITS`; pulse `fsync` at bit 0 of slot 0 each frame.
        **All flops clocked by `clk`, gated on these enables — no divided clock drives any flop.**
  - [ ] **TX mux**: `NUM_SLOTS` holding registers (a `reg [SLOT_WIDTH-1:0] tx_slot [0:NUM_SLOTS-1]`
        array), written by `load`/`slot_idx`/`slot_val`. Serialize the current slot **MSB-first**
        on the spec'd BCLK edge, advancing slot 0 → NUM_SLOTS−1 across the frame, onto `sd_out`.
  - [ ] **RX demux**: sample `sd_in` MSB-first on the matching BCLK edge, assemble each slot's
        `SLOT_WIDTH` bits and write into a `reg [SLOT_WIDTH-1:0] rx_slot [0:NUM_SLOTS-1]` array
        indexed by the slot counter; pulse `rx_frame_done` at end of frame. Mux `rx_slot[slot_idx]`
        onto `uio_out`.
  - [ ] Drive `uio_oe` per-bit; tie off unused inputs. Document the single-clock rationale and
        the `NUM_SLOTS` parameterization in the header.
- [ ] Write `config.yaml`: `DESIGN_NAME: tt_um_tdm`, `VERILOG_FILES: dir::src/tt_um_tdm.v`,
      `CLOCK_PORT: clk`, `CLOCK_PERIOD: 20`, `FP_SIZING: absolute`,
      `DIE_AREA: [0, 0, 160, 100]`, `PL_TARGET_DENSITY_PCT: 50`, `PDK: sky130A`.
- [ ] Write `info.yaml`: `yaml_version: 6`, `top_module: tt_um_tdm`, `clock_hz: 50000000`,
      `tiles: "1x1"`, full `pinout` map matching the Interface table above; note the default
      `NUM_SLOTS` and the {slot index, value} load / slot-select readout schemes.
- [ ] Write `test/test_tdm.py` + `test/Makefile` (`TOPLEVEL = tt_um_tdm`, `MODULE = test_tdm`).
- [ ] Lint: `nix-shell ~/librelane -p verilator --run 'verilator --lint-only -Wall designs/tdm/src/tt_um_tdm.v'`.
- [ ] Run cocotb: `cd ~/librelane && nix-shell --run 'make -C ~/TapeWright/designs/tdm/test SIM=verilator'`.
- [ ] Verify: `.venv/bin/tapewright verify designs/tdm/test/results.xml` → pass.
- [ ] Harden at default `NUM_SLOTS`:
      `.venv/bin/tapewright harden designs/tdm/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel`.
- [ ] Introspect: `.venv/bin/tapewright metrics designs/tdm --latest` and
      `.venv/bin/tapewright classify designs/tdm --latest`; confirm clean signoff + tile-fit.
- [ ] **Run the slot-count sweep**: drive `tapewright optimize --sweep` over `NUM_SLOTS`
      (≥2 values, e.g. 4 and 8), or harden each variant explicitly, recording **area** (and
      derived throughput = slots/frame) per `NUM_SLOTS`. Capture the area-vs-slots table in
      `docs/info.md`.
- [ ] Tile-fit: confirm `fits_tt_tile` at 1×1 for the default `NUM_SLOTS`; note in `docs/info.md`
      which swept values still fit a single tile.
- [ ] Write `README.md` (one-paragraph what/how) and `docs/info.md` (TT how-it-works / how-to-test;
      explain the single-clock / BCLK-as-enable design, the `NUM_SLOTS` parameterization, and
      include the **area/throughput sweep table**).
- [ ] Confirm `.venv/bin/pytest -q` is still green.

## Test plan

cocotb suite (`test/test_tdm.py`), idioms from `test_pwm.py` (`Clock(dut.clk, ...)`, reset via
`rst_n`, `ClockCycles` / `RisingEdge`, exact assertions). A small behavioral TDM source/sink in
Python drives/samples the serial waveform on BCLK edges, parameterized by `NUM_SLOTS`:

- [ ] **Frame timing** — measure the FSYNC period (in BCLKs) and assert it equals
      `NUM_SLOTS · SLOT_WIDTH`; assert FSYNC pulses at the first bit of slot 0 and BCLK divides
      `clk` by the configured `BCLK_DIV` exactly.
- [ ] **TX slot-order correctness** — load distinct values into all `NUM_SLOTS` TX slots; sample
      `sd_out` on the spec'd BCLK edge and assert the bitstream is **slot 0 → NUM_SLOTS−1,
      MSB-first within each slot**, framed by FSYNC.
- [ ] **RX demux** — drive `sd_in` with a known full frame from the behavioral source; assert
      every recovered `rx_slot[i]` (read via `slot_idx`) is **bit-exact** and `rx_frame_done`
      pulses once per frame.
- [ ] **Full-frame loopback** — wire `sd_in ← sd_out` in the testbench; push a frame of
      `NUM_SLOTS` distinct values (including `0x00`, `0xFF`, random) through TX and assert every
      slot is received intact and in order.
- [ ] **Re-run at a 2nd `NUM_SLOTS`** — rebuild the design with a different `NUM_SLOTS` and re-run
      the timing / order / demux / loopback checks to prove the parameterization holds (this is
      the functional companion to the area sweep).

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
- Sweep capability: `tapewright optimize --sweep` over `NUM_SLOTS` (area vs slots) — see
  `docs/roadmap.md` / `docs/toy-problems.md` (this is the flagged `--sweep` candidate).
- Runbook + shared DoD / commands: `docs/work/README.md`.
