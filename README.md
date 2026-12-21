# MandalaThread

**An agent/MCP harness over the open digital ASIC flow (LibreLane / OpenROAD).**

MandalaThread is a thin *judgment and interpretation* layer on top of the open-source
RTL-to-GDSII flow. It does **not** re-implement the engines (Yosys, OpenROAD,
Magic, KLayout, Netgen). It adds the two things the raw flow lacks for an AI agent:

1. a structured, typed, queryable view of the flow's dense report output, and
2. a closed **iterate loop** — read a violation/metric, mutate config, re-run.

Third project in the Hephaestus ecosystem, alongside **SilkRoute** (KiCad MCP) and
**DriftPin** (FreeCAD MCP). See [`mandalathread-spec.md`](mandalathread-spec.md) for the
full brief and [`docs/`](docs/) for the ecosystem assessment, decisions, and setup.

## Status (2026-06-21)

Bootstrapped on Linux x86-64; **M0–M5 done**, the **post-M5 roadmap (P1–P4) complete**, and the
**post-roadmap arcs landed** — released as **v0.1.0**. The TT signoff gate is **green on stock
GitHub-hosted CI**, the loop self-recovers, judges, optimizes, and spans multiple PDKs, and a
**peripheral design library** (UART, SPI, I²C, I²S, TDM, PDM-CIC, Δ-Σ ADC, SERV RV32I, SRAM macro)
now exercises it across tristate/bidir I/O, multi-clock, decimation filters, multi-tile floorplans,
real firmware in sim, and macro placement.

**Foundation — M0–M5 (the digital flow + first silicon):**

- ✅ **M0** — LibreLane **3.0.4** + SKY130A via Nix/ciel; `--smoke-test` passes; `spm`
  runs end-to-end to clean signoff. API verified in [`docs/librelane-api-notes.md`](docs/librelane-api-notes.md).
- ✅ **M0.5** — cocotb JUnit → typed pass/fail; the TT design's testbench **passes** on Verilator.
- ✅ **M1** — flow wrapper → structured `RunResult`; custom Step subclasses `librelane.steps.Step`.
- ✅ **M2** — typed model ingested from the **real** `metrics.json` (METRICS 2.1); pattern recipes + classifier.
- ✅ **M3** — MCP server + CLI; `iterate` loop drives **live** LibreLane.
- ✅ **M4** — first TT tile (`tt_um_tapewright_pwm`) hardened to **clean signoff** (DRC/LVS/
  antenna 0), **fits a 1×1 tile**. Live closed loop on an induced setup violation, and a live
  `congestion_lower_util` demo on a dense MAC ([`designs/congestion_demo/`](designs/congestion_demo/)).
  The **`tt-gds-action@ttsky26c` gate runs green** (harden → DRC → LVS → gate-level cocotb →
  viewer) at [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm) — the D-004 acceptance
  oracle. Staged from [`designs/tt_um_tapewright_pwm/tt-submission/`](designs/tt_um_tapewright_pwm/tt-submission/).
- ✅ **M5** — harness CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)); governance
  ([`LICENSE`](LICENSE), [`CONTRIBUTING`](CONTRIBUTING.md), [`GOVERNANCE`](GOVERNANCE.md),
  [`CLA`](CLA.md), [`TRADEMARKS`](TRADEMARKS.md), …) + release pinning ([`RELEASING`](RELEASING.md),
  [`CHANGELOG`](CHANGELOG.md)); TT gate green on GitHub. **O-B resolved → SKY130/TTSKY26c (D-009).**

**Post-M5 — the loop gets trustworthy, smart, and broad ([`docs/roadmap.md`](docs/roadmap.md)):**

- ✅ **P1 — trustworthy, observable loop.** Glanceable Markdown **report cards** per run and
  per trajectory (`report.py`); typed **flow-error recovery** (a placement-overflow abort now
  relaxes `FP_CORE_UTIL` and retries instead of dying); a **regression guard** that reverts any
  fix that worsens a guarded metric (`guard.py`); and **persistent run history** (`history.py`)
  backing `mandalathread diff <runA> <runB>`.
- ✅ **P2 — the judgment layer.** `NEEDS_JUDGMENT` is no longer a dead end: on escalation the
  loop assembles a structured context pack and asks an LLM (via MCP `propose_judgment`) — or a
  headless heuristic fallback — for **one bounded, guard-checked config change** (`judgment.py`).
- ✅ **P3 — optimize, not just close.** Past first-clean, an **optimize mode** sweeps clean
  configs and tracks a **Pareto frontier** across PPA axes (`optimize.py`); the **verification
  gate** (cocotb) is wired into `iterate` so a failing testbench is caught before harden.
- ✅ **P4 — breadth & productization.** `mandalathread tt-submit` **scaffolds a Tiny Tapeout
  submission repo** (`ttsubmit.py`); **multi-PDK as data** (`pdk.py`) adds GF180MCU and IHP
  SG13G2 profiles with per-PDK recipe-validation caveats (D-010); and a **richer MCP surface**
  exposes run artifacts as resources plus `compare_runs` and an `explain_violation` prompt.

**Post-roadmap arcs ([`docs/backlog.md`](docs/backlog.md)) — shipped in v0.1.0:**

- ✅ **Arc 5 — release hygiene.** CHANGELOG backfilled across P1–P4; version cut to **0.1.0**
  with the LibreLane 3.0.4 / SKY130A pins recorded.
- ✅ **Arc 1 — first silicon (CI).** The TT gate runs **green on stock GitHub-hosted runners**
  (`gds`/`precheck`/`gl_test`/`viewer`) for the template repo
  [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm); the only step left is the human
  shuttle submit + pay before **2026-09-07** (D-009; tracked in issue #33). Runbook:
  [`docs/arc1-first-silicon.md`](docs/arc1-first-silicon.md).
- ✅ **Arc 2 — live multi-PDK validation.** **GF180MCU and IHP SG13G2 both harden clean, live**,
  through the real LibreLane 3.0.4 flow and are now `validated=True`, each locked by a golden
  regression ([`docs/multi-pdk-validation.md`](docs/multi-pdk-validation.md)). Only a close on a
  physical shuttle remains (issue #59).
- ✅ **Arc 4 — analog / mixed-signal assist track.** **ADR D-011 ratified** (opt-in *assist*,
  never auto-layout). The strong-fit tracks shipped, **live on real IHP models**: a sim-driven
  **sizing flow** (`src/mandalathread/analog/` — the analog mirror of the digital quartet:
  models/ingest/flow/sizing/loop/corners/optimize) proven on a real SiGe **HBT** (VBIC), a
  PSP-103 **5T OTA** (OpenVAF→OSDI), and a two-stage **Miller OTA** (phase-margin compensation +
  a UGBW-vs-PM Pareto frontier); plus **mixed-signal Netgen LVS** (`analog/lvs.py`). Research-only
  A4 (auto-layout) / A5 (RF/EM) remain sandboxed. Demos in [`spikes/analog-a*/`](spikes/).

**325 unit tests green** (+4 skipped — sandbox-only live paths): ingest against real spm data;
antenna→clean, congestion→clean and second-PDK convergence; regression guard, judgment, optimize,
history, PDK profiles, the MCP surface, the **two armed multi-PDK live-close regressions** (GF180 +
IHP), and the **analog A-track** (sizing loop, corner fan-out, Pareto, Netgen-LVS ingest — all
simulator-free). Designs: the first-silicon target
[`designs/tt_um_tapewright_pwm/`](designs/tt_um_tapewright_pwm/), the recovery demo
[`designs/congestion_demo/`](designs/congestion_demo/), the multi-PDK demos
[`designs/gf180_demo/`](designs/gf180_demo/) + [`designs/ihp_demo/`](designs/ihp_demo/), a
**peripheral library** (`uart`, `spi`, `i2c`, `i2s`, `tdm`, `pdm_cic`, `ds_adc`, `serv_riscv`,
`sram_demo`) from [`docs/work/`](docs/work/), and the **analog demos** in [`spikes/analog-a*/`](spikes/).

## Architecture

| Module | Responsibility |
|---|---|
| `mandalathread.models` | Typed metrics/signoff/provenance dataclasses (spec §4) |
| `mandalathread.ingest` | Parse LibreLane `metrics.json` / `resolved.json` → typed model |
| `mandalathread.config` | Config-as-data: load / **pure** mutate / diff / write |
| `mandalathread.patterns` | Violation-class → conservative fix-recipe table; outcome classifier |
| `mandalathread.iterate` | The closed loop: run → classify → fix → re-run → stop |
| `mandalathread.flow` | LibreLane flow wrapper → structured `RunResult` (nix-shell or in-env) |
| `mandalathread.verify` | cocotb JUnit `results.xml` → typed pass/fail (M0.5 on-ramp) |
| `mandalathread.tiles` | Tiny Tapeout tile-fit checks (spec §6 DoD #5) |
| `mandalathread.steps` | Custom LibreLane Steps (the §3.2 plugin proof) |
| `mandalathread.report` | Render `RunMetrics`/`IterateResult` → glanceable Markdown report cards (P1a) |
| `mandalathread.guard` | Regression guard — revert a fix that worsens a guarded metric (P1c) |
| `mandalathread.history` | Persistent per-run store + typed run-to-run diff (P1c) |
| `mandalathread.judgment` | Judgment layer — LLM/heuristic proposes one bounded config change (P2) |
| `mandalathread.optimize` | PPA optimize mode — sweep clean configs, track a Pareto frontier (P3a) |
| `mandalathread.ttsubmit` | Scaffold a Tiny Tapeout submission repo from a design (P4a) |
| `mandalathread.pdk` | PDK-as-data profiles (sky130 / gf180mcu / ihp-sg13g2) + recipe validation (P4b) |
| `mandalathread.mcp_server` | MCP tool surface (introspection + orchestration + resources/prompts) |
| `mandalathread.cli` | `mandalathread` command-line entrypoint |

## Quickstart

**1. Install the LibreLane toolchain** (one-time) — see
[`docs/m0-setup.md`](docs/m0-setup.md). On this machine it's already done:
`librelane --smoke-test` passes and `spm` runs.

**2. Install MandalaThread** (its own venv; pure-Python, no EDA deps):

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"   # add ,mcp for the server: ".[dev,mcp]"
.venv/bin/pytest
```

**3. Introspect a run** (works on any LibreLane run directory):

```bash
mandalathread metrics  /path/to/design --latest   # typed metrics summary
mandalathread classify /path/to/design --latest   # outcome + fix-recipes (+ off-PDK caveats)
mandalathread report   /path/to/design --latest   # glanceable Markdown report card
mandalathread verify   results.xml                # cocotb JUnit pass/fail
mandalathread history  /path/to/design            # persisted runs for this design
mandalathread diff     <runA> <runB>              # typed metric delta between two runs
mandalathread pdk                                  # known PDK profiles (sky130/gf180mcu/ihp-sg13g2)
```

Full CLI surface: `version · metrics · classify · report · diagnose · diff · history · verify ·
harden · iterate · optimize · tt-submit · pdk`.

**Diagnose a failed run in CI.** `mandalathread diagnose` reads only the run directory a
LibreLane job left behind, so it needs no LibreLane, PDK or re-run. It says which step stopped
the flow (the one that started and never wrote `state_out.json`), which signoff checks failed
(DRC, LVS, lint and the rest from `error.log`; setup/hold/slew/cap from `final/metrics.json`
and the `*_VIOLATION_CORNERS` wildcards), the failing tool's last lines and log path, and the
config change MandalaThread's recipes would make. Exit status is 0 clean, 1 failed, 2 not a run.

```yaml
- name: Explain the LibreLane failure
  if: failure()
  run: mandalathread diagnose "$RUN_DIR" --github --format markdown   # the runs/<tag> dir
  # --github prints a ::error annotation and appends the Markdown to the job summary
```

Example, against the real `spm` run produced during M0:

```json
{ "pdk": "sky130A", "librelane_version": "3.0.4", "wns_ns": 0.0,
  "instances": 1226, "utilization_pct": 63.0246, "drc": 0, "lvs_pass": true,
  "antenna": 0, "signoff_clean": true, "power_w": 0.00148 }
```

**4. Run the flow / iterate loop** (shells out to LibreLane via nix-shell):

```bash
mandalathread harden   <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread iterate  <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
mandalathread optimize <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel --sweep FP_CORE_UTIL
```

`iterate` also accepts `--judge heuristic` (P2 judgment fallback) and `--verify-cmd …` (P3b
verification gate). `optimize` reports a Pareto set across PPA axes once a config is clean.

**5. MCP server** (for Claude Desktop / Cursor / agents):

```bash
pip install -e ".[mcp]"
mandalathread-mcp        # tools: version, pdk_profiles, get_metrics, get_violations,
                      # classify_run, mutate_config, parse_verification, report, harden,
                      # iterate_flow, optimize_flow, propose_judgment, compare_runs,
                      # tt_gate_status, tt_gate_trigger
                      # resources: mandalathread://report/{path}, mandalathread://gds-preview/{path}
                      # prompt: explain_violation
```

The served tools only touch paths inside `MANDALATHREAD_ROOT` (default: the directory
you start the server in), and `tt_gate_trigger` only dispatches to repos you list in
`MANDALATHREAD_GATE_REPOS`, for example `MANDALATHREAD_GATE_REPOS=you/your-tt-tile`. See
[SECURITY.md](SECURITY.md) for what these do and don't protect against.

## How it all works (RTL → green gate)

MandalaThread treats the flow as **data in, typed data out**, with a closed loop in
between. It never re-implements an engine and never regex-parses stdout — it drives
LibreLane and reads its structured surfaces.

```
RTL + config (YAML)
  → drive LibreLane via nix-shell ──────────────► mandalathread.flow  → RunResult
  → ingest metrics.json / resolved.json ────────► mandalathread.ingest → typed RunMetrics
  → classify: clean / pattern-known / judgment / flow-error ─► mandalathread.patterns
       ├─ clean         → accept (then optionally optimize PPA — mandalathread.optimize)
       ├─ pattern-known → apply a conservative fix recipe (mutate config), re-run
       │                    guarded by mandalathread.guard (revert if it regresses)
       ├─ flow-error    → recover if recoverable (e.g. placement-overflow → lower util)
       └─ judgment      → ask the LLM for one bounded change (mandalathread.judgment), else stop
  → stop on clean signoff, judgment, unrecoverable flow error, or budget
  → record every decision + config diff to persistent history (mandalathread.history)
  → tile-fit check (Tiny Tapeout 1×1) ──────────► mandalathread.tiles
```

1. **Design as data.** A design is RTL plus a LibreLane config (`designs/<d>/config.yaml`).
   Config is loaded, **purely** mutated, and diffed as plain dicts — never string-patched
   (`mandalathread.config`).
2. **Drive the flow.** `mandalathread.flow.LibreLaneRunner` runs LibreLane (via `nix-shell`)
   and returns a structured `RunResult`.
3. **Read the result.** `mandalathread.ingest` parses the aggregated `metrics.json` (OpenROAD
   METRICS 2.1) into typed `RunMetrics` (timing / area / routing / signoff / power /
   provenance), normalising sentinels and signoff counts.
4. **Classify + fix.** `mandalathread.patterns.classify` routes a completed run; the
   `mandalathread.iterate` loop applies the first matching **conservative, auditable** recipe
   and re-runs. Seeded recipes: antenna → diode insertion; small setup slack → post-GRT
   resizer; congestion → lower `FP_CORE_UTIL`. A `mandalathread.guard` check **reverts** any fix
   that worsens a guarded metric, and a recoverable **flow error** (e.g. a placement-overflow
   abort) is recovered rather than aborting the loop. PPA tradeoffs (large setup slack,
   near-zero cells) **escalate** to the `mandalathread.judgment` layer — an LLM (or headless
   heuristic) proposes one **bounded, guard-checked** config change rather than auto-applying.
   Every decision and config diff is recorded in `mandalathread.history`.
5. **Optimize past closure.** Once clean, `mandalathread.optimize` can sweep parameters and track
   a **Pareto frontier** across PPA axes, beating the first-clean run on at least one axis.
6. **Check the tile.** `mandalathread.tiles` verifies the result fits a Tiny Tapeout 1×1 tile.
7. **The acceptance oracle.** The signoff truth is a green **`tt-gds-action`** run — harden →
   DRC → LVS → gate-level cocotb → viewer, the same suite a real shuttle runs (D-004). It is
   proven for the first target `tt_um_tapewright_pwm`, whose gate runs **green** at
   [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm).

Everything above is exposed two ways: the `mandalathread` **CLI** and an **MCP server**
(`mandalathread-mcp`) for agents.

### Running the gate (GitHub-hosted or self-hosted)

The `tt-gds-action` gate runs **green on stock GitHub-hosted runners** (the Tiny Tapeout default)
for [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm) — `gds` / `precheck` / `gl_test` /
`viewer` all pass on `ubuntu-24.04` (backlog Arc 1). It can alternatively run on a **self-hosted
runner** so the heavy silicon work executes locally: `gds` / `gl_test` / `viewer` on the runner
(it needs Docker for LibreLane and a writable `/home/runner/pdk`), while the nix-based `precheck`
stays GitHub-hosted — its single-user nix install can't coexist with a host's root-owned
multi-user nix. Both variants live in the [`my-tt-pwm` README](https://github.com/gchen19/my-tt-pwm)
and its git history.

## Scope & roadmap

MandalaThread is **digital RTL→GDSII** by design. The post-M5 phased plan (P1–P4, **complete**)
is in [`docs/roadmap.md`](docs/roadmap.md); the post-roadmap arcs (first silicon, live multi-PDK,
analog, release) are in [`docs/backlog.md`](docs/backlog.md); architecture decisions are logged as
ADRs in [`docs/decisions.md`](docs/decisions.md).

**Mixed-signal / analog / RF.** Digital auto-place-and-route stays the only automated path
(spec §7: no open tool does analog/RF P&R turnkey). **ADR D-011** records the decision to pursue
analog/MS/RF only as an opt-in *assist* extension — orchestrating open simulation (ngspice/Xyce),
physical verification (Magic/Netgen/KLayout), and (for RF) EM, with the same structured-data +
closed-loop + judgment discipline, and **never** auto-laying-out analog. The evidence, open-tool
gaps, phased path, and PDK choice (IHP SG13G2 for RF) are in
[`docs/mixed-signal-analog-rf.md`](docs/mixed-signal-analog-rf.md); the decision is **D-011** in
[`docs/decisions.md`](docs/decisions.md).

## Contributing & governance

- **License:** [Apache-2.0](LICENSE) (see [`NOTICE`](NOTICE)).
- **Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) — dev setup, DCO sign-off,
  and the [`CLA`](CLA.md) required before merge.
- **Governance:** [`GOVERNANCE.md`](GOVERNANCE.md) — roles, decisions (ADRs in
  [`docs/decisions.md`](docs/decisions.md)), and scope guardrails.
- **Conduct:** [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) (Contributor Covenant 2.1).
- **Security:** [`SECURITY.md`](SECURITY.md) — report privately, not via issues.
- **Trademarks:** [`TRADEMARKS.md`](TRADEMARKS.md) — the code is Apache-2.0; the
  "MandalaThread" name has a usage policy.
- **Releases:** [`RELEASING.md`](RELEASING.md) + [`CHANGELOG.md`](CHANGELOG.md).
