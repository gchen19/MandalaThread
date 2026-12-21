# tt_um_sram_demo — single SKY130 SRAM macro (work order 09, capability arc)

The frontier order: get **one** design that instantiates a **single SKY130 SRAM
macro** through the flow, and extend MandalaThread so a macro-bearing run is
ingested / tile-fit-checked / has a macro-aware fix recipe. SRAM macros are the
single biggest previously-untested gap — this is the **gate to Ibex/VexRiscv-class
cores** and any accelerator with on-chip memory. The RTL is deliberately trivial;
the point is the **macro flow capability**.

This is a **multi-run arc** with four sub-deliverables: **A** macro investigation,
**B** design + config, **C** signoff, **D** harness extension. This branch lands
**A, B, and D** (the sandbox-doable Local DoD); **C** (harden *with* the macro)
needs LibreLane and is **deferred to the self-hosted runner**.

## A — macro availability (investigated)

A packaged macro set **ships with the installed sky130A PDK** — no OpenRAM
generation needed. We use **`sky130_sram_1kbyte_1rw1r_8x1024_8`** (1024 words × 8
bits). All four views exist; their paths, geometry, and the exact port map are
recorded in [`docs/info.md`](docs/info.md) and [`src/PROVENANCE.md`](src/PROVENANCE.md).
The macro is **455.3 × 446.46 µm ≈ 203,316 µm² ≈ 12.7 TT 1×1 tiles** — a single
macro is multi-tile (expected; tile-fit is *not* a gate here).

## B — design + config

`tt_um_sram_demo` is a byte-wide memory window over the macro's RW port: write a
byte to an address, read it back, over the TT pins (`ui_in`=din, `uio_in[3:0]`=addr,
`uio_in[4]`=we, `uio_in[5]`=en, `uo_out`=dout). The macro's 10-bit address is
windowed to the low 4 bits here. Two macro Verilog views are carried:

- `src/sky130_sram_1kbyte_1rw1r_8x1024_8.v` — a clean **behavioral sim model**
  (functionally identical to the macro) used by cocotb;
- `src/sky130_sram_1kbyte_1rw1r_8x1024_8_blackbox.v` — a ports-only **black-box
  stub** (`(* blackbox *)`) for synthesis/hardening.

`config.yaml` wires the macro via the LibreLane 3.x **`MACROS`** dict (GDS + LEF +
LIB + fixed-location instance), enables **PDN-over-macro**
(`PDN_CONNECT_MACROS_TO_GRID`) and a **macro halo** (`FP_MACRO_{H,V}_HALO`), and
sizes the floorplan (`560×560`) to contain the macro + halo. Key *names* are
verified against a real 3.0.4 resolved config; the placement/PDN *values* are
tuned on the runner during C.

## C — signoff (DEFERRED: runner)

`mandalathread harden` to DRC 0 / **LVS pass with the macro as a black box** /
antenna 0, then measure die area + tile count. Needs LibreLane (no nix here).

## D — harness extension (`src/mandalathread/`)

This order explicitly authorizes harness work. Landed:

- `ingest.py` — surfaces **macro presence + macro area** (metric
  `design__instance__count__macros` / `design__instance__area__macros`, with a
  resolved-`MACROS` fallback) onto `Area.macro_count` / `Area.macro_area_um2`.
- `tiles.py` — `tile_report()` / `tiles_needed()` account for **macro area** so a
  macro-dominated die is reported honestly (macro fraction, tiles needed).
- `patterns.py` — a **macro-aware recipe** (`macro_halo_relief`): fires when a
  macro is present *and* the run congests, proposing a wider macro halo +
  PDN-over-macro.
- `tests/fixtures/sram_{metrics,resolved}.json` + unit tests in
  `test_ingest.py` / `test_tiles.py` / `test_patterns.py`; full `pytest -q` green.

## Testbench

`test/test_sram_demo.py` (cocotb): write-then-read, multiple addresses, overwrite,
and reset behavior — against the behavioral macro model. 4/4 pass.

## Out of scope

Multi-macro arrays, custom/analog macros, full Ibex/VexRiscv integration (this arc
is the *gate* to them), and multi-PDK macro flows — future arcs.
