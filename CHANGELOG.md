# Changelog

All notable changes to TapeWright are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once it reaches
`1.0.0` (pre-1.0, minor/patch semantics are best-effort).

## [Unreleased]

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

[Unreleased]: https://github.com/gchen19/TapeWright/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/gchen19/TapeWright/compare/v0.0.1...v0.1.0
[0.0.1]: https://github.com/gchen19/TapeWright/releases/tag/v0.0.1
