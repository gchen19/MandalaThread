# MandalaThread — Post-Roadmap Backlog (Future Arcs)

> **Context.** The phased roadmap [`roadmap.md`](roadmap.md) **P1–P4 is complete and
> merged** (`mandalathread-spec.md` §8, decisions through D-010). Nothing below is required
> for any milestone — these are the *optional* directions and capability arcs from
> `NEXT.md`, written up so a future session (or a Ralph loop) can pick one up, scope it,
> and execute without re-deriving the plan.
>
> This file is the companion to `roadmap.md`: same house style (goal → scope → acceptance),
> but each entry is an **independently selectable arc**, not a sequenced phase. Pick by
> appetite and what's unblocked, not by order.

## How to drive an arc with a Ralph loop

Each arc is shaped to be loop-consumable. To run one:

```
/ralph-loop:ralph-loop "read docs/backlog.md, work the next unblocked task of Arc <N>,
  tick its checklist + update the Arc status table, open a PR per logical unit and STOP
  at the PR (a human merges), and output the completion-promise only when the arc's
  Acceptance is fully met" --completion-promise "<the arc's completion phrase>"
```

Invariants every loop must honor (learned this repo's way — see the memories below):

- **Workflow:** branch → green-CI PR → **human merge**. Do **not** self-merge to `main`
  unless the user explicitly says so. Stacked PRs: retarget the child's base *before*
  deleting the parent's branch, or merging the parent auto-closes the child un-reopenably.
  (memory `autonomous-pr-merge-blocked`)
- **Live LibreLane now runs in-session** (host nix is a Determinate multi-user daemon as of
  2026-06-17; memory `tt-gate-local-runner`). A loop may run real `harden`/`iterate` directly
  (~3 min/run) — only **declare a blocker if nix is *verified* down**, never fake a run. The
  self-hosted runner should now see `/nix` too; verify on its first job.
- **Always set a `--completion-promise`** so the arc actually terminates. Each arc below
  proposes one. A loop with no promise runs forever (this repo's P4 loop did — it kept
  re-firing after the work was done because the only step left was a human merge).
- Keep each change **conservative + auditable**, recipes don't auto-apply PPA tradeoffs,
  build on LibreLane's structured surfaces — the roadmap Principles still hold.

## Arc status

| Arc | Theme | Status | Loop-suitable? | Gating blocker |
|---|---|---|---|---|
| **1 — First silicon (TTSKY26c)** | External tapeout | ☐ not started | Partial (scaffold/CI yes; submit/pay no) | Human web-app submit + payment; **deadline 2026-09-07** |
| **2 — Live multi-PDK validation** | Flip P4b `validated` flags | ✅ **done (2026-06-20)** — GF180MCU #57 + IHP SG13G2 #58 | — | — (only a physical shuttle remains: #59) |
| **3 — In-process LibreLane Step path** | Custom Steps, no subprocess | ✅ **done (2026-06-21)** — `inprocess.py` + tile-fit gate Step; live pwm harden (#72) | — | — |
| **4 — Analog / IHP BiCMOS** | Scope beyond digital | ✅ **DONE (2026-06-21)**, moved to `mandalathread-analog` (D-021) |
| **5 — Release hygiene** | CHANGELOG backfill + tag | ◑ in progress | **Yes — fully** | Maintainer tag/release (human) |

---

## Arc 1 — First physical silicon via Tiny Tapeout `TTSKY26c`

**Goal.** Actually tape out `tt_um_tapewright_pwm` on the SKY130 TTSKY26c shuttle (D-009),
turning the "optional capstone" into real silicon.

**Why / why optional.** It's the proof-in-silicon of the whole harness, but no milestone
depends on it and it costs money + a human in the loop. **Deadline 2026-09-07** (re-confirm
~2 weeks out on the live TT calculator, per D-009).

**Scope (checklist).**
- [ ] `mandalathread tt-submit designs/tt_um_tapewright_pwm --out build/tt-submission` and
      review the warnings (sky130 is validated → expect none).
- [ ] Create a repo **from** `TinyTapeout/ttsky-verilog-template`; copy the bundle over it.
- [ ] Get the `gds` / `precheck` / `gl_test` / `viewer` jobs green **on GitHub-hosted**
      runners (the existing `gchen19/my-tt-pwm` gate is green on the *self-hosted* runner;
      this confirms it on stock infra). `precheck` already runs GitHub-hosted today.
- [ ] **[human]** Submit the project in the TT web app and pay before the deadline.
- [ ] Record the submission (shuttle, commit SHA, LibreLane + PDK versions) in a release
      note / `docs/` and reference it from `decisions.md` (close the D-009 capstone).

**Acceptance.** The TT gate is green on GitHub-hosted CI for a template-derived repo **and**
the project is confirmed submitted in the TTSKY26c shuttle.

**Dependencies & blockers.** Code is ready (`tt-submit`, P4a). Hard human gates: the
web-app submission and payment. A loop can take this through "gate green on GitHub-hosted"
and then **must stop and declare the human-submit blocker**.

**Ralph-loop framing.** Loop the scaffold→push→CI-green portion only.
`--completion-promise "TT gate green on GitHub-hosted CI; submission handed off to a human"`.

**Effort.** Small (code) + external coordination.

---

## Arc 2 — Live multi-PDK validation (flip the P4b `validated` flags) — ✅ DONE (2026-06-20)

**Outcome.** Both fallback PDKs hardened **clean, live** through the real LibreLane 3.0.4
flow and were promoted `validated=True`, each locked by a golden regression
(`tests/test_pdk_validation.py`, parametrized over both):
- **GF180MCU** (#57) — `designs/gf180_demo` clean: DRC/LVS/antenna 0, 177 inst, 86% util;
  ciel PDK `54435919abffb937387ec956209f9cf5fd2dfbee`.
- **IHP SG13G2** (#58) — `designs/ihp_demo` clean first-pass: DRC/LVS/antenna 0, 194 inst,
  71% util; ciel PDK `c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c`.

Harness fix shipped en route: `mandalathread harden` now passes LibreLane's `--pdk` flag (in
ciel mode the PDK *family* is resolved from `--pdk`, default `sky130A`, so a non-sky130
config alone failed "The PDK <x> was not found"). Honesty held: recipe `validated_pdks`
stays `("sky130",)` — both demos closed first-pass, so no *recovery* recipe was exercised;
recipes still emit a per-PDK re-tune caveat. The only multi-PDK item left is a close on
**physical hardware** (a GF180/IHP shuttle), tracked separately as **#59**. See
`docs/multi-pdk-validation.md` (all stages ✅) and D-010.

<details><summary>Original plan (for reference)</summary>

**Goal.** Harden a design **clean, live** on GF180MCU (and ideally IHP SG13G2) through the
real LibreLane flow, then turn `PdkProfile.validated` `False → True` for that PDK and re-tune
any recipe threshold that actually differs. P4b built the PDK-as-data scaffolding and a
deterministic test; this makes it real.

**Why / why optional.** Removes the "best-effort / unvalidated" caveat the loop currently
prints on non-sky130 runs. Valuable for credibility; not required for any milestone.

**Scope (checklist).**
- [ ] Install GF180MCU (and/or IHP SG13G2) via `ciel` under `--pdk-root`.
- [ ] Run `mandalathread iterate designs/gf180_demo/config.yaml --librelane-repo … --pdk-root …`
      live; capture the run + report card.
- [ ] Confirm the recipe mechanics behave on GF180 (the congestion util-step, the resizer
      passes, the clock-relax escalation) — these are flow-level vars, so they *should*
      port; record any threshold that needs a per-PDK value.
- [ ] If thresholds differ, use the existing `validated_pdks` hooks: add the PDK to a
      recipe's `validated_pdks` only after it's proven, and/or add per-PDK constants. Keep
      `recipe_pdk_warning` honest.
- [ ] Flip `gf180mcu` (then `ihp-sg13g2`) `validated=True` in `pdk.py`; update the
      `test_pdk.py` expectations and add a recorded golden/regression for the live close.
- [ ] Update D-010 / `roadmap.md` P4b note to record the PDK as validated.

**Acceptance.** `gf180_demo` hardens clean live; `pdk.is_validated("gf180mcuD")` is `True`;
`classify` shows no PDK warning for a GF180 run; a regression locks it in.

**Dependencies & blockers.** **Live LibreLane** runs in-session now (host nix daemon,
2026-06-17; memory `tt-gate-local-runner`), so the sky130 path is unblocked here; what still
gates Arc 2 is the **GF180/IHP PDKs being installed** (sky130A is the only PDK present via
ciel). The code/test/flag changes are loopable; the *live GF180 run* gates the flag flip.

**Ralph-loop framing.** Two-stage: (a) a loop that prepares the validation harness + golden
scaffolding (no live run), then (b) a human/Docker live run, then (c) a loop that ingests
the live result and flips the flags.
`--completion-promise "gf180mcu hardens clean live and is marked validated with a regression"`.

**Effort.** Medium; gated on environment.

</details>

---

## Arc 3 — In-process LibreLane Step path — ✅ DONE (2026-06-21)

**Outcome.** `mandalathread.inprocess.InProcessRunner` drives the LibreLane Classic flow
**in-process** via `Flow.factory.get("Classic")`, appending two MandalaThread Steps to the
82-step pipeline: the metric-annotation Step (`steps/annotate.py`) and a new **tile-fit
gate** (`steps/tilegate.py`, `make_tile_fit_gate_step`) that reads `design__die__area`,
annotates `mandalathread__tile_{fits,utilisation,needed}`, and (opt-in `enforce=True`) raises
`librelane.steps.StepError` on a tile overrun. The runner returns the same typed
`RunResult` the subprocess path does, so report/history/iterate stay path-agnostic; the
subprocess `LibreLaneRunner` remains the default. **Live-verified (#72):**
`tt_um_tapewright_pwm` hardened clean in-process (DRC 0), with `mandalathread__annotation=1`
(prior-metric-count 307, proving State access) and `mandalathread__tile_fits=1` landing in
`final/metrics.json` → `RunMetrics.raw`. Stubbed `tests/test_inprocess.py` covers the Step
logic + builder wiring + runner plumbing without `librelane`. The in-process Flow API is
recorded in `docs/librelane-api-notes.md` §5 (incl. the in-process-vs-CLI `pdk_root`
gotcha). All scope checklist items below are complete.

<details><summary>Original plan (for reference)</summary>

**Goal.** Run the flow **in-process** via `librelane.flows.Flow` (instead of the
`nix-shell librelane …` subprocess in `flow.py`), so MandalaThread's own Steps — the
metric-annotation Step in `steps/annotate.py` and a tile-fit gate built on `tiles.py` — run
*inside* the flow and write into the typed `State`/metrics.

**Why / why optional.** `flow.py` already shells out (and supports `use_nix=False` for
running on `PATH`). An in-process `Flow` unlocks custom Steps in the real pipeline — the
spec §3.2 capability that `steps/annotate.py` currently only *proves* in isolation. Nice
architectural depth; nothing depends on it.

**Scope (checklist).**
- [x] Add an in-process runner alongside `LibreLaneRunner` (e.g. a `Flow.factory`-built
      Classic flow + registered MandalaThread Steps), used when running inside the env.
- [x] Wire `make_metric_annotation_step()` into that flow; confirm `mandalathread__annotation`
      appears in the run's `metrics.json` → ingested model.
- [x] Promote `tiles.fits_tt_tile` into a real gate Step (fail/annotate when the die
      overruns the tile budget), not just a post-hoc check.
- [x] Keep the subprocess path as default; the in-process path is opt-in (needs the env).
- [x] Unit-test with a stubbed `Flow`/`Step` so it runs without `librelane` installed
      (mirror the lazy-import discipline in `steps/annotate.py`).
- [x] Record the API specifics in `docs/librelane-api-notes.md`.

**Acceptance.** A design hardens via the in-process path with a MandalaThread Step in the
pipeline whose output shows up in the typed metrics; a stubbed unit test covers the wiring.

**Dependencies & blockers.** Must run **inside the LibreLane Nix env** for the live half;
the wiring + stubbed tests are loopable anywhere. API is documented
(`docs/librelane-api-notes.md`, confirmed 3.0.4).

**Ralph-loop framing.** Loop the runner + Step-wiring + stubbed tests; defer the live
in-env smoke to a Docker/runner pass.
`--completion-promise "in-process flow runs a MandalaThread Step into typed metrics; stubbed test green"`.

**Effort.** Medium.

</details>

---

## Arc 4 — Analog / IHP SG13G2 BiCMOS — ✅ DONE, then moved out (D-021)

Sizing over corners, mixed-signal LVS and an RF pipeline were built in June 2026 (issue #73, pull
requests #61 to #78). Automatic layout was closed as not feasible with open PDKs (D-019). The code,
its demos and its documents moved to the `mandalathread-analog` repository in December 2026.

---

## Arc 5 — Release hygiene: CHANGELOG backfill + cut a tag

**Goal.** Make `CHANGELOG.md` complete and cut the next release per `RELEASING.md`.

**Why / why optional.** `[Unreleased]` currently itemises only M4/M5 and P4b/P4c — **P1,
P2, P3, and P4a are not written up** even though they're merged. A clean changelog + tag
makes the finished roadmap citable/reproducible. Pure hygiene; nothing depends on it.

**Scope (checklist).**
- [ ] Backfill `[Unreleased]` from git history / merged PRs (#6–#14: report cards,
      flow-error recovery, regression guard + history, judgment layer, PPA optimize,
      verification gate, tt-submit).
- [ ] Decide the version: next `0.0.x` (RELEASING says pre-1.0 is `0.0.x`, best-effort) vs.
      `0.1.0` to mark "roadmap P1–P4 done." Recommend **0.1.0** with a one-line rationale;
      confirm with the maintainer in the PR.
- [ ] Follow the `RELEASING.md` checklist: move `[Unreleased]` → `[X.Y.Z] — YYYY-MM-DD`,
      bump `version` in `pyproject.toml`, record the LibreLane (3.0.4) + PDK (SKY130A) pins
      in the release note, ensure `main` is green.
- [ ] Tag `vX.Y.Z` to match `pyproject.toml` (**[human]** the tag push / GitHub release is
      a maintainer action per `GOVERNANCE.md`).

**Acceptance.** `CHANGELOG.md` covers all of P1–P4; `pyproject.toml` version bumped; a
matching `vX.Y.Z` tag exists; release note records the toolchain/PDK pins.

**Dependencies & blockers.** None for the changelog + version bump (fully loopable). The
tag/GitHub-release publish is a maintainer action.

**Ralph-loop framing.** Highest loop-suitability — pure repo work, deterministic acceptance.
`--completion-promise "CHANGELOG covers P1–P4, version bumped, release PR open for a human to tag"`.

**Effort.** Small.

---

## Sequencing & dependencies

These are independent, but a sensible order if doing several:

1. **Arc 5 (release)** — cheapest, fully loopable, leaves the repo in a citable state.
2. **Arc 1 (silicon)** — deadline-driven (2026-09-07); start early because of the human
   submit + payment lead time.
3. ~~**Arc 2 (live multi-PDK)**~~ — ✅ **done 2026-06-20** (GF180MCU #57 + IHP SG13G2 #58);
   digital IHP is now proven, which unblocks Arc 4. Physical-shuttle close tracked as #59.
4. **Arc 3 (in-process Steps)** — independent architectural depth; do when in-env time is
   available.
5. ~~**Arc 4 (analog/IHP)**~~ — ✅ done 2026-06-21, moved out in December 2026 (D-021).

Record any architectural choices as ADRs in [`decisions.md`](decisions.md) and keep this
file's **Arc status** table current as work lands — it's the entry point a future loop reads.

> **See also** [`observability-roadmap.md`](observability-roadmap.md) — the companion "next
> work" arcs: proving the nine Local-DoD designs to real signoff (O-0) and the
> instrumentation/visibility ladder (O-1..O-8: structured lint warnings, waveform-aware verify,
> golden-model co-sim, timing-path & congestion localization, CDC/LEC, loop self-observability).
> And [`soc-roadmap.md`](soc-roadmap.md) — **the destination**: the RTOS-capable RISC-V SoC
> capability arcs (S-1..S-6: memory subsystem → core+CLINT/PLIC → boot/flash → system-verification
> +FPGA → full-chip Caravel/OpenFrame flow → clock-domain low-power), governed by D-012 (vehicle,
> Proposed — rescoped by cost via O-D) and D-013 (power scope).
