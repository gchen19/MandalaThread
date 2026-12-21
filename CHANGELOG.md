# Changelog

All notable changes to MandalaThread are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once it reaches
`1.0.0` (pre-1.0, minor/patch semantics are best-effort).

## [Unreleased]

### Added
- `mandalathread diagnose <run_dir>`: explains a failed LibreLane run from the run directory
  alone (stopped step, failed signoff checks with the config var that controls each, failing
  tool tail and log path, recipe-proposed config change). `--format markdown` and `--github`
  (annotation + `$GITHUB_STEP_SUMMARY`) for CI. Exit 0 clean / 1 failed / 2 not a run.

### Changed
- **Renamed the project from TapeWright to MandalaThread.** The repository is now
  `gchen19/MandalaThread` (the old URL redirects). The Python package is `mandalathread`
  (`src/mandalathread/`, `import mandalathread`), the console scripts are `mandalathread` and
  `mandalathread-mcp`, the MCP server id and `mandalathread://` resource scheme follow, and the
  environment variables are `MANDALATHREAD_ROOT`, `MANDALATHREAD_GATE_REPOS` and
  `MANDALATHREAD_LIBRELANE_SRC`. Per-design state moves from `.tapewright/` to
  `.mandalathread/`, generated configs are `config.mandalathread.*.json`, LibreLane step ids are
  `MandalaThread.*`, and custom metrics use the `mandalathread__` prefix; existing local
  `.tapewright/` history and older runs' `tapewright__*` metrics are not read under the new
  names. The spec is now `mandalathread-spec.md`. Entries for 0.2.0 and earlier keep the old
  name as history.
- NOTICE now lists the third-party RTL and firmware vendored into example designs
  (PicoRV32, SERV, FreeRTOS Kernel) and their licences.
- CI and `ops/nix-reinstall.sh` find the toolchain and the runner service from the
  runner's own environment instead of a hard-coded home directory and hostname.

### Fixed
- Pin `mcp<2` in the `mcp` extra: mcp 2.0 removed `mcp.server.fastmcp`, so a fresh
  `pip install -e ".[mcp]"` produced a `mandalathread-mcp` that could not start.

### Security
- `mandalathread-mcp` confines every served path argument and `mandalathread://` resource
  path to a workspace root (`MANDALATHREAD_ROOT`, default the server's starting
  directory), and `tt_gate_trigger` dispatches only to repos listed in
  `MANDALATHREAD_GATE_REPOS`; with none listed it dispatches nowhere. Library and CLI
  callers are unchanged.

## [0.2.0] — 2026-06-21

Post-roadmap work landed since **0.1.0**: a **peripheral / IP design library** that
exercises previously-untested I/O and integration paths (bidirectional tristate,
open-drain, multi-clock generation, third-party RTL vendoring, a hardened SRAM macro),
plus the optional **backlog arcs** (release/first-silicon/multi-PDK/analog) and signoff
infrastructure hardening. The harness itself (`src/tapewright`) is unchanged except for
the signoff diagnostics fix below.

**Reproducibility pins** (per [`RELEASING.md`](RELEASING.md)): silicon-relevant artifacts
continue to use LibreLane **3.0.4** (nix-eda) and PDK **SKY130A** (ciel); only sky130 is
`validated` (see D-010). Designs reaching their **Local DoD** are verified with cocotb on
Icarus Verilog (`SIM=icarus`) in the sandbox; live LibreLane hardening of any new design
(notably the SRAM macro, work order 09 sub-deliverable C) is **deferred to the runner**.

### Added
- **Peripheral / IP design library** under `designs/` — each design carries RTL, a
  cocotb testbench (green on Icarus), a `config.yaml`, and a `yaml_version: 6`
  `info.yaml`, and each is driven to its **Local DoD**:
  - **UART** (`designs/uart/`, work order 01): 8N1 with independent TX and a
    16×-oversampling RX (double-FF sync, start-detect → mid-bit sample → stop check);
    cocotb 4/4 (TX timing, RX waveform, loopback, framing-error injection).
  - **SPI** (`designs/spi/`, work order 02): runtime-configurable dual-role 8-bit
    master/slave, MSB-first, all four CPOL/CPHA modes; **dynamic MISO tristate** when
    de-selected (the bidirectional-`uio` path under test); cocotb 4/4.
  - **I²C** (`designs/i2c/`, work order 03): 7-bit-address master+slave with **true
    open-drain** (lines only driven low or released, bus sensed from the resolved
    `uio_in`), ACK sampling, and clock-stretch handling; cocotb 9/9.
  - **I²S** (`designs/i2s/`, work order 04): Philips-standard TX/RX **clock master**
    (BCLK + LRCLK counter-divided from `clk`, single clock domain, no CDC); cocotb 4/4.
  - **TDM** (`designs/tdm/`, work order 05): parameterized N-slot framer/deframer
    reusing the I²S clock generator; generic over `NUM_SLOTS`/`SLOT_WIDTH` (passes at 4
    and 2 — the area-sweep companion); cocotb 3/3.
  - **PDM mic + CIC** (`designs/pdm_cic/`, work order 06): a reusable, PDK-agnostic
    `cic_decimator.v` (Hogenauer bit-growth sizing) and a first consumer that divides
    `pdm_clk` from `clk`; cocotb 5/5 (DC gain, low-frequency tracking, no-overflow).
  - **First-order Δ-Σ ADC** (`designs/ds_adc/`, work order 07): a digital-only on-chip
    delta-sigma ADC (1-bit comparator-in / feedback-out pins, external RC loop filter)
    **reusing `cic_decimator.v` verbatim** with compile-time OSR presets; cocotb 3/3.
  - **SERV RV32I** (`designs/serv_riscv/`, work order 08): the RISC-V on-ramp — Olof
    Kindgren's **SERV** (ISC) vendored verbatim into `src/serv/` at a pinned commit
    (provenance recorded), wrapped with on-chip ROM firmware and GPIO MMIO; the first
    design integrating silicon-proven third-party RTL.
  - **SRAM macro** (`designs/sram_demo/`, work order 09): a byte-wide window wrapping the
    sky130A-packaged `sky130_sram_1kbyte_1rw1r_8x1024_8` OpenRAM macro via the LibreLane
    3.x `MACROS` dict; sub-deliverables A (macro investigation), B (design + config), and
    D (the **one order that touches `src/tapewright/`**, explicitly authorized) landed;
    cocotb 4/4. Live hardening with the macro (C) is deferred to the runner.
- **Optional backlog arcs** (`docs/backlog.md`), each scoped and either delivered or
  staged with its blocker declared:
  - **Arc 5 — release hygiene:** the **0.1.0** CHANGELOG backfill (P1–P4) and version cut.
  - **Arc 1 — first silicon:** `docs/arc1-first-silicon.md` runbook (verified `tt-submit`
    + closure path); web-app submit/payment remain the human gate (deadline 2026-09-07).
  - **Arc 2 — live multi-PDK validation:** staged validation harness + golden scaffolding
    (`docs/multi-pdk-validation.md`); the live GF180/IHP flag flip stays runner-gated.
  - **Arc 4 — analog/MS/RF:** ADR **D-011** (`docs/mixed-signal-analog-rf.md`) deciding
    analog as an opt-in *assist* extension (never auto-layout).
- **Ralph-loop work-order launchers** (`docs/work/`): the nine sequenced work orders and
  ready-to-fire `/ralph-loop` launchers (`docs/work/RUN.md`) used to drive the library.

### Changed
- **README** refreshed for the post-0.1.0 state — the four post-roadmap arcs, the
  peripheral design library, the updated test count, and the gate green on **stock
  GitHub-hosted** runners (Tiny Tapeout's default).

### Fixed
- **Signoff reaches the toolchain again:** `ops/nix-reinstall.sh` performs a durable
  Determinate **multi-user** nix install (systemd-managed daemon, store in the host root
  namespace; refuses to run from a sandbox mount namespace) and configures the FOSSi
  Foundation binary cache so the EDA closure is fetched prebuilt. `tapewright harden` now
  surfaces the flow classification + captured stderr tail on failure instead of hiding it
  behind `flow_error: "unknown"`.

## [0.1.0] — 2026-06-15

Completes the post-bootstrap roadmap (Phases **P1–P4**; see [`docs/roadmap.md`](docs/roadmap.md)).
This turns the M0–M3 bootstrap into a **trustworthy, observable, judgment-driven** loop that
**optimizes** rather than merely closes, **verifies RTL first**, and spans **multiple PDKs**
and a richer **MCP** surface.

**Reproducibility pins** (per [`RELEASING.md`](RELEASING.md)): silicon-relevant artifacts use
LibreLane **3.0.4** (nix-eda) and PDK **SKY130A** (ciel). The GF180MCU and IHP SG13G2 profiles
are carried as data (`tapewright.pdk`); only sky130 is `validated` (see D-010).

### Added
- **Run + trajectory report cards (roadmap P1a):** `tapewright report` renders a visual
  report card for a run; the flow **auto-emits one at the end of every run**; iterate loops
  also get a **trajectory card** showing the per-iteration metric path. Covered by
  `tests/test_report.py`.
- **Typed flow-error classification → recoverable recipes (roadmap P1b):** the iterate loop
  classifies *tool/flow* errors (not just metric violations) into typed, **recoverable**
  categories and maps them to fix recipes, so a crashed step can be retried with a targeted
  change instead of aborting. Covered by `tests/test_iterate.py`.
- **Regression guard + persistent run history (roadmap P1c):** every run is recorded to a
  persistent per-design history under `.tapewright/`; `tapewright history` / `diff` expose it,
  and a **regression guard** flags a metric moving backwards across runs. Covered by
  `tests/test_guard.py` and `tests/test_history.py`.
- **Judgment layer (roadmap P2):** when the deterministic recipe table **escalates**, a
  judgment layer (LLM or heuristic) proposes a **bounded** fix for the escalation rather than
  looping or giving up — the harness differentiator. Covered by `tests/test_judgment.py`.
- **PPA optimization mode (roadmap P3a):** `tapewright optimize` runs a **Pareto sweep** that
  pushes *past* first signoff closure toward better power/performance/area, not just a passing
  run. Covered by `tests/test_optimize.py`.
- **Verification gate (roadmap P3b):** `tapewright verify` ingests a cocotb/JUnit result to
  typed pass/fail and a **pre-harden gate fails fast on broken RTL**, so a hardening run is
  never spent on a design that does not pass its testbench. Covered by `tests/test_verify.py`.
- **`tapewright tt-submit` (roadmap P4a):** scaffold a Tiny Tapeout submission bundle
  (`info.yaml`, gate-level harness, `tt-gds-action` workflow) from a design, ready to drop
  into a `ttsky-verilog-template` repo; `--pdk` emits the correct gate-level cell models.
  Covered by `tests/test_ttsubmit.py`.
- **Richer MCP surface (roadmap P4c):** run artifacts as MCP **resources** —
  `tapewright://report/{path}` (a run's Markdown report card; new
  `report.report_card_markdown`) and `tapewright://gds-preview/{path}` (the layout
  PNG, `image/png`); both take a percent-encoded run-dir path. New **`compare_runs`**
  tool (typed metric delta, wrapping `history.diff_runs`), an **`explain_violation`**
  MCP prompt (root-cause brief + bounded-fix ask, `kind`-filterable), and best-effort
  **`tt_gate_status`** / **`tt_gate_trigger`** tools (via `gh`). Covered by
  `tests/test_mcp_server.py`.
- **Multi-PDK support (roadmap P4b):** `tapewright.pdk` — a `PdkProfile` registry
  (sky130 / gf180mcu / ihp-sg13g2) capturing the LibreLane `PDK` values per family,
  the std-cell library, the gate-level cell models, and a `validated` flag. Recipes
  in `patterns.py` now carry `validated_pdks` and surface (never block) a PDK
  warning when applied off their proven PDK. New `tapewright pdk` CLI verb and
  `pdk_profiles` MCP tool; `classify` / `classify_run` expose `pdk_warnings`;
  `tt-submit --pdk` emits the correct gate-level cell models per PDK (was hardcoded
  sky130). New `designs/gf180_demo/` shows a GF180 design closing through the same
  loop (`test_second_pdk_converges_through_same_loop`). PDK-as-data recorded as
  **D-010**.
- **Project governance (M5):** `LICENSE` (Apache-2.0), `NOTICE`, `CONTRIBUTING.md`
  (DCO + dev setup), `GOVERNANCE.md`, `CLA.md` (individual + entity), `TRADEMARKS.md`,
  `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1 by reference), and `SECURITY.md`.
- **Release process (M5):** `RELEASING.md` documenting semantic-versioned tags,
  reproducible toolchain/PDK pinning (nix-eda + ciel), and this changelog.
- **Congestion iterate demo (M4):** `designs/congestion_demo/` — a routing-dense
  dot-product MAC (`dotprod4.v`) and a congestion-prone config that exercises the
  `congestion_lower_util` recipe live (achieved util stepped 87.8% → 81.6% → 75.3%
  before escalating a co-occurring large setup gap to judgment).
- **Tiny Tapeout gate-level harness (M4):** staged `tb.v`, `test.py`, and `Makefile`
  under `designs/tt_um_tapewright_pwm/tt-submission/test/` (ported from the RTL
  cocotb test to the `tt-gds-action` `gl_test` format), plus a `yaml_version: 6`
  flat-pinout `info.yaml`, ready to drop into a `ttsky-verilog-template` repo.
- Unit test for congestion → clean convergence in `tests/test_iterate.py`.

### Changed
- `pyproject.toml`: added project URLs, classifiers, and explicit license-file
  metadata for a reproducible, publishable release.
- `docs/decisions.md`: **O-B resolved** — target PDK for the first physical tapeout
  is SKY130 via Tiny Tapeout `TTSKY26c` (deadline 2026-09-07); recorded as D-009.

## [0.0.1] — 2026-06-13

Initial bootstrap. M0–M3 complete; M4 first Tiny Tapeout tile hardened to clean
signoff.

### Added
- Core `tapewright` package: `models`, `ingest`, `config`, `patterns`, `iterate`,
  `flow`, `verify`, `steps`, `tiles`, `mcp_server`, `cli`.
- LibreLane 3.0.4 + SKY130A toolchain bring-up (nix-eda + ciel); `--smoke-test`
  and `spm` run end-to-end to clean signoff.
- Typed metrics ingest from real LibreLane `metrics.json` (METRICS 2.1); pattern
  fix-recipe table + outcome classifier; closed iterate loop driving live LibreLane.
- MCP server (8 tools) + CLI (`version`, `metrics`, `classify`, `verify`, `harden`,
  `iterate`).
- First silicon target `tt_um_tapewright_pwm` (8-bit PWM tile) hardened clean,
  fits a 1×1 Tiny Tapeout tile; cocotb RTL test passes on Verilator.
- `tt-gds-action@ttsky26c` submission gate captured under
  `designs/tt_um_tapewright_pwm/tt-submission/`.
- Harness CI (`.github/workflows/ci.yml`) running the pytest suite.

[Unreleased]: https://github.com/gchen19/MandalaThread/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/gchen19/MandalaThread/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/gchen19/MandalaThread/compare/v0.0.1...v0.1.0
[0.0.1]: https://github.com/gchen19/MandalaThread/releases/tag/v0.0.1
