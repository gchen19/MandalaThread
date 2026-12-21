# MandalaThread Roadmap — Phased Plan

> **Where we are.** M0–M5 are done (`mandalathread-spec.md` §8, `NEXT.md`): the harness
> drives LibreLane, the iterate loop closes signoff, and the `tt-gds-action` gate runs
> **green** for `tt_um_tapewright_pwm` on a local self-hosted runner.
>
> This document sequences the *next* capabilities into four phases, ordered so each
> phase makes the next safe to build. It extends the three-layer thesis (deterministic /
> pattern / **judgment** — spec §1): the engines are solved, so we deepen the **pattern**
> and **judgment** layers and broaden reach. Each phase has a demo-able acceptance check,
> matching the milestone style in spec §8. Phases map loosely to milestones M6→M9.

## Principles (carried over — do not casually overturn)

- **Don't reinvent the engines** — orchestrate, gate, interpret (spec §1, GOVERNANCE scope guardrails).
- **Recipes stay conservative and auditable**; PPA tradeoffs **escalate to judgment**, never auto-apply.
- **Build on LibreLane's structured surfaces** (METRICS 2.1 JSON, typed `State`) — no stdout regex (D-002).
- **Every decision + config diff is recorded and reproducible** (run history, provenance).

## Phase status

| Phase | Theme | Status |
|---|---|---|
| **P1** | Trustworthy, observable loop | ✅ done — report cards (#6), flow-error recovery (#9), regression guard + run history (#10) |
| **P2** | The judgment layer (LLM-in-the-loop) | ✅ done — `judgment.py`: judge hook + heuristic fallback + MCP `propose_judgment` |
| **P3** | Optimize, not just close (PPA + verification) | ✅ done — 3a PPA optimization (`optimize.py`); 3b verification gate wired into `iterate` |
| **P4** | Breadth & productization | ✅ done — 4a `tt-submit` scaffolder (`ttsubmit.py`); 4b multi-PDK (`pdk.py` profiles + per-PDK recipe validation); 4c richer MCP (artifact resources, `compare_runs`, `explain_violation` prompt, TT-gate tools) |

---

## Phase 1 — Trustworthy, observable loop  *(≈ M6)*

**Goal:** the closed loop is auditable, can't silently regress, and never gives up on a
*recoverable* flow abort. This is the foundation everything later builds on — you can't
trust optimization (P3) or LLM proposals (P2) without it.

### 1a. Run + trajectory report cards — ◑ *implemented on `feat/report-card`*
`mandalathread.report` renders a `RunMetrics` into a glanceable Markdown card (verdict banner,
signoff scorecard, layout PNG, metrics table, "MandalaThread's read", provenance) and an
`IterateResult` into a trajectory/convergence card. Wired into the CLI (`report`), the MCP
server (`report` tool), and auto-emitted per run (`flow.auto_report`, best-effort); per-run
cards are linked from the trajectory. Deterministic output (no wall-clock) snapshots cleanly.
- **Action:** merge it — this is the observability substrate 1b/1c report against.

### 1b. Typed flow-error classification → recoverable recipes
Today a placement abort collapses to a generic `FLOW_ERROR` with empty metrics and the loop
**stops** — observed live on `designs/congestion_demo` (`GPL-0301` util>100% global-placement
abort; `DPL-0036` detailed-placement fail).
- Add a `FlowError` taxonomy in `models.py`: `placement_overflow`, `route_congestion`,
  `tool_crash`, `oom`, `unknown` — parsed from the run's `error.log` / per-step status in
  `flow.py` / `ingest.py`.
- Map the recoverable kinds to recipes in `patterns.py` (e.g. `placement_overflow` → lower
  `FP_CORE_UTIL`); `iterate.py` acts on them instead of aborting.
- **Acceptance:** `congestion_demo` converges **live** (placement-abort → relax util → clean),
  and a unit test drives each `FlowError` kind deterministically (mirrors the antenna test).

### 1c. Regression guard + persistent run history
`iterate.py` applies the first matching auto-recipe with **no check it didn't worsen another
metric**, and `IterateResult` history is in-memory only.
- **Regression guard:** reject/revert a mutation that worsens a guarded metric (configurable:
  WNS, DRC, area); record the reversal + reason in the trajectory.
- **Run history store:** persist each run (config-hash → typed metrics + config diff + report
  path) to a small store (SQLite or JSONL under the design dir). Enables `mandalathread diff
  <runA> <runB>` and a cross-run trend line in the trajectory card.
- **Acceptance:** a recipe that regresses WNS is reverted with a recorded reason; `mandalathread
  diff` prints a typed metric delta; history survives across invocations.

---

## Phase 2 — The judgment layer (the differentiator)  *(≈ M7)*

**Goal:** `NEEDS_JUDGMENT` stops being a dead end. The LLM proposes **bounded** config changes
for the taste-laden cases the pattern table deliberately won't auto-apply (clock target,
floorplan aspect ratio, utilisation tradeoffs) — the reason MandalaThread exists rather than a
shell script (spec §1, "Judgment" layer).

- **Judgment node:** on escalation, assemble a structured **context pack** — typed metrics,
  violations, full trajectory, recipes tried, and the report card — and ask the LLM for a
  single bounded config mutation + rationale.
- **Guardrails (reuse 1c):** bounded deltas, regression guard, every proposal recorded like a
  recipe. Surface as MCP first (`propose_judgment` / `apply_proposal`) — the connected agent
  *is* the judgment layer — with a headless heuristic fallback for CI.
- **Acceptance:** a design with a large setup gap (escalates today) is closed or improved by an
  LLM-proposed clock/constraint change, fully logged; an over-large or unsafe proposal is
  rejected by the guard.
- **Depends on:** P1 (history, regression guard, and report cards as the context substrate).

---

## Phase 3 — Optimize, not just close  *(≈ M8)*

**Goal:** go past signoff *closure* to better PPA, and gate hardening on *verification*.

### 3a. PPA optimization mode
The loop stops at "clean". Add an optimize mode that, once clean, tunes parameters
(`FP_CORE_UTIL`, `CLOCK_PERIOD`, placement density, synth strategy) to improve area / timing /
power, tracking a **Pareto frontier** across runs (uses the 1c history; can fan out candidate
runs in parallel).
- Read **ORFS-agent** (arXiv:2506.08332, ~2.7% PPA gain / ~40% fewer iterations) first — cited
  in spec §1 as the model for this loop.
- **Acceptance:** on a real design the optimizer reports a Pareto set and beats the first-clean
  run on at least one PPA axis with the others held.

### 3b. Close the verification loop
`verify.py` parses cocotb JUnit but isn't wired into `iterate` — harden and verify are
disconnected (the M0.5 "verification-first" intent, D-005, is only half-realized).
- Add a verification gate (cocotb + slang `--ast-json` compile/lint) that runs before/around
  hardening; on failure surface structured results and (via the P2 judgment node) propose
  RTL/testbench fixes.
- **Acceptance:** a design with a failing testbench is caught before harden; the trajectory
  shows verify → fix → pass.

---

## Phase 4 — Breadth & productization  *(≈ M9; can run in parallel once P1 lands)*

**Goal:** make the proven path repeatable and widen reach.

### 4a. Productize the TT gate + self-hosted runner
A `mandalathread tt-submit` that scaffolds a Tiny Tapeout submission repo from a design (the
staging done by hand for `gchen19/my-tt-pwm`), plus a documented/automated runner setup
(Docker for LibreLane, writable `/home/runner/pdk`, precheck-on-GitHub-hosted split). Captures
the hard-won setup in memory (`tt-gate-local-runner`) as a feature.

### 4b. Multi-PDK — ✅ done (`feat/multi-pdk`)
Generalize recipes and config beyond sky130 to **IHP SG13G2** and **GF180MCU** (D-009 keeps
GF180 as the fallback PDK). Done via **PDK-as-data**, no per-PDK code forks (D-010):
- `mandalathread.pdk` — a `PdkProfile` registry (sky130 / gf180mcu / ihp-sg13g2): which
  LibreLane `PDK` values map to a family, the std-cell library, the gate-level cell models,
  and a `validated` flag (**all three — sky130 + GF180MCU + IHP SG13G2 — now proven live**).
  `resolve_family` / `profile_for`.
- `patterns.py` — recipes carry `validated_pdks`; `recipe_pdk_warning` / `pdk_recipe_warnings`
  surface (never block) a recipe applied off its proven PDK, since the fix *variables* are
  flow-level but their numeric *tuning* is sky130-validated. `iterate` records the caveat in
  the trajectory; `classify` (CLI) and `classify_run` (MCP) expose `pdk_warnings`.
- `tt-submit --pdk` emits the right gate-level cell models per PDK (was hardcoded sky130),
  warning when they're best-effort; new `mandalathread pdk` verb + `pdk_profiles` MCP tool.
- `designs/gf180_demo/` + `tests/test_iterate.py::test_second_pdk_converges_through_same_loop`
  show a GF180 design closing through the same loop (deterministic). **Live closes landed
  2026-06-20** (Arc 2): `gf180_demo` on GF180MCU (ciel PDK `54435919abff…`, 177 inst) and
  `ihp_demo` on IHP SG13G2 (ciel PDK `c4b8b4e5e7a0…`, 194 inst) both harden clean live
  (DRC/LVS/antenna 0) under LibreLane 3.0.4; `gf180mcu` + `ihp-sg13g2` are now
  `validated=True`, locked by goldens `tests/fixtures/{gf180_demo,ihp_demo}_metrics.json` +
  `tests/test_pdk_validation.py`. See D-010 and `docs/multi-pdk-validation.md`. Close on
  physical hardware (a GF180/IHP shuttle) remains future work.

### 4c. Richer MCP surface — ✅ done (`feat/mcp-resources`)
Expose run artifacts as MCP **resources** and broaden the agent-facing surface (`mcp_server.py`):
- **Resources** (templates; the run-dir path is percent-encoded into one URI segment):
  `mandalathread://report/{path}` returns a run's Markdown report card (new
  `report.report_card_markdown`, in-memory — no file write), `mandalathread://gds-preview/{path}`
  returns the layout PNG (`image/png`).
- **`compare_runs`** tool — typed metric delta between two run dirs (wraps `history.diff_runs`).
- **`explain_violation`** MCP **prompt** — a structured brief (outcome, offending
  metrics/violations, recipes already matched) asking the model to explain the root cause and
  propose one bounded fix; `kind` filters drc/lvs/antenna. Pure builder is unit-tested.
- **TT-gate tools** — `tt_gate_status` (read-only `gh run list`) and `tt_gate_trigger`
  (`workflow_dispatch`), best-effort via `gh`; argv builders are pure/tested, missing `gh`
  returns a structured error instead of crashing.

- **Acceptance (met):** a second PDK closes through the same loop (P4b,
  `test_second_pdk_converges_through_same_loop`); MCP exposes report cards as resources
  (`tests/test_mcp_server.py::test_report_resource_renders_markdown`).

---

## Sequencing rationale

- **P1 first, always.** Optimization (P3) and LLM proposals (P2) are only safe with regression
  guards, persistent history, and visible report cards. 1b also directly unblocks the
  congestion demo that can't converge today.
- **P2 before P3.** Both PPA tuning and verification-repair lean on the judgment node and its
  guardrails.
- **P4 is breadth** and can proceed in parallel once P1 lands (it doesn't depend on P2/P3).

Record any architectural choices made along the way as ADRs in
[`docs/decisions.md`](decisions.md), and bump the milestone status in
[`mandalathread-spec.md`](../mandalathread-spec.md) §8 as phases complete.

## After the roadmap

P1–P4 are complete and merged. The *optional* directions beyond this roadmap — first
silicon (TTSKY26c), live multi-PDK validation, in-process LibreLane Steps, analog/IHP,
and release hygiene — are written up as independently selectable arcs in
[`backlog.md`](backlog.md), each scoped for a future session or Ralph loop.
