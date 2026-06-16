# tt_um_sram_demo

## How it works

A deliberately trivial design whose purpose is the **SRAM-macro flow capability**:
it instantiates one packaged SKY130 SRAM macro and exposes a byte-wide read/write
window over the Tiny Tapeout pins. Write a byte (`ui_in`) to an address
(`uio_in[3:0]`) with `we`/`en` (`uio_in[4]`/`[5]`); read it back on `uo_out`. The
macro is a 1-cycle synchronous SRAM and the wrapper registers the read data once
more, so a read lands on `uo_out` ~2 cycles after the access.

In simulation the macro is a behavioral model; in hardening it is a **black box**
(ports-only Verilog) whose physical reality is the macro's LEF + GDS, with LVS
treating it as a black-box cell (its own LIB/SPICE).

## Sub-deliverable A — macro investigation (findings)

The installed **sky130A PDK ships a packaged OpenRAM SRAM macro set** — no
generation needed.

- **Macro:** `sky130_sram_1kbyte_1rw1r_8x1024_8` — **1024 words × 8 bits** (1 KiB),
  1rw1r (one read/write port + one read port).
- **Size (from LEF):** **455.3 × 446.46 µm ≈ 203,316 µm²**, i.e. ≈ **12.7 TT 1×1
  tiles** — a single macro is multi-tile. Tile-fit is not a gate for this arc.
- **Views** (under
  `~/.ciel/ciel/sky130/versions/8afc8346…/sky130A/libs.ref/sky130_sram_macros/`):
  - GDS `gds/sky130_sram_1kbyte_1rw1r_8x1024_8.gds`
  - LEF `lef/sky130_sram_1kbyte_1rw1r_8x1024_8.lef`
  - LIB `lib/sky130_sram_1kbyte_1rw1r_8x1024_8_TT_1p8V_25C.lib`
  - SPICE `spice/sky130_sram_1kbyte_1rw1r_8x1024_8.spice`
  - Verilog (OpenRAM behavioral) `verilog/sky130_sram_1kbyte_1rw1r_8x1024_8.v`
- **Other geometries available:** `..._32x256_8` (256×32), `..._32x512_8` (512×32).
- **Other macro candidates also present** (32x256, 32x512) if a different word/bit
  shape is wanted later.

**Port map** (matched bit-for-bit by the wrapper, the sim model, and the black box):

| Port | Signals |
|---|---|
| 0 (RW) | `clk0, csb0` (active-low CS), `web0` (active-low write, 0=write/1=read), `wmask0[0]`, `addr0[9:0]`, `din0[7:0]`, `dout0[7:0]` |
| 1 (R)  | `clk1, csb1` (active-low CS), `addr1[9:0]`, `dout1[7:0]` |

**Honesty note:** the packaged macro flow is fully available; what remains
unproven *in this sandbox* is the actual hardening (sub-deliverable C) — drawing
the PDN over the macro, honoring its keepout/halo, routing through, and LVS with
the black box. That is the runner's job and is where macro flows most often need
iteration. Config key *names* are verified (see `docs/librelane-api-notes.md`);
the placement/PDN *values* need runner tuning.

## How to test

Drive the write/read window: put a byte on `ui_in`, an address on `uio_in[3:0]`,
set `we` (`uio_in[4]`) and pulse `en` (`uio_in[5]`); read back on `uo_out` a couple
cycles later. The cocotb suite covers write-then-read, multiple addresses,
overwrite, and reset.

## External hardware

None for simulation. On silicon the macro is on-die; the window is driven over
the TT pins.

## Pinout

| Bus | Bit(s) | Function |
|---|---|---|
| ui_in | [7:0] | `din` (byte to write) |
| uio_in | [3:0] | `addr` (low 4 bits of the 10-bit macro address) |
| uio_in | 4 | `we` (1=write, 0=read) |
| uio_in | 5 | `en` (perform an access this cycle) |
| uo_out | [7:0] | `dout` (registered macro read data) |
