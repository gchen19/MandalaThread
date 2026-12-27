# Changelog

All notable changes to MandalaThread are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once it reaches
`1.0.0` (pre-1.0, minor/patch semantics are best-effort).

## Unreleased

## 0.4.0 — 2026-12-26

We put one known fault at a time into working designs, hardened them, and compared what
`diagnose` said with what we had done. These changes come from the cases it got wrong.

If a script reads the verdict: some runs that were `clean` are now `incomplete`, because nothing checked
their timing or a macro has no ground. The JSON has new keys and no key was removed.

### Added
- **`diagnose` questions your own settings first.** If a setting that you changed from its usual
  value can explain the failure (margins, `CORE_AREA`, routing adjustments and layers, cell padding,
  IO delays, clock uncertainty, obstructions, power straps, a step switched off, ...), the first fix
  is to go back, before a larger die, a slower clock or other RTL. Settings that act on the failed
  step but match no rule are listed.
- **Timing that nobody checked is no longer "clean".** The verdict is `incomplete` if registers have
  no clock, no path has a setup or hold check, a macro has no timing model at some corner, or hold was
  not analysed at a fast corner. The same holds if signoff timed a clock without its clock tree, or
  if no checked path ends in a register. A latch, a false path that covers the whole clock and a
  `set_case_analysis` that blocks the register paths are named.
- **`diagnose` says when the config has changed since the run**, and which settings, by comparing
  values and not only file times. It always shows which run it read and when that started. If such a
  run did not fail, the GitHub action says that LibreLane probably made no new one.
- **Yosys, lint, latch, disconnected-pin and routing checks name what they found**: the net, the
  module, the source line, the macro pin or the layer, instead of "see the log".
- **`diagnose` on a project without a run checks the project files.** LibreLane makes no run directory
  when it refuses a config, so there was nothing to explain. Now the error in the files is named, or a
  possible reason.
- **`preflight` checks plain LibreLane projects**: files that do not exist, a switch that is not true or
  false (`yes`, `1`), names that are not LibreLane settings, merge conflict markers, a byte order mark, and
  a `STD_CELL_LIBRARY` in the environment that belongs to another PDK. The CI doctor uses it too. It
  knows the settings of LibreLane 3.0.4 to 3.1.0.
- **`diagnose` compares with the run before**, if that is beside it in `runs/` and failed in the same
  way: which settings changed since, and what that did. A fix that asks for more of a change that did
  little goes last.
- **The CI doctor shows preflight warnings next to a run**, also one that passed, in the log, the summary
  and the annotation. A clock that does not match `info.yaml` passes every check.
- **`diagnose` names faults that every check passes.** LibreLane compares the layout with a netlist that
  it made itself, so these went through as fine: a part select beyond the width of a signal,
  `SYNTH_PARAMETERS` that differ from the source, and an old copy of a header that synthesis takes before
  the one in `VERILOG_INCLUDE_DIRS`. If `PDN_MACRO_CONNECTIONS` mixes up power and ground, the verdict
  is `incomplete`, and the right order is shown.
- **More failures have a fix**:
  - power and macros: `PDN-0185`, `PDN-0233` between two straps, unconnected macro pins, macro pins
    outside the die (`GRT-0028`), a macro instance name that is not in the netlist;
  - timing: a setup multicycle path without its hold line, a clock gated by ordinary logic, a hold miss
    too large for buffers, an error in an SDC file (with its line), `RSZ-0060`, and a `max_transition` that
    no buffer meets (`RSZ-0090`);
  - config: a routing layer of another PDK (`GRT-0005`), a top module that no source file defines (also if
    the YAML config sets `VERILOG_FILES` twice), a low `HEURISTIC_ANTENNA_THRESHOLD`, and brackets without
    a backslash or too many pins on a side in the pin order file;
  - a machine that cannot start the tool's threads.

### Changed
- Advice on `CLOCK_PERIOD` allows for input and output delays that grow with the period. Where a
  slower clock cannot help or makes it worse, it says so instead. If an SDC file sets the period, the
  advice is about that file.
- No slower clock is proposed for a path between two clocks, or where the input and output delays of
  an SDC file are far larger than the period.
- A register that the cell library cannot provide is no longer called an unreadable design.
- A signoff SDC file that is stricter than the one for place and route is named as the cause.
- The iterate loop stops and asks when a setting of yours is in doubt.
- `wns_ns` is empty, not 0, if no path was timed.
- The evidence line of a fix says "this kind of fix worked on another design that we hardened". The old
  words, "tried on a real design", read like a promise.
- `RUN_POST_GRT_RESIZER_TIMING` is no longer proposed for hold when a constraint is in doubt.

### Fixed
- A single error from a checker was left out of the output.
- Lines in `error.log` from an earlier step were given as the reason for the stop. They are now labelled
  with the step they are from.
- Error counts were taken after the list was cut, and the advice on a corner that matches nothing could
  name the wrong setting.
- More deprecated setting names are recognised when a diff is made.
- NaN and infinite numbers in a damaged run no longer stop `diagnose`, and characters that reverse
  the direction of text are removed from its output.

## 0.3.0 — 2026-12-22

The first release on PyPI, and the first under the name MandalaThread. The project is now a run
doctor for LibreLane: it explains why a hardening run failed and what can fix it.

### Added
- A release workflow: a version tag publishes to PyPI and makes a GitHub release.
- **`mandalathread diagnose <dir>`** explains a LibreLane run from its files alone: the step that
  stopped it or the checks that failed, what the tool said, and which change can work on the
  target (Tiny Tapeout, wafer.space or generic). Where the edit is a simple one it shows a diff of
  `info.yaml` or the config; it never writes to the project. Text, JSON and Markdown output.
- **A GitHub Action** (`action.yml`) that runs the doctor after a failed hardening step.
- **`mandalathread preflight <repo>`** checks a Tiny Tapeout project before hardening.
- **`mandalathread inspect`** draws a design's blocks, clocks and resets as HTML, SVG, Mermaid or
  DOT, and **`mandalathread path`** shows the worst failing timing path as text or HTML.
- **`mandalathread handoff <run>`** prepares a run for OpenROAD-MCP.
- PDK profile for `ihp-sg13cmos5l`.
- CI runs on GitHub-hosted runners only: tests on Python 3.10, 3.12 and 3.14, the action on a
  captured failure, and a full harden in LibreLane's container.
- For an LVS failure, `diagnose` names the nets that are open or shorted.

### Removed
- The CLA and the DCO sign-off. Contributions come in under Apache-2.0, per section 5 of the
  licence (D-022).
- The experimental analog helpers (`mandalathread.analog`) and `spikes/`. They are not part
  of this project any more (D-021).

### Changed
- **One model of a run.** `diagnose`, `classify`, `iterate`, the report card and the regression
  guard now share the same run state, check table and fix rules. They used to disagree.
- `classify` and the report card call a run clean only when LVS, a DRC deck, setup and hold were all
  reported and nothing failed. Hold, XOR, power grid, disconnected pin, unmapped cell and overlap
  errors used to pass unnoticed.
- `FP_CORE_UTIL` is no longer proposed when the die size is fixed; LibreLane ignores it there.
- Fix names changed: `congestion_lower_util` is `lower_core_util`, `setup_slack_resizer` is
  `setup_repair_after_routing`, `setup_relax_clock` is `relax_clock`, and
  `antenna_diode_insertion` is `antenna_heuristic_diodes`, tried after the new
  `antenna_repair_effort`. Removed: `setup_path_aware_resizer` (it made slack worse when measured),
  `macro_halo_relief`, and `congestion_hotspot_relief`, `placement_overflow_relax_util` and
  `route_congestion_relax_util` (now `lower_core_util`, `lower_density` or a fix for the target,
  depending on the run).
- `diagnose` prints text by default; use `--format json` in scripts.
- Commands that read one run accept a run, design or project directory and use the newest run in
  it, whatever its name. `--latest` is accepted and no longer needed. `diff` still needs two run
  directories.
- `harden` and `iterate` name the run directory themselves, so an older run is never read in place
  of one that failed to start. They read metrics from runs that failed a check at the end.
- **The MCP server has 14 tools** (see the README), and only `compare_runs` keeps its old name.
  Hardening runs as a background job that survives a restart of the server and can be cancelled.
  Removed: `harden` and `iterate_flow` (now `start_harden`, `start_iterate`), `mutate_config` (use
  `overrides` on `start_harden`), `classify_run`, `get_metrics`, `get_violations`,
  `propose_judgment` (now `diagnose_run`, `run_metrics`, `run_violations`), `report` (now the
  resource `mandalathread://report/{path}`), `version`, `pdk_profiles`, `optimize_flow`,
  `parse_verification`, `parse_failures_tool`, `parse_coverage_tool` (command line only), the prompt
  `explain_failure`, and `tt_gate_status` and `tt_gate_trigger` (use `gh`), and with them
  `MANDALATHREAD_GATE_REPOS` and `MANDALATHREAD_ROOT=*`. It needs `mcp` 1.19 or newer, below 2.
- **`lint`, `cdc`, `lec` and `verify` say "not checked" instead of passing** when a tool failed, a
  file was empty or a proof was not possible. `lec` and `cdc` were rewritten: a netlist with two
  drivers on a net was "proved" equivalent, for example. They exit with 2 when there is no verdict.
  `lec` takes `--netlist` and `--liberty` options, and `lint --verilog` and `cdc --verilog` take
  several files.
- `tt-submit` starts from the official Tiny Tapeout template instead of an embedded copy with an
  old shuttle tag, and refuses a project that the official checks would reject.
- Tile checks use the real tile sizes of each PDK. They assumed 160 x 100 um for all.
- **Renamed the project from TapeWright to MandalaThread.** The repository is now
  `gchen19/MandalaThread`. The Python package is `mandalathread`
  (`src/mandalathread/`, `import mandalathread`), the console scripts are `mandalathread` and
  `mandalathread-mcp`, the MCP server id and `mandalathread://` resource scheme follow, and the
  environment variable is `MANDALATHREAD_ROOT`. Per-design state moves from `.tapewright/` to
  `.mandalathread/`, generated configs are `config.mandalathread.*.json`, LibreLane step ids are
  `MandalaThread.*`, and custom metrics use the `mandalathread__` prefix; existing local
  `.tapewright/` history and older runs' `tapewright__*` metrics are not read under the new
  names. The spec is now `mandalathread-spec.md`. Entries for 0.2.0 and earlier keep the old
  name as history.
- NOTICE now lists the third-party RTL and firmware vendored into example designs
  (PicoRV32, SERV, FreeRTOS Kernel) and their licences.

### Fixed
- **A resumed run that stopped is no longer called clean.** LibreLane leaves the old `final/` in
  the directory, and `report` and `classify` took it for the result. A run that LibreLane
  itself failed is now never `clean`.
- **Security: `report` could overwrite any file of the user.** It wrote through a link named
  `report.md` or `render.png` in somebody else's run. It now replaces the link. It also no
  longer copies a linked picture from outside the run, and escapes text from the run.
- **Security: the GitHub action reads only the project.** With `repo:` set, a link could show a
  file next to the project, and in any case a file in `.git`.
- Yosys reads designs with DPI switched off, so Verilog cannot call C library functions.
- Web addresses in log text are not links in the job summary, and control characters in the
  PDK or version do not reach the terminal.
- Crafted netlists, reports, logs and config files no longer block a command for minutes.
- `lint` says "not checked" for the log of a Verilator that crashed.
- A check that fails at the end of the flow is no longer reported as an abort.
- A time limit now stops every tool that LibreLane started, also one that ignores the first signal.
- `diagnose`, `classify`, the report card and the loop agree on antenna violations: a run that has
  some is not clean, although LibreLane does not fail for them.
- A run that passes setup or hold only because the config narrowed the corners is not clean.
- Hold paths are no longer listed as setup violations, and the worst path is the one with the worst
  slack at an enforced corner, not the one from the corner with the most failing paths.
- Antenna violations were counted twice.
- The regression guard also watches hold slack.
- `inspect` on a design directory works without Yosys if a run there holds a netlist.
- `mandalathread version` printed 0.1.0 for 0.2.0.
- Pin `mcp<2` in the `mcp` extra: mcp 2.0 removed `mcp.server.fastmcp`, so a fresh
  `pip install -e ".[mcp]"` produced a `mandalathread-mcp` that could not start.

### Security
- `mandalathread-mcp` accepts only paths inside a workspace root (`MANDALATHREAD_ROOT`, default the
  directory it was started in).
- The `harden` workflow passes its input through the environment instead of pasting it into a
  shell script.

## 0.2.0 — 2026-06-21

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

## 0.1.0 — 2026-06-15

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

## 0.0.1 — 2026-06-13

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
