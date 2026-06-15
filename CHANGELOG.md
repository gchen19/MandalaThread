# Changelog

All notable changes to TapeWright are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once it reaches
`1.0.0` (pre-1.0, minor/patch semantics are best-effort).

## [Unreleased]

### Added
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

[Unreleased]: https://github.com/gchen19/TapeWright/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/gchen19/TapeWright/releases/tag/v0.0.1
