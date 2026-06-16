# SRAM macro integration — capability arc (scoped work order)

**Status:** NOT STARTED · **Design dir:** designs/sram_demo/ · **Depends on:** 08-serv-riscv (motivating consumer) · **Est. tiles:** multi (measure) · **Loop:** ralph (multi-run arc) · **Touches harness:** yes (src/tapewright/)

## Goal

Get **one** design that instantiates a **single SKY130 SRAM macro** through LibreLane to a
**CLEAN signoff** — the macro physically placed, the PDN drawn over/around it, the design
routed, and **LVS passing WITH the macro present as a black-box cell** (DRC 0, antenna 0,
setup met) — **AND** extend TapeWright so a macro-bearing run is correctly **ingested,
classified, tile-fit-checked, and has at least one macro-aware fix recipe**.

This is the deliberate capability investment from `docs/toy-problems.md`: SKY130 **SRAM
macros are the single biggest untested gap** (everything so far is standard-cell-only).
Proving the single-macro flow + harness support is the **gate to Ibex/VexRiscv-class cores**
and to any accelerator with on-chip memory. The RTL is intentionally trivial — the point is
the *macro flow capability*, not the logic.

This order is the **frontier**. Unlike the peripheral orders, it touches the harness
(`src/tapewright/`). It will likely span **several ralph-loop runs**; it is framed as four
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
- [ ] `src/<top>.v` (wrapper) + the macro **black-box** module lint clean: `verilator --lint-only -Wall`.
- [ ] `test/test_sram_demo.py` covers the listed cases; all pass; `tapewright verify` → pass.
- [ ] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [ ] `README.md` + `docs/info.md` written (and `docs/info.md` records the macro investigation, sub-deliverable A).
- [ ] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (inherited — may defer to the self-hosted runner):*
- [ ] `tapewright harden` → clean signoff: DRC 0, **LVS pass WITH the macro**, antenna 0.
- [ ] tile-fit: `fits_tt_tile` evaluated; tile count **recorded** (may exceed 1×1 — that's allowed here).

*Per-sub-deliverable DoD (the macro flow + harness support is the point of this order):*
- [ ] **A** — SRAM macro **identified**; GDS/LEF/LIB/Verilog-blackbox views **located or generated**; macro name, port map, geometry recorded in `docs/info.md`.
- [ ] **B** — `config.yaml` wires the macro **LEF + GDS + Verilog blackbox** (`EXTRA_LEFS`/`EXTRA_GDS`/`EXTRA_VERILOG`) and configures **PDN-over-macro + macro placement** (and CTS/route exclusions if needed).
- [ ] **C** — **clean signoff WITH the macro** (DRC 0 / LVS pass / antenna 0 / setup met); **die area + tile count measured**.
- [ ] **D** — `ingest.py` surfaces macro presence/area; `tiles.py` accounts for macro area; `patterns.py` has a macro-aware recipe; **new unit tests pass**; **full `pytest -q` green**.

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

**A. Macro availability (investigate first — do not scaffold until A is answered):**
- [ ] Inspect the installed PDK for shipped SRAM views: search `~/.ciel/ciel/sky130/versions/<hash>/` for `sky130_sram_*` GDS/LEF/LIB and any `*.v` blackbox; record paths.
- [ ] Inspect `~/librelane` (LibreLane 3.0.4) for macro/SRAM examples, docs, or a packaged `sram`/`spm`-with-macro flow; check what macro config keys it documents (`Flow.get_all_config_variables()`).
- [ ] Decide the source: **packaged `sky130_sram_macros`** (preferred — no generation) **vs OpenRAM-generated** (fallback; note the OpenRAM toolchain + effort if needed).
- [ ] If generation is unavoidable: scope the OpenRAM run (config, PDK, output views) and **flag honestly** that this may overrun one loop run.
- [ ] Write up findings in `docs/info.md`: macro name, geometry (words × bits), the four view paths (GDS/LEF/LIB/Verilog-blackbox), and the **port map**.

**B. Design + config:**
- [ ] Scaffold `designs/sram_demo/` mirroring `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src/, test/, README.md, docs/info.md).
- [ ] Write the wrapper RTL `src/tt_um_sram_demo.v` (FIFO or regfile-ish) instantiating the macro by its real port map; add a **behavioral macro model** for sim and a **black-box stub** (ports-only) for hardening.
- [ ] Write `test/test_sram_demo.py` (cocotb, SIM=verilator) + `test/Makefile` (copy PWM's, swap names): write-then-read, address wrap, reset behavior; → `results.xml`.
- [ ] Lint clean (`verilator --lint-only -Wall`) and `tapewright verify` green.
- [ ] Author `config.yaml`: `DESIGN_NAME`, `VERILOG_FILES` (wrapper only), `EXTRA_VERILOG` (black-box), `EXTRA_LEFS`, `EXTRA_GDS`, the macro **placement** key (fixed instance location), **PDN-over-macro** keys, and any **CTS/routing exclusion** keys. **Verify every macro/PDN key against the installed LibreLane 3.0.4** (`Flow.get_all_config_variables()`) and against `docs/librelane-api-notes.md`; record any newly-verified keys back into that notes file.
- [ ] Size `DIE_AREA`/floorplan to contain the macro + a routing halo (will exceed a 1×1 tile — expected).

**C. Signoff (defer to runner if host nix is flaky — see memory `tt-gate-local-runner`):**
- [ ] `tapewright harden designs/sram_demo/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel`.
- [ ] Iterate on **macro-specific** failures: macro placement legality, **PDN straps over the macro / macro power pins**, halo/keepout congestion, detailed-route over the macro, and **LVS with the black-box macro** (its LIB/SPICE must be on the LVS path).
- [ ] Confirm CLEAN: DRC 0 / LVS pass (with macro) / antenna 0 / setup met.
- [ ] `tapewright metrics designs/sram_demo --latest` and `tapewright classify designs/sram_demo --latest`; record **die area + tile count**.

**D. Harness extension (`src/tapewright/` — this order explicitly authorizes harness work):**
- [ ] `ingest.py`: surface **macro presence + macro area** from the run (e.g. count of placed macros / macro area metric or parsing the resolved config's `EXTRA_*`/macro keys); thread it onto the typed model (add a field to `models.py` if needed). Prefer LibreLane's structured surfaces over log scraping (D-002).
- [ ] `tiles.py`: make tile-fit **account for macro area** — at minimum expose macro area in `tile_utilisation`/`fits_tt_tile` reporting so a macro-bearing die is reported honestly (it will be large).
- [ ] `patterns.py`: add a **macro-aware recipe** — detector keyed on macro presence + a macro-induced symptom (congestion/route failure around the macro), proposing a conservative relief (macro **halo**/keepout, PDN-over-macro toggle, or placement relief). Mark `auto`/`validated_pdks` consistent with the existing recipes; verify any new config var names against LibreLane 3.0.4.
- [ ] Add a **macro-bearing run fixture** under `tests/fixtures/` (a `metrics.json` + `resolved.json` pair with the macro keys present, mirroring `spm_metrics.json`/`spm_resolved.json`).
- [ ] Add unit tests in `tests/`: `test_ingest.py` (macro presence/area parsed), `test_tiles.py` (macro area in tile-fit), `test_patterns.py` (macro recipe fires on the fixture, doesn't fire on a macro-free run).
- [ ] `.venv/bin/pytest -q` **fully green** (no regression of the existing suite).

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
- `src/tapewright/ingest.py` · `src/tapewright/tiles.py` · `src/tapewright/patterns.py` — the harness modules sub-deliverable D extends.
- LibreLane macro / PDN documentation (under `~/librelane`) — `EXTRA_LEFS`/`EXTRA_GDS`/`EXTRA_VERILOG`, macro placement, and PDN-over-macro keys (verify against the installed 3.0.4).
- Runbook + shared conventions: `docs/work/README.md` (inherited Local + Signoff DoD, file layout, commands).
