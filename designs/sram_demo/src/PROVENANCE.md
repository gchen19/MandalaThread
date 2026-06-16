# SRAM macro — provenance & views

The macro is **`sky130_sram_1kbyte_1rw1r_8x1024_8`** — a packaged OpenRAM-generated
SKY130 SRAM that **ships with the installed sky130A PDK** (no generation needed).

- **PDK macro dir:** `~/.ciel/ciel/sky130/versions/8afc8346a57fe1ab7934ba5a6056ea8b43078e71/sky130A/libs.ref/sky130_sram_macros`
- **Geometry:** 1024 words × 8 bits (1 KiB), 1rw1r (one read/write port + one read
  port). Macro size from the LEF: **455.3 × 446.46 µm ≈ 203,316 µm² ≈ 12.7 TT 1×1
  tiles** — a single macro alone is multi-tile (expected; tile-fit is not a gate here).
- **Four views (consumed by hardening — DEFERRED: runner):**
  - GDS: `gds/sky130_sram_1kbyte_1rw1r_8x1024_8.gds`
  - LEF: `lef/sky130_sram_1kbyte_1rw1r_8x1024_8.lef`
  - LIB: `lib/sky130_sram_1kbyte_1rw1r_8x1024_8_TT_1p8V_25C.lib`
  - SPICE: `spice/sky130_sram_1kbyte_1rw1r_8x1024_8.spice`
  - (plus the OpenRAM behavioral model: `verilog/...v`)

## Port map (matched bit-for-bit by the wrapper + stub + sim model)

| Port | Signals | Notes |
|---|---|---|
| 0 (RW) | `clk0, csb0, web0, wmask0[0], addr0[9:0], din0[7:0], dout0[7:0]` | `csb0`/`web0` active-low; 1-cycle sync read |
| 1 (R)  | `clk1, csb1, addr1[9:0], dout1[7:0]` | active-low `csb1` |

## What this design carries

- `sky130_sram_1kbyte_1rw1r_8x1024_8.v` — a **clean functional sim model** (same
  module/ports/semantics), used for cocotb. We do **not** vendor the PDK's OpenRAM
  model (it has a forward `mem` reference iverilog rejects; verilator accepts it) —
  the compact equivalent is functionally identical for this design's read/write window.
- `sky130_sram_1kbyte_1rw1r_8x1024_8_blackbox.v` — **ports-only black-box stub**
  for synthesis/hardening (`(* blackbox *)`); physical reality comes from the LEF + GDS.

Hardening references the PDK's GDS/LEF/LIB by the paths above (see config.yaml `MACROS`).
