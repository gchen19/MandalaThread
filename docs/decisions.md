# TapeWright — Decision Log

Lightweight ADRs. One entry per decision. Status: **Accepted** | **Provisional** | **Open** |
**Superseded**. Keep terse; link to `docs/ecosystem-assessment.md` for the evidence and to
`tapewright-spec.md` for the spec sections affected. Re-verify anything date- or
version-sensitive at build time.

---

## D-001 — Primary dev is Linux x86-64; aarch64 (M4 Mac) is a deferred CI target
**Status:** Accepted · **Affects:** §2, M0

Development happens on the **Linux x86-64 workstation** (Ubuntu 24.04, 24c/60 GB/1.5 TB) —
the best-supported LibreLane path, with strong FOSSi binary-cache coverage. The earlier
Apple-Silicon (M4) framing was about an *eventual CI runner*, not the dev machine, so the ARM
question is **off the dev critical path**. LibreLane does support aarch64 via Nix/Docker, so an
M4 CI runner remains viable later. **Residual action (deferred, only if M4 becomes CI):**
measure the aarch64-darwin Nix cache hit rate; if poor, fall back to the LibreLane Docker image
or an x86 CI builder. Do not build raw OpenROAD from source on macOS. *(Runbook + appendix:
`docs/m0-setup.md`.)*

## D-002 — LibreLane-native for the digital flow; Edalize/FuseSoC only for the sim/FPGA leg
**Status:** Accepted · **Affects:** §1, §5, §9

The digital RTL→GDSII flow is driven through LibreLane directly; its serializable `State`
(with metrics dict) + OpenROAD METRICS 2.1 JSON are the structured ingestion surfaces.
Edalize/FuseSoC are reserved for the verification/FPGA leg. Rationale: there is **no
LibreLane-specific Edalize backend** (only `openlane.py`/`openroad.py`), and Edalize
abstracts tool *invocation*, not *result normalization* — so it adds no value over the
native LibreLane surface for the digital flow, while remaining the best backend multiplexer
for sim/FPGA.

## D-003 — LibreSilicon (LSA) is excluded from the critical path
**Status:** Accepted · **Affects:** scope

LibreSilicon is an open *fab-process* effort (a different layer than TapeWright's tool-flow over
existing open PDKs). Its flagship org is dormant; the one live component is a two-person
standard-cell *generator* (`thesourcerer8/StdCellLib`); all fabricated silicon to date is
test/characterization structures. Using it would add verification risk versus the
silicon-proven foundry libraries (`sky130_fd_sc_hd`, etc.). **Decision:** do not integrate.
**Revisit-later trigger:** if TapeWright needs to *generate/augment* a cell library (custom drive
strengths, or a PDK lacking a good open library), evaluate StdCellLib as a sandboxed optional
plugin, foundry library always the trusted default.

## D-004 — `tt-gds-action` is the M4 acceptance oracle; physical fab is an optional capstone
**Status:** Accepted · **Affects:** §6, M4

Tiny Tapeout's `tt-gds-action` runs the full harden → DRC → LVS → gate-level cocotb →
logic-equivalence (eqy) suite in CI, free, without submitting to a shuttle — the exact checks
a real shuttle uses. The entire §6 definition-of-done is therefore reachable in CI/sim. A
green `tt-gds-action` run is the M4 gate. Physical fabrication becomes an optional scheduled
capstone (lowest-risk route: Tiny Tapeout SKY130 — next deadline ~2026-09-07, re-confirm on
the live app), not a blocking dependency.

## D-005 — Verification-first on-ramp (M0.5) before the plugin/P&R work
**Status:** Accepted · **Affects:** §8 build order

Insert a verification milestone (M0.5) before M1: a cocotb + Verilator structured pass/fail
loop (ingest JUnit `results.xml` as typed results; slang `--ast-json` as the compile/sanity
gate). Rationale: it is the tightest, cheapest, fully-structured agent loop in the stack and
teaches the foundational RTL+testbench-repair skill before any physical design. Does not
change the "plugin before first target" ordering of the spec body.

## D-006 — PDK install/version management via `ciel`; reproducible toolchain via `nix-eda`
**Status:** Accepted · **Affects:** §2, M0

Install and pin PDKs with FOSSi's `ciel` (successor to volare) — no hand-installed PDKs in the
repo or the loop. Pin the toolchain via `nix-eda`. Both are named explicitly so M0 is
unambiguous and reproducible.

## D-007 — Project named "TapeWright"
**Status:** Accepted (2026-06-13) · supersedes working name "Anneal" · **Affects:** all

Repo dir, Python package (`tapewright`), MCP server id, CLI, and the spec header all use
**TapeWright**. A "wright" is a skilled maker (shipwright/wheelwright); "tape" = tapeout.
"Anneal" and the fab-step alternates (Quench/Reflow/Sandcast) are retired. Resolves O-A.

## D-008 — M0/M0.5 bootstrapped on Linux x86-64; core harness implemented
**Status:** Accepted (2026-06-13) · **Affects:** §3, §4, §5, §8

Environment is up (Nix + LibreLane 3.0.4 + sky130A via ciel); `--smoke-test` passes; `spm`
runs end-to-end to a clean-signoff GDSII. The `tapewright` package implements
models/ingest/config/patterns/iterate/flow/verify/steps/mcp_server/cli with 33 passing tests,
including ingest verified against the **real** spm `metrics.json`, and the introspection path
proven on real run output. The custom Step subclasses `librelane.steps.Step` in the env.
Remaining for M4: a Tiny-Tapeout-tile target + a `tt-gds-action` gate.

---

## Open decisions (pending — resolve as you go)

- ~~**O-A — Final project name.**~~ **Resolved (2026-06-13) → TapeWright** (see D-007).
- **O-B — Target PDK for the physical capstone.** SKY130 (via ChipFoundry / TT SKY shuttle)
  vs. IHP SG13G2 vs. GF180 — driven by shuttle availability and cost at the time. Default
  lean: SKY130 via Tiny Tapeout for the first physical run. *(spec §9)*
- ~~**O-C — Exact LibreLane Step/State/Variable API.**~~ **Resolved (2026-06-13):** verified
  against the installed **3.0.4** and recorded in `docs/librelane-api-notes.md`
  (`librelane.steps.Step` + `Step.factory.register()`, `flows.Flow`, `state.State`/`DesignFormat`,
  `config.Config`/`Variable`; metric keys + run-dir layout). *(spec §3)*
