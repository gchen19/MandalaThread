# SRAM macro integration — capability arc (scoped work order)

**Status:** SIGNOFF BLOCKED — precise blocker filed (A+B+D done; macro flow advanced through placement/PDN/STA, aborts at `repair_design` on the macro `.lib` 40 ps `max_transition`; O-0, 2026-06-20 — see "O-0 frontier blocker" below) · **Design dir:** designs/sram_demo/ · **Depends on:** 08-serv-riscv (motivating consumer) · **Est. tiles:** multi (macro alone ~12.7 tiles) · **Loop:** ralph (multi-run arc) · **Touches harness:** yes (src/mandalathread/)

## Goal

Get **one** design that instantiates a **single SKY130 SRAM macro** through LibreLane to a
**CLEAN signoff** — the macro physically placed, the PDN drawn over/around it, the design
routed, and **LVS passing WITH the macro present as a black-box cell** (DRC 0, antenna 0,
setup met) — **AND** extend MandalaThread so a macro-bearing run is correctly **ingested,
classified, tile-fit-checked, and has at least one macro-aware fix recipe**.

This is the deliberate capability investment from `docs/toy-problems.md`: SKY130 **SRAM
macros are the single biggest untested gap** (everything so far is standard-cell-only).
Proving the single-macro flow + harness support is the **gate to Ibex/VexRiscv-class cores**
and to any accelerator with on-chip memory. The RTL is intentionally trivial — the point is
the *macro flow capability*, not the logic.

This order is the **frontier**. Unlike the peripheral orders, it touches the harness
(`src/mandalathread/`). It will likely span **several ralph-loop runs**; it is framed as four
**independently completable sub-deliverables** so the loop can finish one per run.

## Sub-deliverables

Each is independently completable — finish A before B before C (they're a physical
dependency chain), but **D (harness) can proceed in parallel** against a metrics fixture
once A has identified the macro's port/area shape.

- **A. Macro availability** *(honest investigation — may require generating/fetching)* —
  determine what SRAM macro is actually usable with the **installed LibreLane 3.0.4 +
  sky130A** (under `~/librelane` and `~/.ciel`). Two candidate sources:
  (1) a **packaged `sky130_sram_*` macro set** (e.g. the `sky130_sram_macros` GDS/LEF/LIB/
  Verilog-blackbox views shipped/vendored with the PDK or OpenLane), or (2) an
  **OpenRAM-generated** macro. Record findings — which exists, where its **GDS/LEF/LIB/
  Verilog-blackbox** views live, the macro name, port map, and word×bit geometry — in
  `docs/info.md`. **Be candid** if generation is needed and non-trivial, or if the installed
  LibreLane can't consume the available views.
- **B. Design + config** — a minimal RTL block (a **memory-backed FIFO** or a
  **register-file-ish wrapper**) instantiating the macro; `config.yaml` wiring
  `EXTRA_VERILOG` (the black-box module), `EXTRA_LEFS`, `EXTRA_GDS`, **macro placement**
  (instantiation + fixed location), **PDN over/around the macro**, and any **CTS/route
  exclusions** the macro needs.
- **C. Signoff** — harden to **DRC 0 / LVS pass (with the macro as a black box) / antenna
  0**; measure **die area** and **tile count**.
- **D. Harness extension** — `ingest.py` surfaces **macro presence + macro area**;
  `tiles.py` **accounts for macro area** in tile-fit; `patterns.py` adds a **macro-aware
  recipe** (macro-halo / PDN / placement relief for macro-induced congestion or routing
  failure); **unit tests** in `tests/` against a macro-bearing run fixture; **all existing
  pytest stays green**.

## Definition of Done

*Local DoD (inherited from `docs/work/README.md` — a session can finish these without hardware):*
- [x] `src/tt_um_sram_demo.v` (wrapper) + the macro **black-box** stub lint clean: `iverilog -Wall -g2012` (`verilator --lint-only` DEFERRED: runner).
- [x] `test/test_sram_demo.py` covers the listed cases; all 4 pass (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written (`docs/info.md` records the macro investigation, sub-deliverable A).
- [x] `.venv/bin/pytest -q` still green (129 passed, incl. 7 new macro tests — no regression).

*Signoff DoD (O-0 2026-06-20 — PRECISE BLOCKER FILED, an acceptable frontier outcome per the arc):*
- [ ] `mandalathread harden` → clean signoff: DRC 0, **LVS pass WITH the macro**, antenna 0. — **BLOCKED at `repair_design`** (see below). Everything *up to* repair works: config validation, lint, set-power-connections, macro placement, PDN-over-macro, global placement, power-grid check, STA.
- [x] tile-fit: tile count **recorded** — `DIE_AREA [0,0,560,560]` = 313600 µm² ≈ **19.6 1×1 tiles** (the 455×446 µm macro alone is ~12.7); `fits_tt_tile` at 1×1 → False (asserted in `tests/test_signoff_fixtures.py`). Tile-fit is not a gate here.

> **O-0 frontier blocker (2026-06-20): macro-lib `max_transition` vs OpenROAD `repair_design`.**
> The harden now gets *much* further than "deferred" — four real config/RTL fixes were needed
> and applied, and the flow runs cleanly through macro placement (17), PDN-over-macro (21),
> global placement (28), power-grid check (30) and STA (31). It then aborts at
> **`32-openroad-repairdesignpostgpl`** with:
>
> ```
> [ERROR RSZ-0090] Max transition time from SDC is 0.040ns.
>                  Best achievable transition time is 0.043ns with a load of 0.01pF
> ```
>
> **Root cause:** the packaged macro's `.lib`
> (`sky130_sram_1kbyte_1rw1r_8x1024_8_TT_1p8V_25C.lib`) declares `max_transition: 0.04` (40 ps)
> on its pins. OpenROAD's resizer treats that as a hard target and aborts because no standard
> cell can drive the macro input faster than ~43 ps at minimum load. **This is a tool-vs-PDK
> constraint conflict, not an RTL bug.**
>
> **Tried and ruled out (in-session):** (a) `set_max_transition` relaxation in a custom
> `PNR_SDC_FILE` — OpenSTA rejects pin objects ("unsupported object type Pin"); (b)
> `set_dont_touch` in the SDC — not a legal SDC command; (c) `RSZ_DONT_TOUCH_RX`/`_LIST`
> marking the macro instance + its nets — `repair_design` still *reports* the violation and
> aborts (dont_touch suppresses modification, not the error). The fix needs one of: a corner
> `.lib` whose macro `max_transition` is widened, or an OpenROAD knob to downgrade RSZ-0090 to a
> warning — neither is a clean LibreLane 3.0.4 config option. **Gate to Ibex/VexRiscv-class
> cores remains; revisit when the macro slew constraint can be relaxed at the lib/tool level.**
>
> The four fixes that *did* land (all real, kept in-tree): macro paths `$PDK_ROOT/...` →
> `pdk_dir::...` (LibreLane doesn't shell-expand `$PDK_ROOT` in macro path strings); macro
> power pins wired to named `VPWR`/`VGND` nets instead of `1'b1`/`1'b0` literals (fixes verilator
> PORTSHORT *and* the set-power-connections `KeyError: '1'`); a faithful-copy `PNR_SDC_FILE`.

*Per-sub-deliverable DoD (the macro flow + harness support is the point of this order):*
- [x] **A** — SRAM macro **identified**: packaged `sky130_sram_1kbyte_1rw1r_8x1024_8` ships with the
      installed sky130A PDK (no OpenRAM generation needed); GDS/LEF/LIB/SPICE/Verilog views located;
      name, port map, geometry (1024×8, 455.3×446.46µm ≈ 12.7 tiles) recorded in `docs/info.md` + `src/PROVENANCE.md`.
- [x] **B** — `config.yaml` wires the macro via the 3.x **`MACROS`** dict (GDS+LEF+LIB+fixed-location
      instance) + a ports-only blackbox (`nl`), enables **PDN-over-macro** (`PDN_CONNECT_MACROS_TO_GRID`)
      and a **macro halo** (`FP_MACRO_{H,V}_HALO`); key names verified vs a real 3.0.4 resolved config.
- [ ] **C** — **clean signoff WITH the macro** + die area/tile count measured. — **BLOCKED** at `repair_design` (RSZ-0090 macro-lib slew); die/tile recorded (≈19.6 tiles). See "O-0 frontier blocker" above.
- [x] **D** — `ingest.py` surfaces macro presence/area (`Area.macro_count`/`macro_area_um2`); `tiles.py`
      `tile_report`/`tiles_needed` account for macro area; `patterns.py` has the `macro_halo_relief`
      recipe; **7 new unit tests pass**; **full `pytest -q` green (129)**.

## Interface / design notes

- **Keep the RTL minimal.** A memory-backed FIFO (write port + read port over the TT pins,
  depth = a few macro words) or a tiny register-file wrapper is enough. The wrapper still
  uses the fixed Tiny Tapeout port list (`ui_in`/`uo_out`/`uio_*`/`ena`/`clk`/`rst_n` — see
  `docs/work/README.md`); tie off unused inputs. The macro's data width almost certainly
  exceeds 8 TT I/O bits, so **serialize/window** accesses through the pins (address + nibble
  at a time). Functional correctness in cocotb only needs the wrapper logic plus a
  **behavioral model** of the macro for simulation.
- **Black-boxing.** In simulation the macro is a behavioral Verilog model; in hardening the
  macro is a **black box** — its `.v` declares the module's ports with **no body**
  (`EXTRA_VERILOG`), and its physical reality comes from the macro **LEF** (abstract) + **GDS**
  (layout). LVS treats it as a black-box cell (it has its own LIB/SPICE). Document the macro's
  **exact port map** (clock(s), CSB/web/wmask, addr bus, din/dout bus, and active-low
  polarity) in `docs/info.md` and keep the wrapper's instantiation matching it bit-for-bit.
- **Tile fit is NOT a gate here.** A single SRAM macro likely **does not fit a TT 1×1 tile**
  — that is fine and expected. The goal is the **macro flow capability**, not tile fit.
  Record the tile count anyway (sub-deliverable C, via `tiles.py`).

## Implementation tasks

Ordered, grouped A→D. Finish one sub-deliverable per loop run; check boxes in-place.

**A. Macro availability (investigated — ANSWERED):**
- [x] Inspected the installed PDK: `~/.ciel/ciel/sky130/versions/8afc8346…/sky130A/libs.ref/sky130_sram_macros/` ships packaged `sky130_sram_*` macros (GDS/LEF/LIB/SPICE/Verilog). Paths recorded.
- [x] Verified macro/PDN config var names against a real 3.0.4 resolved config (`tests/fixtures/spm_resolved.json`) — `MACROS`, `PDN_CONNECT_MACROS_TO_GRID`, `FP_MACRO_{H,V}_HALO`, etc.
- [x] Source decided: **packaged `sky130_sram_macros`** — `sky130_sram_1kbyte_1rw1r_8x1024_8`. **No OpenRAM generation needed.**
- [x] (Generation not required.)
- [x] Findings in `docs/info.md`: macro name, geometry (1024×8, 455.3×446.46µm), four view paths, full port map.

**B. Design + config:**
- [x] Scaffolded `designs/sram_demo/` mirroring the PWM template.
- [x] Wrapper `src/tt_um_sram_demo.v` (byte-wide memory window) instantiating the macro by its real
      port map; **behavioral sim model** + ports-only **black-box stub** carried in `src/`.
- [x] `test/test_sram_demo.py` (cocotb) + `test/Makefile`: write-then-read, multiple addresses,
      overwrite, reset → `results.xml`.
- [x] Lint clean (`iverilog -Wall`; `verilator --lint-only` DEFERRED: runner) and `mandalathread verify` green.
- [x] `config.yaml`: `DESIGN_NAME`, `VERILOG_FILES` (wrapper only), macro via **`MACROS`** (gds/lef/lib +
      blackbox `nl` + fixed-location instance), **PDN-over-macro** (`PDN_CONNECT_MACROS_TO_GRID`) +
      **macro halo** (`FP_MACRO_{H,V}_HALO`). Keys verified vs the 3.0.4 resolved config; recorded in
      `docs/librelane-api-notes.md`. (Exact placement/PDN *values* tuned on the runner.)
- [x] Sized `DIE_AREA` to `560×560` to contain the macro + halo (exceeds a 1×1 tile — expected).

**C. Signoff (O-0 2026-06-20, in-session — PRECISE BLOCKER FILED; see "O-0 frontier blocker" above):**
- [x] `mandalathread harden designs/sram_demo/config.yaml ...` run in-session; advanced through placement/PDN/STA.
- [x] Iterated on **macro-specific** failures and **fixed four real ones**: (1) macro view paths
      `$PDK_ROOT/...` → `pdk_dir::...` (LibreLane doesn't shell-expand `$PDK_ROOT` in macro strings);
      (2) verilator PORTSHORT on the macro power pins → wire `vccd1`/`vssd1` to named `VPWR`/`VGND` nets;
      (3) `set-power-connections` `KeyError: '1'` → same named-net fix (constant bit had no net name);
      (4) added a faithful-copy `PNR_SDC_FILE`.
- [ ] Confirm CLEAN: DRC 0 / LVS pass (with macro) / antenna 0 / setup met. — **BLOCKED** at
      `repair_design` (RSZ-0090: macro `.lib` 40 ps `max_transition` unachievable). Precise blocker filed above.
- [x] `mandalathread metrics`/`classify designs/sram_demo --latest`: not reachable (flow aborts pre-metrics);
      die area + tile count recorded from config (313600 µm² ≈ 19.6 tiles).

**D. Harness extension (`src/mandalathread/` — this order explicitly authorizes harness work):**
- [x] `ingest.py`: surfaces **macro presence + macro area** (`design__instance__count__macros` /
      `design__instance__area__macros` metrics, resolved-`MACROS` fallback) onto `Area.macro_count` /
      `Area.macro_area_um2` (new fields in `models.py`). Structured surfaces, no log scraping.
- [x] `tiles.py`: `tile_report()` + `tiles_needed()` account for **macro area** (macro fraction,
      tiles-needed) so a macro-dominated die is reported honestly.
- [x] `patterns.py`: **`macro_halo_relief`** recipe — detector = macro present + congestion;
      proposer widens `FP_MACRO_{H,V}_HALO` + `PDN_CONNECT_MACROS_TO_GRID`; `validated_pdks` default.
- [x] Added a **macro-bearing run fixture** (`tests/fixtures/sram_metrics.json` + `sram_resolved.json`,
      mirroring the spm pair).
- [x] Added unit tests: `test_ingest.py` (macro presence/area), `test_tiles.py` (macro area in
      tile-fit), `test_patterns.py` (macro recipe fires on the fixture, silent on a macro-free run).
- [x] `.venv/bin/pytest -q` **fully green (129)** — no regression.

## Risks / honesty notes

- **Macro availability is unverified.** Whether a usable `sky130_sram_*` macro ships with the
  installed sky130A / LibreLane 3.0.4 is **not yet known** — sub-deliverable A is a genuine
  investigation. If no packaged macro is consumable, **OpenRAM generation may be required**,
  which is **non-trivial** (its own toolchain, config, and PDK plumbing) and may itself span a
  loop run.
- **Macro PDN + placement is the hardest part of the open flow.** Drawing the power grid
  over/around a hard macro, honoring its power pins and keepout/halo, and getting the router
  through is where macro flows most often fail. Budget the most iteration here.
- **LVS-with-macro is finicky.** The macro must be on the LVS path as a black box with the
  right LIB/SPICE; a missing or mismatched view yields confusing LVS errors unrelated to the
  wrapper logic.
- **This arc may legitimately take several loop runs.** Treat A, B, C, D as a multi-run arc;
  finishing one sub-deliverable per run is success.
- **It may surface a LibreLane-version limit.** It is an acceptable, honest outcome to find
  that the full macro flow needs a **newer LibreLane** than 3.0.4 — record that finding in
  `docs/info.md` rather than forcing a broken flow.

## Out of scope (future arcs)

- **Multi-macro arrays / banked memories** — this arc proves the **single-macro** flow only.
- **Custom or analog macros** — only a standard SKY130 digital SRAM macro here.
- **Full Ibex / VexRiscv integration** — this arc is the **gate** to Ibex, not Ibex itself;
  the real-core integration is a **follow-on** once this single-macro flow + harness support
  is green.
- **Live multi-PDK macro flow** (GF180/IHP SRAM macros) — sky130 only here.

## References

- `docs/toy-problems.md` — the SRAM-macro gap ("single biggest untested gap"; gate to Ibex-class cores).
- `docs/librelane-api-notes.md` — VERIFIED LibreLane 3.0.4 facts; verify new macro/PDN config keys here and record them back.
- `src/mandalathread/ingest.py` · `src/mandalathread/tiles.py` · `src/mandalathread/patterns.py` — the harness modules sub-deliverable D extends.
- LibreLane macro / PDN documentation (under `~/librelane`) — `EXTRA_LEFS`/`EXTRA_GDS`/`EXTRA_VERILOG`, macro placement, and PDN-over-macro keys (verify against the installed 3.0.4).
- Runbook + shared conventions: `docs/work/README.md` (inherited Local + Signoff DoD, file layout, commands).
