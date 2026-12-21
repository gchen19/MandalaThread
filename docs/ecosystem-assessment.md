# MandalaThread — Ecosystem Assessment & First Problems

> Companion to `mandalathread-spec.md`. Captures a 2026-06-12 research pass on the
> ecosystem the spec depends on: what repositories to build on, what to skip, and a
> concrete first set of problems. All claims are sourced; uncertainty is flagged.
> Re-verify version numbers and shuttle dates at build time — this field moves fast.

---

## 0. TL;DR

- **The spec is accurate.** Build it roughly as written. LibreLane (3.0.4), FOSSi
  stewardship, ChipFoundry-as-eFabless-successor, the `State`/`Step`/`Flow`/`Config` API,
  and SKY130/IHP-SG13G2/GF180MCU are all confirmed against primary sources.
- **One worry is now resolved:** LibreLane officially supports **aarch64** (Apple Silicon)
  via Nix and Docker. The M4 Mac mini CI path is viable natively — no x86 emulation needed
  for LibreLane. (Raw OpenROAD-from-source on M-series is still occasionally rough; go
  through LibreLane's Nix packaging, which pins known-good aarch64 builds.)
- **LibreSilicon (LSA): do NOT put on the critical path.** It's an open *fab process*
  effort (a different layer of the stack), the flagship org is dormant, and the one live
  component is a two-person standard-cell *generator*. Bookmark it as a future optional
  plugin; nothing more.
- **The big shortcut:** Tiny Tapeout's `tt-gds-action` already runs the *entire* §6
  definition-of-done (LibreLane harden + DRC + LVS + gate-level cocotb + logic-equivalence)
  in CI, **for free, without submitting to a shuttle.** MandalaThread's end-to-end milestone can
  be reached and iterated entirely in CI/sim. Physical fabrication becomes an optional,
  scheduled capstone, not a prerequisite.
- **Add a verification on-ramp the spec under-weights:** start with cocotb+Verilator
  structured pass/fail before any P&R. It's the tightest, cheapest, fully-structured agent
  loop in the stack and the foundational skill everything else builds on.

---

## 1. Repositories to build ON (the real dependency graph)

The spec names most of these. The ones in **bold** are not in the spec and should be added.

### Core digital flow (the spine — orchestrate, never reimplement)
- **LibreLane** — `github.com/librelane/librelane`, v3.0.4 (2026-06-07). The flow + plugin
  surface. `Classic` flow confirmed (OpenLane-compatible, battle-tested on SKY130 tapeouts);
  new `Chip` flow adds pad-ring/padframe. **`State` serializes to JSON with a metrics dict —
  this is your primary structured surface**, exactly the §4 ingestion point.
- **OpenROAD** — `github.com/The-OpenROAD-Project/OpenROAD`. Physical-design engine LibreLane
  Steps call. Has a Python API and **METRICS 2.1** native JSON reporting (`report_flow_metrics`
  → area/util/slack/timing/DRC counts). Use for finer-grained queries than the aggregate.
- **Engines:** Yosys (+ABC), Magic, KLayout, Netgen, OpenSTA — all libre, as the spec says.

### FOSSi support tooling (add these by name — M0 depends on them)
- **`ciel`** — `github.com/fossi-foundation/ciel`. The open **PDK version manager**
  (successor to volare; actively maintained, updated 2026-06-08). This is how you install
  and pin SKY130/GF180/IHP. The spec says "install a PDK" without naming the tool — it's ciel.
- **`nix-eda`** — `github.com/fossi-foundation/nix-eda`. The Nix flake that makes the whole
  toolchain reproducible *and* is what gives you clean aarch64. This is the substrate that
  resolves the §2 ARM risk.
- **`librelane-action`, `verilator-action`** — FOSSi GitHub Actions for CI.
- **`cace`** — Circuit Automatic Characterization Engine (relevant later for analog-assist).

### Tiny Tapeout tooling (promote to first-class — see §3)
- **`tt-gds-action`** — `github.com/TinyTapeout/tt-gds-action`. **Runs the full
  harden→DRC→LVS→gate-level-cocotb→eqy suite in CI without submitting.** This is, in effect,
  a ready-made implementation of the §6 acceptance flow. Treat it as a reference target and
  a free oracle, not something to reinvent.
- **`tt-support-tools`** + the per-shuttle **submission template** — the `tt_um_*` wrapper,
  `info.yaml` schema, cocotb harness. The fixed tile interface is the bounded target an
  agent loop wants.
- **`microlane`** (`github.com/htfab/microlane) — minimal fully-local TT-style flow; good
  offline fallback target.

### Verification / FPGA leg (the spec's Edalize/FuseSoC bet — confirmed, with a caveat)
- **Edalize / FuseSoC** — `github.com/olofk/edalize` (0.6.8, 2026-04-24) and
  `olofk/fusesoc` (2.4.6, 2026-05-10), both actively maintained. The **EDAM** model is a
  plain JSON/YAML dict — a natural MCP payload; switch sim/FPGA/ASIC backends by changing one
  string. **Caveat:** Edalize abstracts *invocation*, not *result normalization* — you still
  parse each tool's output. And there is **no LibreLane-specific backend** (only
  `openlane.py`/`openroad.py`). **Decision: stay LibreLane-native for the digital flow; use
  Edalize only for the sim/FPGA leg.** (Resolves a §9 open question.)
- **cocotb** (2.0.1) — Python testbenches; emits JUnit `results.xml` + `get_results()`.
  **The single tightest generate-test→run→parse-pass/fail loop in the stack.** FOSSi-stewarded.
- **Verilator** (5.042) — fast sim; `--json-only` AST, `--coverage`. **slang** (11.0,
  `MikePopoloski/slang`) — `--ast-json` gives a fully elaborated, type-checked AST: the
  cleanest "does this compile / is it structurally sane" gate. **Icarus** as a 4-state
  fidelity backend for cocotb.
- **Verible** (rolling) — SV lint/format/parse. **Correction to assumptions:** the *linter*
  emits **text, not JSON**; only `verible-verilog-syntax` exports JSON (CST). For structured
  semantic checks prefer slang `--ast-json`.
- **FPGA (optional leg):** Yosys (0.66) + nextpnr (0.10) + **IceStorm (iCE40)** is the most
  mature fully-open end-to-end flow; ECP5 (Trellis) and Gowin (Apicula) also work. Best cheap
  board: **iCEBreaker** (~$69). **F4PGA is effectively dead** (stalled since ~2024) — if you
  ever need Xilinx-7 open flow, it's **openXC7** (`openXC7/nextpnr-xilinx`, active), not F4PGA.
- **Renode** (1.16.1) — Verilator co-sim for firmware-in-the-loop. Advanced/optional, not an
  on-ramp; no native structured-result API.

### Prior art to study (don't duplicate; borrow)
- **MCP4EDA** (`github.com/NellyW8/MCP4EDA`, arXiv:2507.19570) — the closest existing thing:
  an MCP server wrapping Yosys/Icarus/GTKWave/KLayout/**OpenLane** for Claude Desktop/Cursor.
  **Research-grade, OpenLane-based (not LibreLane).** MandalaThread differentiates by being
  LibreLane-3.x-native, ingesting `State`/METRICS-2.1 JSON, and closing the iterate loop.
- **ORFS-agent** (arXiv:2506.08332, UCSD) — LLM agent for **parameter tuning** of the flow
  (~2.7% wirelength/clock gain, 40% fewer iterations). Directly relevant to the §4 iterate
  loop's judgment layer — read before designing the loop.
- **AutoEDA** (arXiv:2508.01012) — MCP-based RTL→GDSII task decomposition. No public code found.

---

## 2. LibreSilicon (LSA) — verdict: skip now, bookmark for later

**What it is:** primarily an effort to create an open-source semiconductor *manufacturing
process* (their own 1µm node, LS1U) plus an associated open PDK — **a different layer than
MandalaThread's** (MandalaThread sits on the digital tool-flow over *existing* commercial open PDKs).
"LSA" = **Libre Silicon Alliance**, the name of the GitHub org itself, not a cell-library acronym.

**Status:** The flagship org (`github.com/libresilicon`) is largely **dormant** (most repos
last touched 2018–2019). Active work moved to personal repos — notably **StdCellLib**
(`github.com/thesourcerer8/StdCellLib`, last push 2026-06-07), a **two-person** standard-cell
*generator* (targets LS1U/SKY130/GF180/IHP). All their fabricated silicon to date is
**characterization/test structures, not working digital product**; their own LS1U process is
unproven in a real fab. They are **absent from mainstream FOSSi coverage**.

**Why skip it for the critical path:**
1. **Mission mismatch** — open fab process vs. digital tool-flow over open PDKs.
2. **Maturity gap** — for SKY130/GF180/IHP digital, the silicon-proven path is the
   foundry-provided libraries (`sky130_fd_sc_hd` etc.). LibreSilicon's generated cells would
   *add* verification risk, not reduce it.
3. **Sustainability risk** — two-dev effort, dormant flagship repos.

**Where it could matter later (low priority):** its StdCellLib *generator* is the one live,
on-topic asset and notably targets IHP SG13G2. If MandalaThread ever wants to *generate/augment*
cell libraries (custom drive strengths, or a PDK lacking a good open library), evaluate it as
a sandboxed, optional plugin — with the foundry library always the trusted default. Track
`thesourcerer8/StdCellLib`; integrate nothing now.

---

## 3. Real-silicon targets (2026) and the milestone shortcut

| Target | Cost | Interface | Loop speed | Use as |
|---|---|---|---|---|
| **`tt-gds-action` in CI** (no submit) | **$0** | `tt_um_*` tile | minutes, repeatable | **the M4 acceptance oracle** |
| **Tiny Tapeout SKY130** (TTSKY26c) | ~low hundreds $ | `tt_um_*` (8in/8out/8bidir + clk/rst_n, 160×100µm tile) | ~1yr to silicon | **physical capstone** |
| ChipFoundry chipignite (Caravel/OpenFrame) | $14,950 | `user_project_wrapper` / padframe, ~10mm² | ~1yr | only once tile loop is solid |
| IHP SG13G2 open MPW | ~€900–7300/mm² | IHP flow, Apache-2.0 required | ~6mo | European/BiCMOS route, later |

**Key insight:** the §6 "definition of done" (headless RTL→GDSII, structured ingest, one
iterate loop, DRC+LVS+antenna clean, fits a TT tile, reproducible in CI) is **fully
achievable through `tt-gds-action` with zero fabrication.** A green `tt-gds-action` run *is*
"taped out in simulation" against the exact checks a real shuttle uses. So:

- **M4 milestone = green `tt-gds-action` on an MandalaThread-driven design**, with one closed
  iterate loop recorded. Free, fast, repeatable.
- **Physical tapeout = optional capstone.** If desired, the lowest-risk route is **Tiny
  Tapeout SKY130 TTSKY26c, submission deadline ~2026-09-07** (≈3 months runway). The GF180
  shuttles (TTGF26a/b) close ~2026-06-22 — too soon unless the harness is already done.
  *(Re-confirm all shuttle dates on the live app before committing money.)*

This reframes physical fab from a blocking dependency into a `/schedule`-able event keyed to a
real, quotable deadline.

---

## 4. First set of problems (ordered)

A natural progression by speed-to-first-win × feedback tightness × learning value. Problems
P0–P3 map onto spec milestones M0–M2; P1 is the on-ramp the spec under-weights; P4 is M4 via
the §3 shortcut. The FPGA problem is an optional, parallel, motivational track.

**P0 — Stand up the environment (M0).**
Install LibreLane 3.0.4 via **Nix on the M4 Mac**; install SKY130 via **ciel**; run the
canonical **`spm`** smoke test headlessly. *First risk to retire:* empirically check the
**aarch64-darwin Nix binary-cache hit rate** for the pinned toolchain (some EDA derivations
may build from source). Then write `docs/librelane-api-notes.md` by introspecting the
installed `Step`/`State`/`Flow`/`Config`/`DesignFormat` classes — pin the exact API.

**P1 — Structured verification loop (NEW on-ramp; precedes P&R).**
Build the cocotb+Verilator tool first: agent writes RTL + a cocotb testbench, runs it, and
ingests **`results.xml` (JUnit)** as typed pass/fail; add **slang `--ast-json`** as the
"does it compile / is it sane" gate. This is the tightest fully-structured loop in the stack,
costs nothing, and teaches the foundational RTL+TB-repair skill before any physical design.
Drive via Edalize (Verilator/Icarus backend) so the same payload later reaches the FPGA leg.

**P2 — Plugin layer (M1, §3).**
Flow wrapper returning a **structured run handle** (run dir, final `State`, metrics path) —
not a string. One trivial MandalaThread-authored custom `Step` (metric-annotation/no-op) proving
injection. Config authored/mutated as structured objects (no hand-edited files in the loop).

**P3 — Report surface + iterate loop (M2, §4).**
Parse LibreLane `State`/aggregated metrics JSON + OpenROAD METRICS-2.1 + parsed signoff into
the typed model (timing/area/routing/signoff/power/provenance). Seed the conservative
pattern recipe table (antenna→diode, setup-slack→constraint/resize, congestion→lower util).
Implement config-mutate + re-run from a classified outcome. (Read ORFS-agent first — it's
the same loop for the tuning case.)

**P4 — End-to-end target via the TT shortcut (M4, §6).**
Wrap a small fully-digital block (UART / SPI peripheral / compact FSM) in the current
`tt_um_*` template. Drive it to a **green `tt-gds-action`** run = full signoff in CI. Show
one closed iterate loop improving a metric, with the decision + config diff in run history.
This satisfies the entire §6 definition-of-done with no fabrication. *Optional capstone:*
submit to TTSKY26c (~2026-09-07).

**P-opt — FPGA demo (optional, parallel, not critical path).**
Yosys+nextpnr+IceStorm to an **iCEBreaker** (iCE40), "observe it run" via a UART loopback the
harness reads over serial. Visceral and motivating, exercises a second fully-open stack, but
*divergent* from the ASIC end-goal (different timing model/primitives) and the "observe it
run" signal is harder to structure than a sim XML. Good for morale/demos, not for the silicon
critical path. (Use openXC7, not the dead F4PGA, if Xilinx-7 is ever needed.)

---

## 5. Suggested edits to the spec

- **§2 ARM risk:** downgrade from open risk to "resolved via LibreLane Nix/aarch64; verify
  cache hit rate." Note raw OpenROAD-from-source on M-series is the rough part, avoided by
  using LibreLane's packaging.
- **Name the tools:** add **ciel** (PDK manager) and **nix-eda** to §2/M0 explicitly.
- **§6 / M4:** add `tt-gds-action` as the acceptance oracle; reframe physical fab as an
  optional scheduled capstone, not a blocking step.
- **Add a verification milestone** before M1: the cocotb/Verilator structured loop (P1).
- **§9 open question (Edalize entry point):** resolved — LibreLane-native for digital flow,
  Edalize for sim/FPGA leg only.
- **Prior art:** add MCP4EDA / ORFS-agent / AutoEDA to a "related work / differentiation"
  note so the project's novelty (LibreLane-3.x-native + structured iterate loop) is explicit.

---

## Sources

LibreLane: https://github.com/librelane/librelane ·
https://librelane.readthedocs.io/en/latest/reference/architecture.html ·
https://fossi-foundation.org/blog/2026-04-14-ecl96
FOSSi org / tooling: https://github.com/fossi-foundation ·
https://github.com/fossi-foundation/ciel · https://github.com/fossi-foundation/nix-eda
OpenROAD + metrics: https://github.com/The-OpenROAD-Project/OpenROAD ·
https://openroad-flow-scripts.readthedocs.io/en/latest/contrib/Metrics.html
ARM build status: https://github.com/The-OpenROAD-Project/OpenROAD/discussions/9033 ·
https://github.com/The-OpenROAD-Project/OpenROAD/issues/9895
PDKs: https://github.com/fossi-foundation/gf180mcu-pdk · https://github.com/IHP-GmbH/IHP-Open-PDK ·
https://skywater-pdk.readthedocs.io/en/main/contents/libraries/sky130_fd_sc_hd/README.html
Tiny Tapeout: https://tinytapeout.com/ · https://tinytapeout.com/chips/ · https://tinytapeout.com/specs/ ·
https://github.com/TinyTapeout/tt-gds-action · https://github.com/htfab/microlane
ChipFoundry: https://chipfoundry.io/ · https://chipfoundry.io/faqs · https://github.com/chipfoundry/caravel
IHP open MPW: https://www.ihp-microelectronics.com/services/research-and-prototyping-service/fast-design-enablement/open-source-pdk ·
https://dk.ihp-microelectronics.com/OpenSourceRequest.php
Edalize/FuseSoC: https://github.com/olofk/edalize · https://github.com/olofk/fusesoc ·
https://edalize.readthedocs.io/en/latest/edam/api.html
Verification: https://docs.cocotb.org/en/stable/building.html · https://github.com/verilator/verilator ·
https://github.com/MikePopoloski/slang · https://github.com/chipsalliance/verible
FPGA: https://github.com/YosysHQ/icestorm · https://github.com/openXC7/nextpnr-xilinx · https://nlnet.nl/project/openXC7/
LibreSilicon: https://github.com/libresilicon · https://github.com/thesourcerer8/StdCellLib ·
https://libresilicon.com/ · https://fossi-foundation.org/blog/2025-08-18-ecl88
Prior art: https://github.com/NellyW8/MCP4EDA · https://arxiv.org/abs/2506.08332 · https://arxiv.org/abs/2508.01012
