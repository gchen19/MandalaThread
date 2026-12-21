# MandalaThread — Observability & Hardening Roadmap (Next Work)

> **Context (2026-06-17).** The phased roadmap [`roadmap.md`](roadmap.md) **P1–P4 is complete
> and merged**, and nine new work-order designs (`docs/work/01..09`) reached **Local DoD**
> (RTL written, `iverilog` lint clean, cocotb + `mandalathread verify` pass, TT-shaped config).
> This document is the companion to [`backlog.md`](backlog.md): same house style
> (Goal → Scope → Acceptance), each entry an **independently selectable arc**.
>
> It captures two things the current state makes urgent:
>
> 1. **An honest signoff gap.** Only `tt_um_tapewright_pwm` is proven all the way to clean
>    GDSII (and green on the `tt-gds-action` gate). The other nine designs reached Local DoD but
>    have **no recorded clean-signoff `runs/`** — their harden/signoff DoD was deferred while
>    host nix was unavailable in-session. "Reliable" today means "reliably passes cocotb + has a
>    TT-shaped config," which is weaker than it reads. **Arc O-0 closes that gap** — and it is
>    now unblocked (see below).
> 2. **A debugging-visibility gap.** The agent's view is post-physical and summary-level
>    (typed timing/area/routing/signoff/power + report cards + a GDS *image*); `verify` is
>    **pass/fail only**. That is a good *closure dashboard* but a weak *bug-identification*
>    surface. **Arcs O-1..O-8 add the instrumentation** that lets the agent see *where* a
>    design is wrong and *why* a metric moved — before and after harden.
>
> **Environment update (2026-06-17): live LibreLane now runs in-session.** Host nix was
> reinstalled as a **Determinate multi-user daemon** (`nix 3.21.1`, `/nix/store` present,
> `nix-daemon` active — `ops/nix-reinstall.sh`, memory `tt-gate-local-runner`). `nix-shell`
> works from a normal Claude Code session, so a live `mandalathread harden` (~3 min, pulls the
> LibreLane env + SKY130A PDK) is **no longer runner-only**. Two residual caveats: (a) a harden
> is still ~3 min, so budget loop iterations for it; (b) the daemon is global, so the
> **self-hosted systemd runner should now also see `/nix`** — verify that on its first job
> rather than assume it.

## How to drive an arc with a Ralph loop

Identical to [`backlog.md`](backlog.md): branch → green-CI PR → **human merge**; never
self-merge to `main` (memory `autonomous-pr-merge-blocked`); always set a `--completion-promise`;
keep changes conservative, auditable, and built on LibreLane's **structured** surfaces (don't
scrape free-text logs where a report DB exists); recipes never auto-apply PPA tradeoffs. **Live
LibreLane now runs in-session** (host nix daemon, 2026-06-17) — a loop may run real `harden`
runs directly; only declare a blocker if nix is *verified* down, and budget for ~3 min/run.

## Gate philosophy — every arc proves itself with a (clean, mutant) oracle

Instrumentation has a specific failure mode: **a detector that detects nothing passes any
clean-only test.** So each arc's gate is a *pair*, not a single happy-path run:

- a **clean fixture** the check must pass **silently** (no false positive), and
- a **mutant fixture** carrying exactly **one injected fault of the class this arc detects**,
  which the check must **catch *and* localize** (right rule, right `file:line` / signal / cycle /
  endpoint / sample).

The gate passes iff **both** halves hold. The clean half rules out a hair-trigger detector; the
mutant half rules out a no-op. Two refinements every arc inherits:

- **Localization is part of the oracle.** "A warning fired" is too weak — assert the
  *coordinates*. A detector that flags the wrong place is a distinct bug from one that's silent,
  and only the coordinate assert separates them.
- **Mutant *batch*, not one example.** Keep ~3–6 mutants per detector (one per sub-rule);
  sensitivity = fraction of the batch individually caught. One mutant proves it fires; a batch
  proves coverage.

This is the same shape as the repo's two existing gates — the **induced 3.6 ns setup violation
on PWM** (M4) and **`congestion_demo`** (P1b placement overflow) — generalized to each new
detector. Sandbox-fast gates (no harden) belong in `pytest` so they run on every PR; harden-class
gates run in-session or on the runner.

## Arc status

| Arc | Theme | Tier | Live flow? | Gate cost | Loop-suitable? |
|---|---|---|---|---|---|
| **O-0 — Prove the deferred designs** | Convert 9 Local-DoD designs to clean signoff | — | **DONE (2026-06-20): 8/9 clean in-session; sram_demo precise blocker filed** | ~3 min/design | **Yes** (in-session now) |
| **O-1 — Structured synth/lint warnings** | Typed yosys/verilator warnings pre-harden | 1 | **DONE (2026-06-20)** | seconds | **Yes — fully** |
| **O-2 — Assertion/waveform-aware verify** | Pass/fail → failing-cycle + signal trace + coverage | 1 | No | seconds | **DONE (2026-06-20): typed `TestFailure`/`Coverage` + VCD slice; off-by-one + 3/4-coverage oracle green** |
| **O-3 — Golden-model co-sim** | numpy reference vs RTL for DSP designs | 1 | No | seconds | **DONE (2026-06-20): numpy CIC/ΔΣ golden models; first-divergence oracle (decimation/rounding/saturation mutants) green** |
| **O-4 — Critical-path / timing-path ingest** | WNS scalar → failing endpoints + path detail | 2 | Parse no / gen yes | sec (parse) + harden | **DONE (2026-06-20): parser + model + report + path-aware recipe; fresh induced report captured in-session** |
| **O-5 — Spatial congestion / DRC localization** | Scalar → hotspot map + clustered violations | 2 | **DONE (2026-06-20)**: parser+clusterer on committed fixtures; real GRT overflow captured in-session | sec (parse) + harden | **Yes** |
| **O-6 — CDC / reset / X-prop lint** | Multi-clock & reset-init bug surface | 3 | No | seconds | **DONE (2026-06-20): structural CDC + reset-init lint; clean/mutant fixture pairs green (yosys-off-PATH safe)** |
| **O-7 — Synthesis-vs-RTL equivalence (LEC)** | Catch synth-introduced / X divergence | 3 | No (yosys/sby) | seconds | **DONE (2026-06-20): `mandalathread lec` + distinguishing-counterexample gate; opt-in iterate gate** |
| **O-8 — Loop self-observability** | Decision log + per-step runtime/memory | 4 | Yes (iterate) | harden | **DONE (2026-06-20): per-iteration `Decision` trail + per-step runtime/peak-mem on the trajectory card; `mandalathread why`; happy-path + guard-revert gate pairs green** |

**Suggested order:** O-1 → O-2 → O-3 (Tier 1, sandbox-fast, no harden, highest bug-catch ROI) in
parallel with **O-0** (now runnable in-session); then O-4/O-5 (targeted physical fixes, fed by
O-0's real reports); then O-6/O-7 (domain coverage as a second real clock / macro arrives); O-8
anytime.

---

## Arc O-0 — Prove the nine deferred designs to clean signoff

**Goal.** Run `uart, spi, i2c, i2s, tdm, pdm_cic, ds_adc, serv_riscv, sram_demo` through
`mandalathread harden` (and `iterate` where they don't close first-try) until each has a recorded
**clean signoff** (`DRC 0 / LVS pass / antenna 0`) and a measured tile count — converting "Local
DoD" into the same silicon-grade proof `tt_um_tapewright_pwm` already has.

**Why.** This is the honest gap in the "what's reliable" story: the *class* (single-clock
standard-cell digital, off-chip-analog-only) is believed reliable, but only one design backs it
with real GDSII. Proving the nine turns belief into evidence and exercises the loop on real
DRC/LVS/timing for the first time on diverse RTL. **Now unblocked in-session** (host nix daemon).

**Scope (checklist).**
- [x] For each design: `mandalathread harden designs/<d>/config.yaml --librelane-repo ~/librelane
      --pdk-root ~/.ciel` (in-session, 2026-06-20). `runs/` is gitignored, so durable evidence is
      the per-design `metrics.json` + `report_checks.rpt` + `congestion.rpt` under
      `tests/fixtures/signoff/` (gated by `tests/test_signoff_fixtures.py`).
- [x] Ticked the **Signoff DoD** boxes in `docs/work/0N-*.md`, updated each `Status` line, dropped
      the `DEFERRED: runner` annotations.
- [x] Designs that didn't close first-try were driven (ds_adc: `iterate` then a grown die; sram_demo:
      four real fixes); the placement_overflow recipe was correctly judged insufficient for an
      absolute-sized die (a real judgment-layer exercise).
- [x] **`sram_demo` (the frontier):** macro path proven through placement/PDN/STA; **precise blocker
      filed** at `repair_design` (macro `.lib` 40 ps `max_transition`). Gate to Ibex/VexRiscv-class
      cores stands. (`docs/work/09-sram-macro.md`.)
- [x] `serv_riscv`: **measured tile count = ~11** (neither 1×1 nor 2×1; 617% overflow at 1×1, grown
      to 410×410).
- [ ] **Confirm the self-hosted runner sees `/nix`** on its first job — **NOT verified here** (this
      arc ran in a Claude Code session, not on the runner). Host nix is a global Determinate daemon
      (memory `tt-gate-local-runner`), so the runner *should* see `/nix`; left as a note to confirm
      on the next CI job per the arc's own caveat.

**O-0 results (in-session, 2026-06-20; sky130A, LibreLane 3.0.4):**

| Design | Clean? | DRC / LVS / antenna / WNS | Tiles (measured) | Inst | Util | Note |
|---|---|---|---|---|---|---|
| uart | ✅ | 0 / pass / 0 / 0 ns | 1×1 | 2600 | 34.4% | — |
| spi | ✅ | 0 / pass / 0 / 0 ns | 1×1 | 2601 | 33.4% | — |
| i2c | ✅ | 0 / pass / 0 / 0 ns | 1×1 | 2293 | 51.5% | — |
| i2s | ✅ | 0 / pass / 0 / 0 ns | 1×1 | 2480 | 40.5% | — |
| tdm | ✅ | 0 / pass / 0 / 0 ns | 1×1 | 2290 | 49.9% | default NUM_SLOTS |
| pdm_cic | ✅ | 0 / pass / 0 / 0 ns | 1×1 | 2241 | 52.6% | needed `cic_decimator.v` synth-check fix |
| ds_adc | ✅ | 0 / pass / 0 / 0 ns | **2×1** | 3372 | 85.0% | 1×1 overflowed (167%); grew die |
| serv_riscv | ✅ | 0 / pass / 0 / 0 ns | **~11** | 29253 | 55.7% | 1×1 overflowed (617%); DIE 410×410 |
| sram_demo | ⛔ | — | ~19.6 (config) | — | — | **blocker:** `repair_design` RSZ-0090 macro-lib slew |

**Gate fixtures (the (clean, mutant) oracle).** This arc gates the *signoff oracle itself*, so
the pair proves the classifier reads real signoff rather than rubber-stamping:
- *Clean:* each design hardens `DRC 0 / LVS pass / antenna 0` → `classify == CLEAN`, `runs/`
  recorded.
- *Mutant:* reuse the **induced 3.6 ns-clock PWM** and **`congestion_demo`** twins → the
  classifier names the specific violation and the loop drives it, **not** CLEAN.
- *Tile-fit pair:* PWM at 1×1 → `fits_tt_tile == True`; the SRAM macro at 1×1 (~12.7 tiles) →
  `False`. A tile-fit checker that always returns True passes a clean-only test and fails here.

**Acceptance.** Eight pure-digital designs hardened clean with Signoff DoD ticked and durable
evidence committed (`tests/fixtures/signoff/`, since `runs/` is gitignored); `sram_demo` either
clean-with-macro or a precise filed blocker; the induced-fault and tile-fit pairs both hold.
**Met (2026-06-20):** 8/9 clean (uart, spi, i2c, i2s, tdm, pdm_cic, ds_adc, serv_riscv);
sram_demo precise blocker filed (`repair_design` RSZ-0090, macro-lib `max_transition`); the
tile-fit pair holds (`test_signoff_fixtures.py`: multi-tile dies fail a 1×1 check, the SRAM macro
die fails 1×1). serv_riscv tile count measured (~11). Two designs needed real fixes:
`cic_decimator.v` (shared by pdm_cic + ds_adc) synth-check refactor, and ds_adc/serv_riscv die
growth after measured 1×1 overflow.

**Dependencies & blockers.** Live LibreLane — **now in-session** (host nix daemon). Budget
~3 min/design. The only residual risk is the runner picking up nix (verify on first job).

**Ralph-loop framing.** `--completion-promise "all nine work-order designs hardened clean (or
blocker filed for sram_demo) with runs/ recorded, Signoff DoD ticked, and the induced-fault +
tile-fit gate pairs passing"`.

---

## Arc O-1 — Structured synth/lint warning ingestion *(Tier 1, sandbox-fast)*

**Goal.** Parse Yosys (synthesis) and Verilator/iverilog (lint) output into **typed warnings**
and surface them in `classify` and the report card — especially the high-signal RTL-bug classes:
**inferred latch, width truncation, undriven / multiply-driven net, implicit net, unused signal.**

**Why.** Today "lint clean" is a single binary from iverilog. These warnings are where real
*functional* bugs hide, they are **pre-harden** (seconds, not ~3 min), and they need **no harden
run** — pure parsing of structured tool output. Highest bug-catch ROI in the roadmap.

**Scope (checklist).**
- [x] New `mandalathread.lintwarn` (2026-06-20): a `LintWarning` dataclass
      (`severity, rule, file, line, signal, message`) + parsers for the yosys synth log
      (`inferred_latch` / `undriven_net` / `multi_driven`) and the verilator `--lint-only`
      output (`width_truncation` / `implicit_net`; iverilog implicit-net fallback). Per-bit
      yosys spam (`q [3]`, `q [2]`, …) is collapsed to one warning per signal.
- [x] Added `lint: list[LintWarning]` to `RunMetrics` (appended last) — the dataclass lives in
      `lintwarn.py`, imported under `TYPE_CHECKING` to avoid a cycle. `classify` now escalates a
      signoff-clean+timing-met run to `NEEDS_JUDGMENT` when an *escalating* class
      (latch/undriven/multi-driven) is present; truncation/implicit inform but don't block.
- [x] `_lint_section` in `report.py` (silent when clean; ⚠ flag on escalating classes) wired into
      the card; `mandalathread lint <log>` CLI verb (parses committed logs anywhere; `--verilog`
      runs the tool live where present; exits non-zero iff a blocking class is found).
- [x] Pre-harden **lint gate** in `iterate` (`lint_fn`, runs first — seconds, before the cocotb
      verify gate): an escalating warning surfaces the localized findings and escalates instead
      of spending a ~3-min harden. CLI: `mandalathread iterate --lint-log <log>`.

**Gate fixtures (the (clean, mutant) oracle).** Five ~10-line modules, one smell each, each with
a clean twin; `tests/fixtures/lintwarn/`:

| Mutant fixture | Injected fault | Oracle assertion | Clean twin |
|---|---|---|---|
| `latch.v` | combinational `if` with no `else` | `rule=inferred_latch`, signal named, **trips pre-harden gate** | full assignment / `else` |
| `truncate.v` | 8-bit ← `a*b` | `rule=width_truncation`, correct line | sized assign |
| `undriven.v` | declared net never driven | `rule=undriven_net`, net named | net driven |
| `multidriven.v` | two `always` write one reg | `rule=multi_driven`, net + both blocks | single driver |
| `implicit.v` | use of an undeclared net | `rule=implicit_net`, line | declared |

Every clean twin must produce **zero** warnings (no false positive).

**Acceptance.** Each mutant trips exactly its warning class with `file:line:signal`; every clean
twin is silent; the latch mutant trips the pre-harden gate; covered by `tests/test_lintwarn.py`.
**Met (2026-06-20):** all five (clean, mutant) pairs green in `tests/test_lintwarn.py` — each
mutant trips exactly its rule with the right `file:line:signal`, each clean twin is silent, the
latch mutant blocks the `iterate` lint gate (harden never runs), and an escalating warning
downgrades an otherwise-CLEAN run. yosys/verilator are NOT invoked at pytest time (logs captured
offline, committed under `tests/fixtures/lintwarn/`); the live re-synth tests are `skipif`-guarded
on the tool's PATH and confirmed against real yosys 0.62 / verilator 5.048 in-session.

**Dependencies & blockers.** None — sandbox iverilog; yosys output parses from captured logs.

**Ralph-loop framing.** Fully loopable. `--completion-promise "structured lint/synth warnings
ingested, gated pre-harden, on the report card; clean/mutant fixture pairs green"`.

---

## Arc O-2 — Assertion / waveform-aware verify *(Tier 1, sandbox-fast)*

**Goal.** Upgrade `verify` from pass/fail to **"failed at cycle N, signal X: expected E, got G"**
— ingest the cocotb JUnit failure detail, locate the relevant VCD/FST window around the failure,
and summarize **functional coverage** if the testbench emits it.

**Why.** A failing testbench currently says *that* it failed, not *where* — useless for bug
identification. The failing cycle + a few surrounding signals is the most useful debugging
artifact, and it's all sandbox-doable (iverilog + cocotb already produce it).

**Scope (checklist).**
- [x] Extend `verify.py`: parse JUnit `<failure>` bodies into a typed `TestFailure`
      (`test, cycle/time, signal, expected, got, message`) via `parse_failures` /
      `parse_failure_message` (tolerant of varied assertion wordings).
- [x] VCD/FST window extractor (`vcd_window` → `VcdWindow.to_text()`): given a failure
      cycle/time, emit the N signals × M sample slice as a compact text table for the
      agent / report card (level-hold semantics; decimal-collapses clean binary vectors).
- [x] Ingest a coverage summary if present → typed
      `Coverage(points_hit, points_total, by_bin)` with `missing_bins` / `complete`.
- [x] Render failure + coverage + waveform on the report card (`report.render_verify_section`,
      one additive hook); expose via `mcp_server.explain_failure` prompt + `parse_failures` /
      `parse_coverage` MCP tools and the extended `mandalathread verify --vcd/--coverage` CLI.

**Status (2026-06-20): DONE.** Gate is `tests/test_verify_o2.py` (13 tests) over committed
fixtures under `tests/fixtures/verify/` (cocotb-shaped JUnit + VCD + coverage JSON, captured
offline by `capture.sh`). CI parses the committed files — no simulator at pytest time; the live
capture path is `skipif(iverilog absent)`.

**Gate fixtures (the (clean, mutant) oracle).** Toy = an 8-bit counter + cocotb test under
`tests/fixtures/verify/`:
- *Mutant (off-by-one):* counter wraps at 254 → `TestFailure(cycle=255, signal=count,
  expected=255, got=254)` **plus** a VCD slice showing that cycle.
- *Clean twin:* correct counter → pass, **no** `TestFailure` record.
- *Coverage sub-gate:* a 4-state FSM test that exercises 3 states → `Coverage` reports `3/4` and
  **names the missing bin**; the all-states test reports `4/4`.

**Acceptance.** The mutant yields a typed `TestFailure` with the failing cycle/signal and a
waveform slice; the clean twin is silent; coverage reports the missing bin; `tests/test_verify.py`
extended.

**Dependencies & blockers.** None — iverilog/cocotb in the sandbox produce JUnit + VCD already.

**Ralph-loop framing.** Fully loopable. `--completion-promise "verify reports failing cycle +
signal trace + coverage; clean/mutant pairs green"`.

---

## Arc O-3 — Golden-model co-simulation for DSP designs *(Tier 1, sandbox-fast)*

**Goal.** Give the numeric designs (`pdm_cic` CIC decimator, `ds_adc` first-order ΔΣ) a
**Python/numpy golden model** and compare RTL output **sample-by-sample**, so a coefficient,
saturation, or rounding bug is localized instead of a vague pass/fail.

**Why.** DSP correctness is numeric; a binary testbench can't tell a 1-LSB rounding bug from a
broken filter. A reference model is the right oracle and is purely a sandbox/Python task.

**Scope (checklist).**
- [ ] `designs/pdm_cic/model.py` and `designs/ds_adc/model.py` numpy references; a small co-sim
      harness that drives the same stimulus into RTL (cocotb) and model, diffs the streams, and
      reports first-divergence sample + error magnitude.
- [ ] A shared helper (in `mandalathread.verify` or `designs/_common`) so future DSP designs reuse
      the pattern; emit a typed pass / `first_divergence` result `verify` can ingest.
- [ ] Document the pattern in `docs/work/README.md` as the DSP-design DoD addition.

**Gate fixtures (the (clean, mutant) oracle).** Inject single numeric faults into the CIC:
- *Mutant A (wrong decimation factor):* `first_divergence(sample=K, error=…)` reported.
- *Mutant B (1-LSB rounding error — the important one):* caught, proving **sample-accuracy**, not
  "roughly right".
- *Mutant C (missing saturation):* divergence at the first overflowing sample.
- *Clean twin:* RTL matches numpy bit-exact (or within the declared tolerance) over N samples,
  **no** divergence.

**Acceptance.** Each numeric mutant is caught with the first-divergence sample + error magnitude;
both DSP designs pass clean against their golden model; tests green.

**Dependencies & blockers.** None — numpy + cocotb in the sandbox.

**Ralph-loop framing.** Fully loopable. `--completion-promise "pdm_cic and ds_adc verified
sample-accurate against numpy golden models; first-divergence reporting; clean/mutant pairs
green"`.

---

## Arc O-4 — Critical-path / timing-path ingestion *(Tier 2)*

**Goal.** Turn the WNS/TNS **scalars** into the actual **failing timing paths** — startpoint,
endpoint, path slack, per-path detail — by ingesting OpenROAD `report_checks` output
(`reports/*.rpt` / the STA report DB), so timing fixes target real endpoints instead of blind
global resizing.

**Why.** "WNS = −0.2 ns" can't tell the loop *which* path or *what kind* (reg→reg, I/O,
clock-gating). The failing endpoints upgrade the `patterns.py` timing recipes from "resize
everything" to "fix this path," and make `iterate`'s timing trajectory legible.

**Scope (checklist).**
- [x] `TimingPath` dataclass (`startpoint, endpoint, slack_ns, path_type, violated, stages`) +
      a parser (`mandalathread.timing_paths`) for the OpenROAD STA report; fixtures captured from a
      real `tt_um_tapewright_pwm` run in-session (2026-06-20).
- [x] Added `timing.failing_paths: list[TimingPath]` to `models.py` (appended at the END of
      `Timing`); ingested by `ingest_run` from the run's `report_checks`; top-N rendered on the
      report card (`report._timing_section`); exposed in `explain_violation`.
- [x] One *path-aware* recipe in `patterns.py` (`setup_path_aware_resizer`): scopes the post-GRT
      resizer to the worst path's own cells via an `RSZ_DONT_TOUCH_RX` that protects everything
      else; never relaxes the clock. Verified by `fix_targets_worst_path` (the recipe sub-gate).
- [x] **Validated the parser against the real OpenROAD `report_checks` format** — the actual
      layout (committed O-0 reports + the freshly captured induced run) was inspected before the
      parser was written. NOTE vs the draft: the PWM's worst path is a **reg→output** path
      (`_086_ → uo_out[0]`, slack −0.292 ns), not the "reg→reg endpoint" the draft assumed; the
      gate asserts the *real* endpoint. The clean discriminator is OpenROAD's
      `report_checks --slack_max` section ("No paths found." on a clean run).

**Gate fixtures (the (clean, mutant) oracle).** Toy = the induced-violation PWM (exists),
captured to `tests/fixtures/timing/`:
- *Mutant (induced 3.6 ns clock):* `failing_paths` contains the known reg→reg endpoint, slack
  matches `metrics.json` WNS within tolerance, paths sorted by slack.
- *Clean twin (relaxed clock):* **zero** failing paths.
- *Recipe sub-gate:* the path-aware fix targets the worst endpoint's cells and a guarded re-run
  **improves that path's slack** — a recipe that helps a *different* path fails this.

**Acceptance.** The induced run yields typed failing paths with correct endpoints; the relaxed
twin yields none; one path-aware recipe exists and improves the worst path; fixture tests green.
**Met (2026-06-20):** `tests/test_timing_paths.py` (10 tests) gates the (clean, mutant) pair on
committed fixtures under `tests/fixtures/timing/` — `induced_pwm` (fresh in-session harden, worst
corner `max_ss_100C_1v60`, WNS −0.292 ns) → one failing path `_086_ → uo_out[0]` slack-matched to
`metrics.json` within 1e-3, cells localized; `clean_pwm` (a relaxed-clock O-0 report) → zero. The
recipe sub-gate proves `setup_path_aware_resizer` scopes to the worst path's cells and rejects a
fix aimed at a different path. CI never invokes OpenROAD (parses committed `.rpt` only).

**Dependencies & blockers.** The **parser + recipe** loop on captured fixtures (sandbox);
generating *fresh* reports is now an in-session harden (~3 min). Split parser-vs-generate.

**Ralph-loop framing.** Loop the parser + model + report + recipe on fixtures; generate fresh
reports in-session to validate. `--completion-promise "failing timing paths ingested, on the
report card, one path-aware recipe; clean/mutant fixture pairs green and format validated on a
real run"`.

---

## Arc O-5 — Spatial congestion / DRC localization *(Tier 2)*

**Goal.** Replace the single `routing.congestion_pct` scalar with a **hotspot/region** view from
the OpenROAD congestion report, and **cluster signoff DRC violations by rule + region** (the
`Violation` list already carries `rule`/`location`/`source` — aggregate it spatially).

**Why.** "Congestion 0.8" or "42 DRC violations" isn't actionable; "congestion in the SE corner
by macro M" and "38 of 42 are the same `met1` spacing rule clustered top-left" tells the loop
*where* and *what*. Directly improves the congestion/DRC recipes and the GDS-preview story.

**Scope (checklist).**
- [x] Parse the routing congestion report into a coarse grid / ranked hotspots
      (`CongestionHotspot(region, overflow)`); add to `models.Routing`. (`mandalathread.spatial.
      parse_congestion_report`; wired into `ingest.ingest_run` via `hotspots_from_run`.)
- [x] A DRC clustering pass over `Signoff.violations` → `(rule, region) → count`
      (`spatial.cluster_violations`, with `spatial.parse_magic_drc_report` to turn a magic
      `drc.magic.rpt` into per-violation records), surfaced in `report.py`
      (`_congestion_section` → "Spatial localization") and the `explain_violation` prompt.
- [x] Annotated the `gds-preview` MCP resource with hotspot overlay metadata — a companion
      `mandalathread://gds-overlay/{path}` JSON resource (PNG bytes can't carry it).
- [x] **Validated the congestion-report format on a real run.** The committed reports are the
      OpenROAD **GRT-0096 layer-summary** table (not a per-(x,y) tile grid), so the honest
      "region" is the **routing layer**; on a dense block the local metals (met1/met2) saturate
      first, which *is* the spatial signature of a packed region. Parser validated against all 8
      committed O-0 `congestion.rpt` fixtures **plus** two fresh in-session `congestion_demo`
      runs.

**Gate fixtures (the (clean, mutant) oracle).** Both captured in-session (`tests/fixtures/
congestion/`, `tests/fixtures/drc/`):
- *Congestion:* `congestion_demo` at `FP_CORE_UTIL 73` routes clean → **zero** hotspots; a
  layer-starved mutant (`RT_MAX_LAYER met2`, `GRT_ALLOW_CONGESTION`) forced **real** GRT overflow
  (met2 overflow 43, met1 41; GRT-0115 "finished with congestion") → top hotspot = met2, the dense
  local-routing layer.
- *DRC (fixture-only, sandbox):* synthetic magic `drc.magic.rpt` — 6 `met1.2` violations clustered
  NW + 2 `met2.2` SE → one dominant `(met1.2, NW, 6)` cluster (rule **and** region separated); a
  `COUNT: 0` report → **zero** clusters.

**Acceptance.** The congested run yields ranked hotspots with met2 on top; the DRC fixture yields
rule+region clusters; both clean twins are empty; a hotspot-aware recipe (`congestion_hotspot_
relief`) fires on real overflow only. **Met (2026-06-20):** `tests/test_spatial.py` (22 tests)
green; full suite green; congestion format validated on a real in-session harden.

**Dependencies & blockers.** Parser loops on fixtures (the DRC half is fully sandbox); fresh
congestion data is an in-session harden. **No blocker** — real GRT overflow captured in-session.

**Ralph-loop framing.** Loop the parser/clusterer/report on fixtures; generate fresh congestion
in-session. `--completion-promise "congestion hotspots + clustered DRC by rule/region on the
report card; clean/mutant fixture pairs green and format validated on a real run"`.

---

## Arc O-6 — CDC / reset-domain / X-propagation lint *(Tier 3, sandbox-fast)*

**Goal.** Add a lightweight clock-domain-crossing, reset-domain, and X-propagation lint pass for
the multi-clock / open-drain designs (`i2c`, `i2s`, `tdm`) where metastability and reset-init
bugs live and are currently **invisible**.

**Why.** These bugs don't show in summary metrics or a single-clock testbench; they bite the
moment a second real clock or an async reset appears. A yosys-based CDC/reset check + an X-prop
sim pass closes the biggest *silent* functional gap for the designs already in the repo.

**Scope (checklist).**
- [ ] CDC/reset check (yosys-based or a structural netlist pass) → typed
      `CdcFinding(src_clock, dst_clock, signal, synchronizer_present)`.
- [ ] An X-propagation sim mode (cocotb with X-init / randomized reset timing) → flags
      uninitialized-state-dependent behavior.
- [ ] Surface in `classify`/report; document as the multi-clock design DoD addition.

**Gate fixtures (the (clean, mutant) oracle).** Under `tests/fixtures/cdc/`:
- *CDC mutant:* a `clkA→clkB` signal crossing with **no synchronizer** → `CdcFinding(...,
  synchronizer_present=False)` naming the signal + both clocks. *Clean twin:* add a 2-FF
  synchronizer → **no** finding.
- *X-prop mutant:* a reg read before reset → X-init sim flags reset-dependent behavior. *Clean
  twin:* proper reset → passes.

**Acceptance.** The unsynchronized crossing and the reset-init bug are each flagged; both clean
twins are silent; tests green.

**Dependencies & blockers.** None for the structural/sim half (yosys + cocotb in sandbox).

**Ralph-loop framing.** Fully loopable. `--completion-promise "CDC/reset/X-prop lint flags
unsynchronized crossings and reset-init bugs; clean/mutant pairs green"`.

---

## Arc O-7 — Synthesis-vs-RTL equivalence (LEC) *(Tier 3, sandbox-fast)*

**Goal.** Add a logical-equivalence check between elaborated RTL and the synthesized netlist
(yosys `equiv_*` / SymbiYosys), catching synth-introduced and X-related divergence that
simulation misses.

**Why.** Simulation can pass while synthesis quietly changes behavior (don't-cares, X-optimism,
mis-inferred logic). LEC is the standard guard; it's pure tooling, no live physical flow.

**Scope (checklist).**
- [ ] `mandalathread lec <design>` wrapping yosys `equiv`/SBY against the post-synth netlist; typed
      `LecResult(equivalent, counterexample?)`.
- [ ] Wire as an optional gate in `iterate` (off by default; on for designs that opt in).

**Gate fixtures (the (clean, mutant) oracle).** Under `tests/fixtures/lec/`:
- *Clean:* design + a faithful netlist → `LecResult(equivalent=True)`.
- *Mutant:* edit one netlist gate (or a behavior-changing synth pragma) → `equivalent=False`
  **with a counterexample input vector**. The oracle is stronger than "not equivalent": the
  returned vector must *actually* drive different outputs on the two models — a counterexample
  that doesn't distinguish is itself a bug.

**Acceptance.** LEC reports equivalent for the clean pair and a *distinguishing* counterexample
for the mutant; tests green.

**Dependencies & blockers.** Needs yosys/SBY in the env (sandbox-doable if in the venv/toolchain).

**Ralph-loop framing.** Loopable where SBY is present. `--completion-promise "RTL↔netlist LEC
gate with distinguishing-counterexample reporting; clean/mutant pair green"`.

---

## Arc O-8 — Loop self-observability: decision log + per-step runtime *(Tier 4)*

**Goal.** Make the loop's *own reasoning* auditable: a persisted **decision log** (per iteration:
chosen recipe/judgment, alternatives considered, confidence, guard outcome) and **per-step
wall-time / peak memory** in `provenance`.

**Why.** The judgment context-pack and report cards cover *what* happened to the metrics; they
don't capture *why the loop chose each action* or *what each step cost*. A pathologically slow
step is often a bad-config symptom that's currently invisible, and an auditable decision trail is
what makes the judgment layer trustworthy to a human reviewer.

**Scope (checklist).**
- [x] Extended `history.py` with a per-iteration `Decision(index, recipe, rationale, alternatives,
      confidence, guard_result, outcome)` distilled from each `Iteration`
      (`decision_from_iteration` / `decisions` / `append_decisions` / `load_decisions`,
      persisted to `.mandalathread/decisions.jsonl`); the trajectory card's `_decisions_section`
      now renders the trail (recipe + confidence ●●● + rationale + applied change + an explicit
      `⟲ guard:` line that NAMES the regressed metric on a revert).
- [x] Added `per_step_runtime`/`per_step_peak_mem` (+ `slowest_step(s)` / `peak_mem_steps` /
      `total_runtime_s` helpers) to `Provenance`, appended at the END of the struct. New
      `mandalathread.steptiming` parses each LibreLane step's `*.process_stats.json`
      (`time.runtime` HH:MM:SS.mmm + `peak_resources.memory_rss` KiB/MiB/GiB); `ingest_run`
      wires them in; the trajectory card gains a dedicated **Slowest steps** hook
      (`_runtime_section`, silent when absent).
- [x] `mandalathread why <design>` CLI verb prints the persisted decision trail (latest run, or
      `--all`); `mandalathread iterate` now persists the trail after each run.

**Gate fixtures (the (clean, mutant) oracle).** Run `iterate` on the induced-violation PWM:
- *Happy path:* one `Decision` per iteration (recipe, rationale, guard_result); per-step runtime
  present and the slowest step identified; `mandalathread why <run>` reproduces the trail.
- *Falsifiability twin:* a run where the guard **reverts** a regression → the decision log
  records the revert and **names the regressed metric** (a decision log that omits the revert
  fails this).

**Acceptance.** An `iterate` run produces an auditable decision trail + per-step timings on the
trajectory card; the guard-revert case is logged with the regressed metric; tests green.
**Met (2026-06-20):** `tests/test_loop_observability.py` (11 tests) gates the (happy, revert)
pair on constructed `IterateResult`/history objects + committed step-timing fixtures under
`tests/fixtures/steptiming/run_clean/` (real LibreLane 3.0.4 `*.process_stats.json`). Happy
path: one `Decision` per iteration (recipe/rationale/`guard_result=ok`), the slowest step
identified (`35-openroad-cts`, 6.441 s) and hungriest by RSS (`44-openroad-detailedrouting`,
537 MiB), and `mandalathread why` reproduces the persisted trail. Falsifiability twin: a
diode-insertion fix that regresses WNS (+0.120 → −0.250 ns) is reverted and the decision log's
`guard_result` NAMES the regressed metric (`WNS`) with before/after values and the reverted
recipe; the clean twin logs zero reverts. CI never invokes an EDA tool — step timing parses from
the committed JSON.

**Dependencies & blockers.** None — decision data is produced in-process; step timing parses from
existing LibreLane output. Generating a real trajectory is an in-session `iterate`.

**Ralph-loop framing.** Loopable. `--completion-promise "per-iteration decision log + per-step
runtime on the trajectory card; happy-path + guard-revert gate pairs green"`.

---

## Sequencing & dependencies

- **O-0 is now in-session** (host nix daemon, 2026-06-17) — no longer runner-gated. Run it early;
  it also *feeds* O-4/O-5/O-8 with real fixtures (timing/congestion/DRC reports, trajectories).
- **Tier 1 (O-1, O-2, O-3) first** — sandbox-fast, no harden, highest bug-catch ROI, and they
  harden the *pre-harden* gate so a 3-min harden (O-0) isn't wasted on broken RTL.
- **Tier 2 (O-4, O-5)** wants fixtures from O-0; loop the parsers/recipes on captured reports,
  generate fresh in-session — and **validate the OpenROAD report formats on a real run** (neither
  format was inspected at draft time).
- **Tier 3 (O-6, O-7)** matters most once a design has a second real clock or opts into LEC.
- **O-8 anytime** — the audit layer over everything else.

Every arc gate is a **(clean, mutant) oracle with localization** (see *Gate philosophy*); the
sandbox-fast gates belong in `pytest` so they run on every PR. All arcs honor the standing
invariants: structured surfaces over log-scraping, conservative guard-checked changes, branch →
PR → human merge, and (only if nix is *verified* down) declare — don't fake — a live-flow blocker.
