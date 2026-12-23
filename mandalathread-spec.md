# MandalaThread — Agent Harness for the Open Digital ASIC Flow

> **Historical.** This is the original brief. The project's purpose is now set by
> [D-020](docs/decisions.md) and the [README](README.md); DriftPin is now called AnkusDrive.

> **Project name: `MandalaThread`** *(renamed 2026-12-21 from **TapeWright**, the name decided
> 2026-06-13 that superseded the working name "Anneal". Fits the Hephaestus maker theme alongside
> SilkRoute and DriftPin. Earlier alternates (Anneal, Quench, Reflow, Sandcast) are retired.
> See `docs/decisions.md` D-007 and O-A.)*

This document is the implementation brief for a Claude Code agent. It is scoped, phased,
and has explicit acceptance criteria. Build in the order given. Do not skip ahead to the
first target before the plugin and report layers exist.

---

## 1. What this is

`MandalaThread` is a thin agent/MCP layer over the open-source digital RTL-to-GDSII flow. It is
the third project in the **Hephaestus** ecosystem, alongside:

- **SilkRoute** — KiCad MCP server (PCB/EDA design automation)
- **DriftPin** — FreeCAD MCP server (mechanical CAD automation)
- **MandalaThread** — this project (digital silicon flow automation)

The defining difference from SilkRoute and DriftPin: those wrap GUI-coupled kernels and
expose primitive operations as tools. **The digital ASIC flow is already headless,
batch-driven, and config-driven.** So MandalaThread is *not* a from-scratch wrapper of each tool.
It sits on top of existing orchestration and adds two things the raw flow lacks:

1. A structured, agent-readable view of the flow's dense report output.
2. A closed iterate loop — read a violation or suboptimal metric, mutate config, re-run.

### Core principle: do not reinvent the engines

The deterministic engines are solved and excellent. MandalaThread's defensible value is judgment
and interpretation, not tool invocation. Two existing layers must be built **on**, not
replaced:

- **LibreLane** — flow orchestration + the plugin (`Step`) surface. *(Successor to OpenLane;
  see §3.)*
- **Edalize / FuseSoC** — uniform programmatic API across EDA tools (open + vendor) and IP
  packaging. Use for simulation/FPGA tool invocation where LibreLane does not reach.

If you find yourself shelling out to a tool's bespoke CLI and parsing stdout with regex,
stop — there is almost certainly a structured surface (Edalize backend, LibreLane metrics
JSON, OpenROAD Python API) you should be using instead.

### Three-layer decomposition (shared across Hephaestus)

| Layer | Responsibility | MandalaThread mapping |
|---|---|---|
| Deterministic | Mathematically clean subproblems | synthesis, P&R, signoff — orchestrate, gate, never re-implement |
| Pattern | Recognized sub-problems / known fixes | violation-class → fix-recipe table (antenna → diode, setup slack → constraint/upsize) |
| Judgment | Taste-laden, open-ended | floorplan aspect ratio, constraint authoring, PPA tradeoff selection — LLM reserved here |

### Related work / differentiation

Prior art exists; MandalaThread's novelty is being **LibreLane-3.x-native** with a structured
ingest + iterate loop, not a generic tool wrapper.

- **MCP4EDA** (`github.com/NellyW8/MCP4EDA`) — closest existing thing: an MCP server over
  Yosys/Icarus/KLayout/**OpenLane**. Research-grade and OpenLane-based; MandalaThread differs by
  targeting LibreLane's `State`/metrics JSON and OpenROAD METRICS 2.1 natively.
- **ORFS-agent** (arXiv:2506.08332) — an LLM agent that *tunes* the flow's parameter space
  (~2.7% PPA gain, ~40% fewer iterations). Read before designing the §4 iterate loop.
- **AutoEDA** (arXiv:2508.01012) — MCP-based RTL→GDSII task decomposition; no public code.

See `docs/ecosystem-assessment.md` for the full 2026 ecosystem assessment this brief is
reconciled against, and `docs/decisions.md` for decisions recorded so far.

---

## 2. Stack and environment

**Ecosystem note (verify, do not assume):** eFabless shut down in 2025. The maintained
flow is now **LibreLane** (FOSSi Foundation), a ground-up redesign of OpenLane with a
compatible "Classic" flow. **Target LibreLane, not the original OpenLane.** Real-silicon
routes re-formed around ChipFoundry.io (SKY130 at SkyWater), IHP (SG13G2, open 130nm),
and GF180MCU. Confirm current shuttle availability and PDK versions at build time.

Engines (all libre, redistributable — matters for the CLA strategy):

- Synthesis: **Yosys** (+ ABC)
- Place & route: **OpenROAD**
- Layout / DRC: **Magic**, **KLayout**
- LVS: **Netgen**
- Timing: **OpenSTA** (inside OpenROAD)
- Orchestration: **LibreLane**
- Open PDKs: **SKY130**, **IHP SG13G2**, **GF180MCU**
- PDK install/version management: **ciel** (FOSSi; successor to volare — do not hand-install PDKs)
- Reproducible toolchain: **nix-eda** (FOSSi Nix flake; the aarch64 substrate)

Verification / HIL (mixed libre + gratis vendor — wrap, do not ship vendor tools):

- Simulation: **Verilator**, **Icarus Verilog**, **cocotb** (Python testbenches — the
  natural agent interface)
- Lint/parse: **Verible**, **slang**
- Co-sim / HIL-adjacent: **Renode** (can co-sim with Verilator)
- FPGA toolchains: **Yosys + nextpnr** (Lattice iCE40/ECP5, Gowin), **F4PGA** (some Xilinx
  7-series); gratis fallback: Vivado ML Standard, Quartus Prime Lite

Harness implementation:

- **Python** (match LibreLane's supported version; verify against installed release).
- MCP server (Python SDK), following the same conventions as SilkRoute/DriftPin.
- License: **Apache 2.0 + CLA**. Add `LICENSE`, `CLA`, `GOVERNANCE.md`, and trademark
  usage policy before any external contributor.

**Environment note (development is on Linux x86-64):** Primary development runs on a **Linux
x86-64 workstation** — the best-supported LibreLane path, with strong FOSSi binary-cache
coverage, so toolchain bring-up is low-risk (Nix recommended; Docker alternative). An
Apple-Silicon (M4) Mac is a *possible future CI runner*, not the dev machine: LibreLane does
support aarch64 via Nix/Docker, but the only residual check (the aarch64-darwin cache hit rate,
with a Docker/x86 fallback) is **deferred until/if an M4 is used for CI** — it is off the dev
critical path. Do not build raw OpenROAD from source on macOS; use the `nix-eda`-pinned build.
*(See `docs/decisions.md` D-001; setup in `docs/m0-setup.md`.)*

---

## 3. The plugin model (build this first)

LibreLane is a Python infrastructure for assembling ASIC flows out of composable units.
**MandalaThread extends the flow by authoring LibreLane components, not by replacing the runner.**

### Mental model (verify exact API against the installed LibreLane version)

- A **`Step`** is the unit of work: a Python class with declared inputs and outputs
  (design formats such as netlist / DEF / GDS), configuration **`Variable`**s, and a
  `run()` method. Steps consume and produce a **`State`** — a mapping from design format to
  the artifact file produced so far.
- A **`Flow`** is an ordered composition of Steps (the "Classic" flow replicates the full
  OpenLane RTL-to-GDSII sequence and reads the same config files).
- Custom behavior is added by **subclassing `Step`** (and registering it) and/or by
  **assembling a custom `Flow`** that inserts, replaces, or reconfigures steps.

> **Agent task:** Before writing any Step, open the installed LibreLane docs/source and
> confirm the current base-class name, the registration mechanism (decorator vs. registry),
> the `State`/`DesignFormat` enum names, and the `Variable` typing API. Pin the LibreLane
> version in the repo. Record the confirmed API in `docs/librelane-api-notes.md` so this
> spec's mental model is grounded in the real version.

### What MandalaThread's plugin layer must provide

1. **A flow wrapper** — a callable that runs a (possibly customized) LibreLane flow on a
   target design headlessly and returns a structured result handle (run dir, final State,
   metrics path), not a string.
2. **A custom-Step scaffold** — a documented template + one trivial working example custom
   Step (e.g. a no-op or a metric-annotation step) proving the agent can inject behavior
   into the flow. This is the "plugins can be constructed" proof.
3. **Config as data** — flow config authored/mutated as structured Python/JSON objects, so
   the iterate loop (§4) can change one parameter and re-run programmatically. No
   hand-edited config files in the loop.

**Acceptance for §3:** MandalaThread can run the Classic flow on a known example design end to
end, and can run that same flow with one MandalaThread-authored custom Step inserted, both via a
single Python entrypoint, with the run result returned as a structured object.

---

## 4. The OpenROAD work — structured report surface (build second)

This is where the agent earns its place. OpenROAD and the signoff tools emit large, dense
output. MandalaThread turns that into typed, queryable data and feeds the pattern + judgment
layers.

### Ingest from the structured surface, not the logs

Priority order for getting data out:

1. **LibreLane aggregated metrics** — LibreLane collects per-step metrics into a
   machine-readable file (JSON/CSV) across the run. **This is the primary ingestion point.**
   Parse it into typed objects; do not scrape step logs for anything available here.
2. **OpenROAD Python API / `report_metrics`** — for finer-grained or live queries
   (timing, utilization, congestion) where the aggregate is insufficient.
3. **Signoff tool reports** — Magic/KLayout DRC violation reports, Netgen LVS results.
   Parse to structured violation records; only here do you touch tool-specific report
   formats.

### Minimum structured model to expose

Define typed objects (dataclasses/pydantic) covering at least:

- **Timing:** WNS (worst negative slack), TNS (total negative slack), setup/hold violation
  counts, failing endpoints/paths, clock(s) and target period.
- **Area / utilization:** core area, cell area, placement utilization, instance counts.
- **Routing:** congestion summary, total wirelength, DRC-violation count, antenna-violation
  count.
- **Signoff:** DRC pass/fail + violation records (rule, location), LVS match/mismatch,
  antenna results.
- **Power** (if available from the flow): summary.
- **Run provenance:** PDK, flow version, config snapshot, run dir, per-step status.

### The iterate loop (the novel contribution)

```
run flow  →  ingest structured metrics + signoff
          →  classify outcome (clean / pattern-known failure / needs judgment)
          →  if pattern-known: apply fix recipe (mutate config), re-run
          →  if judgment: surface structured summary to the LLM, take decision, re-run
          →  stop on clean signoff + acceptance metrics, or on iteration budget
```

Seed the **pattern layer** with a small fix-recipe table, e.g.:

| Detected | Known fix |
|---|---|
| Antenna violation | ensure antenna-diode insertion / adjust routing layer limits |
| Setup slack negative (small) | tighten/relax clock target, enable resizer margins, upsize |
| Over-utilization / congestion | lower target utilization (core util), grow floorplan |
| Design optimized to near-zero cells | flag likely unconnected I/O (not a flow bug) |

Keep recipes conservative and auditable; escalate anything ambiguous to the judgment layer.

**Acceptance for §4:** Given a completed run, MandalaThread returns the full typed metrics + signoff
model from the structured surfaces (no log scraping for anything the aggregate provides),
and can programmatically mutate one config parameter and re-run from a classified outcome.

---

## 5. MCP tool surface

Expose orchestration verbs and — more importantly — introspection verbs. Follow
SilkRoute/DriftPin conventions. Indicative set (name to match house style):

- `synthesize(design, config)` → structured synth result
- `harden(design, config)` → run full flow → structured run result
- `run_signoff(run)` → structured DRC/LVS/STA/antenna model
- `get_metrics(run)` → typed metrics model
- `get_violations(run, kind?)` → typed violation records
- `mutate_config(config, change)` → new config object (pure)
- `iterate(design, config, goal, budget)` → run the §4 loop, return history + final state

Tools return **structured objects**, not prose. The agent reasons over them.

---

## 6. First target — end-to-end proof (build last, this is the milestone)

Goal: prove MandalaThread drives a real design from RTL to a manufacturable layout, ingests the
reports, and closes at least one iterate loop — on a Tiny-Tapeout-sized block.

**Acceptance oracle — reach the milestone in CI, fabricate optionally.** Tiny Tapeout's
`tt-gds-action` already runs the full harden → DRC → LVS → gate-level cocotb →
logic-equivalence (eqy) suite in CI, for free, without submitting to a shuttle. A green run
exercises the *exact* checks a real shuttle uses — so the entire "definition of done" below is
achievable in CI/sim with no fabrication. Treat a green `tt-gds-action` run as the M4
acceptance gate; treat physical fabrication as an **optional scheduled capstone** (lowest
risk: Tiny Tapeout SKY130, deadline ~2026-09-07 — re-confirm on the live app), not a blocker.
*(See `docs/decisions.md` D-004.)*

### Target selection

1. **Smoke test first:** use the canonical LibreLane/OpenLane example design (e.g. the
   serial-parallel multiplier `spm`, or whatever minimal example the installed LibreLane
   ships). This validates the plumbing with a known-good design before adding TT
   constraints.
2. **Real first target:** a small, fully digital, deterministic block sized for a single
   **Tiny Tapeout tile** — e.g. a UART, SPI peripheral, or compact FSM — wrapped in the
   current Tiny Tapeout template (correct top-level pinout/wrapper for the target PDK).
   Pick SKY130 or IHP per current shuttle availability.

Keep it digital. Do **not** attempt analog/RF here — there is no open auto-P&R for it, and
the bring-up target is digital by design. (Analog is a *separate* accepted assist track —
D-011 / §7 — not part of this first-target path.)

### Definition of done (all must hold)

1. MandalaThread runs the full flow **headlessly** on the target via a single entrypoint and
   produces a GDSII.
2. MandalaThread ingests metrics + signoff into the §4 typed model **from the structured
   surfaces** (LibreLane metrics / OpenROAD API / parsed signoff), not by log scraping.
3. MandalaThread demonstrates **one closed-loop iteration**: detect a violation or suboptimal
   metric, mutate config, re-run, and show the metric improve — with the decision and diff
   recorded in the run history.
4. Final GDSII **passes DRC** (Magic + KLayout) and **LVS** (Netgen), with antenna checks
   clean.
5. The design **fits a Tiny Tapeout tile** footprint for the chosen PDK.
6. The whole thing is **reproducible**: checked-in RTL, config, and a documented command;
   green on the CI runner (per the §2 ARM caveat).

A demo design that fits a TT tile and passes signoff under MandalaThread's own orchestration +
one proven iterate loop = harness validated end to end.

---

## 7. Non-goals / scope boundaries

- **No advanced nodes.** Target 130–180nm open PDKs. Not chasing 5nm.
- **No analog / RF auto-place-and-route.** No open tool does this. MandalaThread *assists*
  analog/RF (sim sweeps, DRC, layout checks) but never claims to automate it. *The opt-in
  **assist** extension is accepted scope (ADR **D-011**, **Accepted** 2026-06-21; assessment
  `docs/mixed-signal-analog-rf.md`; A-track A1+) — orchestrating open simulation
  (ngspice/Xyce), physical verification (Magic/Netgen/KLayout), and (for RF) EM, with the same
  structured-data + closed-loop + judgment discipline as the digital flow. The auto-P&R
  non-goal here still stands — any analog auto-layout is a sandboxed, DRC/LVS/re-sim-gated
  research plugin (the D-003 posture), and RF/EM is research-only.*
- **No re-implementation of engines.** Orchestrate and interpret only.
- **No shipping of gratis vendor tools.** Wrap Vivado/Quartus for FPGA/HIL; never
  redistribute.
- **No GUI.** Headless and scriptable throughout (Hearthbay handles human-facing monitoring
  separately).

---

## 8. Build order (milestones)

> **Status (2026-06-13):** M0–M3 done; M4 first-target hardened locally & clean, GL harness
> staged; M5 governance + release pinning done. O-B resolved (D-009). Only the green TT gate on
> GitHub remains. See `docs/decisions.md` D-008/D-009 and `designs/tt_um_tapewright_pwm/README.md`.

- ✅ **M0 — Environment.** LibreLane 3.0.4 + sky130A installed via Nix + ciel; `--smoke-test`
  passes; `spm` runs to clean GDSII. API verified in `docs/librelane-api-notes.md`. Runbook:
  `docs/m0-setup.md`.
- ✅ **M0.5 — Verification on-ramp.** `mandalathread.verify` parses cocotb JUnit `results.xml`
  into typed pass/fail (unit-tested). A cocotb testbench ships with the TT design. *(slang
  `--ast-json` compile gate: not yet wired.)*
- ✅ **M1 — Plugin layer (§3).** `mandalathread.flow` wrapper returns a structured `RunResult`;
  custom Step (`mandalathread.steps`) subclasses `librelane.steps.Step` in the env; config-as-data.
- ✅ **M2 — Report surface (§4).** Typed model ingested from the real `metrics.json`
  (METRICS 2.1); pattern recipe table + classifier; config-mutation + re-run via the loop.
- ✅ **M3 — MCP surface (§5).** `mandalathread.mcp_server` (8 tools) + the `mandalathread` CLI;
  `iterate` loop drives live LibreLane (proven on the TT tile: ingested → classified clean →
  accepted).
- ◑ **M4 — First target (§6).** ✅ smoke test (`spm`); ✅ TT-tile design hardened to clean
  signoff, fits a 1×1 tile, via one headless entrypoint; ✅ cocotb testbench passes on real
  RTL (`mandalathread verify`); ✅ live closed loop on an induced setup violation (detect → apply
  resizer recipe → re-run → 6→3 violations → escalate to judgment); ✅ `tt-gds-action@ttsky26c`
  gate captured in `designs/tt_um_tapewright_pwm/tt-submission/`; ✅ GL cocotb harness staged
  (`tt-submission/test/{tb.v,test.py,Makefile}`, info.yaml reshaped to `yaml_version: 6`); ✅
  live `congestion_lower_util` demo on a dense MAC (`designs/congestion_demo/`, util
  87.8→75.3%, escalates the setup gap), with congestion→clean convergence unit-tested.
  **Remaining:** run the TT gate on GitHub against a template-derived repo.
- ◑ **M5 — Harden.** ✅ harness CI (`.github/workflows/ci.yml` runs pytest); ✅ governance
  (`LICENSE`/`CLA`/`GOVERNANCE`/`TRADEMARKS`/`CODE_OF_CONDUCT`/`SECURITY`/`CONTRIBUTING`/`NOTICE`);
  ✅ reproducible release pinning (`RELEASING.md` + `CHANGELOG.md` + pyproject metadata).
  **Remaining:** the TT gate green on GitHub (shared with M4).

---

## 9. Open questions (resolve as you go; record decisions in `docs/decisions.md`)

- ~~Final project name (see header).~~ **Resolved → MandalaThread** (`docs/decisions.md` D-007).
- ~~Target PDK for the first tapeout (SKY130 via ChipFoundry vs. IHP SG13G2).~~ **Resolved →
  SKY130 via Tiny Tapeout `TTSKY26c`, deadline 2026-09-07** (`docs/decisions.md` D-009).
- ~~Exact LibreLane Step/State/Variable API for the pinned version (§3 agent task).~~
  **Resolved (`docs/decisions.md` D-008 / O-C):** verified against 3.0.4 in
  `docs/librelane-api-notes.md`.
- ~~ARM (M4) support status for the full toolchain, and the fallback if not clean (§2).~~
  **Resolved (`docs/decisions.md` D-001):** LibreLane supports aarch64 via Nix/Docker;
  residual check is the Nix cache hit rate. x86 builder kept only as fallback.
- ~~Where Edalize/FuseSoC enters (FPGA/HIL leg) vs. staying LibreLane-only for the digital
  flow milestone.~~ **Resolved (`docs/decisions.md` D-002):** LibreLane-native for the digital
  flow (its `State` JSON is the surface); Edalize/FuseSoC only for the sim/FPGA leg. There is
  no LibreLane Edalize backend, and Edalize abstracts invocation, not result parsing.
