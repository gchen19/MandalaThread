# Mixed-Signal / Analog / RF — can MandalaThread do it, and what would it take?

> **Scope of this document.** A grounded assessment of whether MandalaThread's harness can
> extend from the **digital** RTL→GDSII flow to **mixed-signal**, **analog**, and **RF**
> design, what each of those actually requires, where the open-tool ecosystem stands, and a
> phased path that respects MandalaThread's existing thesis. This is an analysis + proposal, not a
> commitment. It does **not** overturn spec §7 (analog/RF is a non-goal) — it scopes what an
> *opt-in extension* would look like and recommends a first ADR.

---

## TL;DR

**Can it today? No — and that is by design.** MandalaThread is a judgment/interpretation layer
over the **open digital** flow (LibreLane / OpenROAD). Spec §7 is explicit: *no analog/RF
auto-place-and-route* — because **no open tool does this turnkey**. MandalaThread "may *assist*
analog/RF later (sim sweeps, DRC, layout checks) but never claims to automate it."

**Can it be extended to *assist*? Yes, and the fit is better than it first looks.** MandalaThread's
core thesis — *structured data in, typed data out, a closed iterate loop, escalate taste to a
judgment layer* — maps almost perfectly onto the part of analog design that **is** automatable:
**simulation-driven sizing and verification sweeps** (DC/AC/transient/noise across corners and
Monte Carlo), and **signoff gating** (DRC/LVS/antenna), which MandalaThread already ingests for
digital. The part that is **not** open-automatable — **analog placement & routing** — stays a
human/assisted activity, exactly as the digital flow keeps Yosys/OpenROAD as engines MandalaThread
never re-implements.

So the honest framing is a **spectrum of effort**:

| Track | What it means | MandalaThread fit | Effort | Blocking open-tool gap |
|---|---|---|---|---|
| **Mixed-signal (digital-on-top)** | Digital core + hardened analog macros, integrated & LVS'd as one chip | **High** | **Low–Med** | None blocking — it's mostly the digital flow + macro/abstract handling + full-chip LVS |
| **Analog (sim-driven)** | Size/verify an analog block against a spec via simulation loops | **High** | **Medium** | Robust SPICE-output ingest + spec model; layout stays assisted |
| **Analog layout automation** | Auto-place-and-route an analog block | **Low** | **High / research** | No turnkey open APR (ALIGN/MAGICAL are research-grade) |
| **RF** | + EM-aware passives, S-parameters, distributed structures | **Low–Med** | **High** | EM solver integration, passives synthesis, RF-specific verification |

**Recommendation:** if this arc is pursued, start with **mixed-signal integration** and the
**analog sim-driven sizing loop** on a process built for analog — **IHP SG13G2** (open SiGe
BiCMOS, the natural RF/analog target) or **GF180MCU** (5 V analog-friendly), both already
present as `mandalathread.pdk` profiles. Treat analog *layout* automation and *RF* as research
spikes behind a sandboxed-plugin boundary, mirroring the D-003 stance on cell-library
generation. See [Proposed phasing](#proposed-phasing-aanalog-arf) and
[Recommended decision](#recommended-decision).

---

## 1. What MandalaThread supports today (baseline)

Purely **digital** RTL→GDSII, end to end, with a closed loop on top:

- **Drive** LibreLane (Yosys → OpenROAD → Magic/KLayout/Netgen) headlessly → typed `RunResult`.
- **Ingest** OpenROAD METRICS 2.1 `metrics.json` → typed `RunMetrics` (timing / area / routing
  / signoff / power / provenance) — from structured surfaces, never log scraping (D-002).
- **Classify** a run: clean / pattern-known / needs-judgment / flow-error.
- **Iterate**: conservative recipes (antenna→diodes, setup→resizer, congestion→lower util),
  a **regression guard**, **flow-error recovery**, **persistent history**, an LLM-backed
  **judgment** layer for taste-laden changes, and a Pareto **optimize** mode.
- **Verify** via cocotb (JUnit → typed pass/fail), gated into `iterate`.
- **Sign off** against the `tt-gds-action` oracle (DRC + LVS + gate-level cocotb).
- **Multi-PDK as data** (`pdk.py`): sky130 (validated), GF180MCU, IHP SG13G2 (best-effort).

Everything is *digital-flow-shaped*: synthesizable RTL, a cell library, automatic place &
route, static timing. That shape is exactly what makes analog hard — none of it transfers
directly.

---

## 2. Why analog / mixed-signal / RF is fundamentally different

The digital flow is automatable because the problem is **discretized**: a finite standard-cell
library, a clock, gate-level equivalence, and a closed-form-ish timing/area objective. Analog
has none of those clean handles:

- **No standard cells, no auto-P&R.** Analog devices are continuously sized (W/L, multiplicity,
  finger count) and placed for **matching, symmetry, parasitic minimization, and thermal
  gradients** — constraints with no open turnkey solver. Layout is schematic-driven and largely
  manual or assisted.
- **The spec is a multi-axis analog target,** not "meet timing": gain, unity-gain bandwidth,
  phase margin, slew rate, noise, offset, PSRR/CMRR, THD, power — each a curve over frequency,
  temperature, supply, and process corners, plus **Monte Carlo** mismatch.
- **Verification is simulation,** not logic equivalence: SPICE DC/AC/transient/noise/.MC across
  corners, and **post-layout** re-simulation with extracted parasitics (the layout *changes the
  answer*).
- **Mixed-signal** adds the seam: co-simulating a digital block (event-driven) with an analog
  block (continuous), and integrating + verifying (LVS) a chip that is part-synthesized,
  part-handcrafted.
- **RF** adds **electromagnetics**: inductors, transmission lines, and matching networks need
  field solvers (S-parameters), and verification includes things like stability, noise figure,
  and harmonic balance — well outside a digital STA worldview.

This is why the spec keeps it out of scope. The opportunity is not to *automate* analog — it's
to bring MandalaThread's **structured-data + closed-loop + judgment** discipline to the parts of
analog that are *already tool-driven but un-orchestrated*: simulation sweeps and signoff.

---

## 3. The open-tool landscape (what we'd orchestrate, not re-implement)

MandalaThread's rule is "don't reinvent the engines." Here are the engines an analog/MS/RF
extension would orchestrate, with maturity called out honestly:

**Simulation (mature):**
- **ngspice** — the workhorse open SPICE; DC/AC/transient/noise/Monte Carlo; structured output
  via raw files. Sky130/GF180 models ship with the open PDKs.
- **Xyce** (Sandia) — parallel SPICE for large/long sims; **harmonic balance** (useful for RF);
  good for corner/MC fan-out.
- **OpenVAF** — compiles **Verilog-A** compact models to OSDI for ngspice/Xyce (custom devices,
  behavioral models).

**Schematic / netlist (mature):**
- **Xschem** — schematic capture → SPICE netlist; the de-facto open analog front-end (sky130
  has an Xschem PDK).
- **ngspice/Xyce netlists** themselves are a perfectly good structured input.

**Layout & physical verification (mature, already in MandalaThread's stack):**
- **Magic** — layout, **DRC**, parasitic **extraction** (RC), device recognition.
- **KLayout** — layout, DRC, scripting (Python/Ruby), GDS handling.
- **Netgen** — **LVS** (schematic-vs-layout) — the gate for mixed-signal full-chip integration.

**Analog layout automation (research-grade, the real gap):**
- **ALIGN** (Intel/DARPA IDEA) and **MAGICAL** (UT Austin) — analog place-and-route research
  frameworks, sky130-targeted, *not* turnkey or silicon-proven for arbitrary blocks. These are
  the closest thing to "analog auto-layout" and would be **sandboxed optional plugins**, never
  the trusted default — the same posture as D-003 (LibreSilicon StdCellLib).

**RF-specific (mixed maturity):**
- **openEMS** — FDTD electromagnetic field solver (inductors, transmission lines, antennas).
- **scikit-rf** — Python S-parameter / network analysis (touchstone files, matching, plotting).
- **Qucs-S / Qucsator** — RF circuit simulation front-ends (can drive ngspice/Xyce).
- EM **passives synthesis** (inductor/transformer geometry → model) has no strong open turnkey
  tool — this is the hardest RF gap.

**PDKs (process matters a lot here):**
- **sky130** — mixed-signal PDK; has analog primitives and an Xschem/Magic analog flow. Fine for
  MS and baseline analog; modest RF.
- **GF180MCU** — 5 V analog-friendly; good for power/analog blocks.
- **IHP SG13G2** — open **SiGe BiCMOS**; HBTs with high fT — *the* open process for analog/**RF**.
  (D-009 already noted IHP's strength is "BiCMOS/analog/RF" and flagged "revisit if MandalaThread
  extends to analog" — this document is that revisit.)

**Takeaway:** simulation and physical verification are *mature and structured* — exactly
MandalaThread's wheelhouse. Analog **layout** and **RF EM/passives** are the genuine gaps, and they
stay assistive/research, not automated.

---

## 4. How MandalaThread's architecture maps onto each track

MandalaThread already has the right shape. The three-layer thesis (deterministic / pattern /
judgment) and the data discipline transfer cleanly to the *automatable* parts of analog:

| MandalaThread primitive | Digital meaning | Analog/MS/RF analogue |
|---|---|---|
| `models.RunMetrics` | timing/area/signoff typed | **analog spec metrics**: gain, BW, PM, noise, offset, power, S-params; per-corner / per-MC-sample |
| `ingest` | parse `metrics.json` | parse **ngspice/Xyce raw output**, `.measure` results, touchstone (S-param) files → typed |
| `flow` runner | drive LibreLane | drive **ngspice/Xyce/Xschem/openEMS** headlessly → structured result |
| `config` (config-as-data) | LibreLane YAML mutate/diff | **device sizing** (W/L, fingers, bias) and corner/MC matrices as data |
| `patterns` recipes | antenna→diodes, etc. | conservative **sizing recipes** (e.g. PM too low → increase comp cap; gain low → up gm) |
| `guard` | revert metric regression | revert a sizing change that breaks another spec axis |
| `judgment` | LLM proposes bounded change | LLM proposes a bounded **sizing/topology** tweak from a spec-vs-result context pack |
| `optimize` | PPA Pareto sweep | **analog Pareto** (gain vs power vs area vs noise) — a natural, high-value fit |
| signoff (DRC/LVS) | Magic/KLayout/Netgen | **same tools** — extend typed signoff ingest to analog/full-chip LVS |
| `tiles` / `ttsubmit` | TT tile fit + scaffold | MS-on-TT-analog tile or a process MPW analog submission |

**The strongest fit is the analog sim-driven sizing + optimize loop and full-chip LVS.** The
weakest fit is anything requiring auto-layout or EM synthesis — those need new engines that
don't exist openly.

---

## 5. What each track would actually take

### 5a. Mixed-signal (digital-on-top with analog macros) — *lowest effort, highest leverage*

The common real-world case: a mostly-digital chip with a few hardened analog macros (PLL, LDO,
ADC/DAC, bandgap, SerDes front-end) integrated underneath. Much of this is **already the digital
flow** plus integration plumbing.

What it takes:
- **Macro/abstract handling:** consume an analog macro as a black box — LEF (abstract) + GDS +
  Liberty/behavioral model — and place/route the digital around it. LibreLane already supports
  macros; the work is *typing and gating* the integration (pin/obstruction/PG checks).
- **Full-chip LVS:** extend `ingest` to type **Netgen LVS** results over a hierarchical
  (digital + analog) netlist, not just the digital block. This is the real signoff gate for MS.
- **Mixed-signal co-simulation (optional, harder):** digital (Verilator/cocotb, event-driven)
  ↔ analog (ngspice, continuous). Open co-sim is fiddly; a pragmatic first step is
  **behavioral/Verilog-A or `.lib` models** of the analog macro so the digital testbench sees a
  model, with SPICE-level co-sim as a later spike.
- **Acceptance:** a digital block + a (pre-made) analog macro integrate, route, and pass
  **full-chip LVS + DRC**, with typed signoff — closed and reproducible like the TT gate.

**Effort: Low–Medium.** No blocking open-tool gap. This is the recommended entry point.

### 5b. Analog (simulation-driven sizing & verification) — *high MandalaThread fit*

Make MandalaThread orchestrate the **sim → measure → classify → resize → re-sim** loop against an
analog spec, with layout kept assisted/manual.

What it takes:
- **A SPICE flow wrapper** (`flow`-style) for **ngspice/Xyce**: run a netlist + analysis deck
  headlessly, across **corners** (TT/FF/SS/FS/SF, temp, supply) and **Monte Carlo**, fan out in
  parallel (the `optimize` infra already fans out).
- **A typed analog spec + result model** (`models`): target/achieved gain, UGBW, phase margin,
  slew, noise, offset, PSRR/CMRR, THD, power — per corner and as MC distributions; parse
  ngspice `.measure` / raw output and Xyce output in `ingest`.
- **Sizing-as-data** (`config`): device parameters (W/L, fingers, bias currents) loaded, purely
  mutated, diffed — exactly the config-as-data pattern, applied to a netlist parameter set.
- **Conservative sizing recipes + judgment** (`patterns`/`judgment`): a small table of
  *auditable* moves (PM low → increase Miller cap; gain low → increase gm/length; offset →
  improve matching multiplicity) with the **guard** rejecting any move that breaks another axis;
  taste-laden topology/bias choices escalate to the LLM judgment layer with a spec-vs-result
  context pack.
- **Pareto optimize** (`optimize`): gain/power/area/noise frontier — a genuinely useful,
  well-matched feature.
- **Post-layout verification:** once a layout exists (assisted), **extract parasitics (Magic)**
  and **re-simulate**, comparing pre- vs post-layout spec — typed and gated.
- **Acceptance:** a textbook block (e.g. a two-stage Miller OTA on sky130/GF180) is sized by the
  loop to meet a written spec across corners + MC, with every sizing decision logged and a
  Pareto set reported — the analog analogue of "congestion→clean."

**Effort: Medium.** The engines are mature; the work is the typed spec/result model, the SPICE
wrapper, and the sizing recipes. **Layout stays human/assisted** (or a research-plugin spike).

### 5c. Analog layout automation — *research spike, sandboxed*

Auto-place-and-route of an analog block (matching/symmetry/parasitic-aware).

What it takes:
- Integrate **ALIGN** or **MAGICAL** as a **sandboxed optional plugin** (D-003 posture): trusted
  default is human/assisted layout; the tool's output is always DRC/LVS-gated and re-simulated
  before it's believed.
- Constraint capture (symmetry, matching groups) as data; results never auto-accepted.
- **Acceptance:** a small block laid out by the tool passes DRC/LVS and **post-layout re-sim**
  within spec — explicitly flagged best-effort/experimental.

**Effort: High / research-grade.** Maturity risk is real; keep it firmly optional and gated.

> **Update (2026-06-21) — NO-GO on a readiness finding (D-019).** ALIGN and MAGICAL were probed
> (read-only). Both ship **only mock PDKs** (ALIGN: Bulk45/65nm + FinFET14nm; MAGICAL: `mockPDK`,
> unmaintained since 2021); **neither targets sky130, GF180, or IHP SG13G2**. So an auto-laid block
> can't pass the mandatory **Magic DRC + Netgen LVS + ngspice post-layout re-sim on a real PDK**
> gate — the gate is unreachable, which is the whole point. The blocker is the **PDK abstraction,
> not the circuit** (ALIGN ships `current_mirror_ota`/`five_transistor_ota` examples). A4 closes
> NO-GO; human/assisted layout stays the trusted default. Re-entry: when an open analog-APR tool
> gains a real open-PDK abstraction. Evidence: `spikes/analog-a4-layout/`.

### 5d. RF — *highest effort, hardest open gaps*

Adds electromagnetics and distributed structures on top of 5b/5c.

What it takes:
- **EM simulation** of passives via **openEMS**; **S-parameter** handling via **scikit-rf**
  (touchstone ingest → typed network metrics).
- **RF spec model:** S-parameters, noise figure, gain/match, stability (K-factor), P1dB/IP3;
  **harmonic balance** via Xyce for nonlinear steady-state.
- **Passives synthesis** (inductor/transformer/matching-network geometry → model) — the weakest
  open area; likely parametric-generator + EM-verify rather than true synthesis.
- **Acceptance:** an LNA/matching-network on **IHP SG13G2** meets an S-parameter/NF spec with
  EM-verified passives, typed and logged.

**Effort: High.** Real open-tool gaps (passives synthesis, EM-in-the-loop). Furthest out;
pursue only after 5a/5b prove the pattern, and on **IHP SG13G2**.

> **Update (2026-06-21) — the EM ingest half is proven.** `mandalathread.analog.rf` drives one
> **openEMS** FDTD solve → Touchstone → typed `RFResult`, with RF FoMs (insertion/return loss,
> L/Q/SRF) signed off through the same `AnalogSpec` oracle as the sizing loop. Live proof:
> `spikes/analog-a5-em/` (a SiO₂ microstrip, S11 −33.9 dB / S21 −0.024 dB @ 10 GHz → clean).
> Environment finding: the nixpkgs `openems` package ships the FDTD engine **+ its Octave
> interface** (`AddMSLPort`/`calcPort`), *not* Python bindings — so `EmRunner` drives it via
> Octave (CSXCAD's `.m` files live in the separate `csxcad` store path; both are added to the
> Octave path). What's still open is *passives synthesis* (geometry generation) and the
> NF/HB/stability spec model — the genuine hard gaps. Scope: `docs/arc4-a4-a5-research-scope.md`.

---

## 6. Proposed phasing (A-track: Analog/RF)

Mirrors the existing roadmap's phase style (demo-able acceptance per phase, each making the next
safe). This is a *proposal* gated on a decision to extend scope.

| Phase | Theme | Deliverable | Acceptance | Effort |
|---|---|---|---|---|
| **A0** | Decide + spike | ADR extending §7 scope to *assist* (not automate); a throwaway ngspice run wrapped → typed metrics on one corner | One real ngspice sim ingested into a typed result; ADR accepted | XS |
| **A1** | Analog sim loop | `flow` SPICE wrapper (ngspice first), typed analog spec/result `models`, corner + MC fan-out, `ingest` for `.measure`/raw | A Miller OTA sized to a written spec across corners; Pareto set reported; decisions logged | M |
| **A2** | Sizing recipes + judgment | Conservative sizing recipe table, guard on multi-axis spec, judgment context pack for topology/bias | A failing spec axis is fixed by a guarded recipe; a taste-laden case escalates and is closed by an LLM proposal | M |
| **A3** | Mixed-signal integration | Macro/abstract handling + **full-chip Netgen LVS** typed and gated; behavioral analog model for digital co-sim | Digital + analog macro integrate, pass full-chip DRC/LVS, typed signoff | M |
| **A4** | Post-layout + assisted layout | Magic parasitic extraction + re-sim gate; optional sandboxed ALIGN/MAGICAL spike | Pre- vs post-layout spec compared and gated; (optional) auto-laid block passes DRC/LVS + re-sim — **auto-layout closed NO-GO (D-019): ALIGN/MAGICAL ship mock PDKs only, no sky130/IHP → gate unreachable** | M–L |
| **A5** | RF | openEMS + scikit-rf integration, S-param/NF/HB spec model, parametric passives + EM-verify | LNA/match on IHP SG13G2 meets an S-param/NF spec with EM-verified passives | L — **EM→Touchstone→typed ingest DONE** (`analog/rf.py`, `spikes/analog-a5-em/`, live openEMS microstrip → clean RF signoff); passives *synthesis* + NF/HB remain the open gaps |

**Sequencing rationale:** A1 (sim loop) is the cheapest fully-structured loop and the best fit —
do it first, exactly as M0.5 (verification-first) led the digital build. A3 (mixed-signal) is
the highest *practical* value and mostly reuses the digital flow. A4/A5 are research-grade and
strictly optional.

---

## 7. Process / PDK choice

- **Mixed-signal & baseline analog:** **sky130** (mixed-signal PDK, mature Xschem/Magic analog
  flow, already validated digitally) or **GF180MCU** (5 V analog-friendly). Both are existing
  `mandalathread.pdk` profiles.
- **RF & high-performance analog:** **IHP SG13G2** — open SiGe BiCMOS, the only open process
  with the devices (HBTs) for serious RF. Already a profile (best-effort). Note the IHP shuttle
  cadence/cost caveats in **D-009** (no cheap turnkey TT-IHP window at time of writing) — so RF
  silicon is a real-world-deadline question, not a code one; the *harness* work is independent.

---

## 8. Risks & what stays out of scope

- **Don't over-promise automation.** Keep the spec §7 spirit: MandalaThread **assists** analog/MS/RF
  (sim, sweeps, signoff, sizing recipes, judgment) and **never claims to auto-lay-out analog**.
  Layout automation is a gated, best-effort research plugin or stays human.
- **Maturity risk** concentrates in A4 (ALIGN/MAGICAL) and A5 (EM/passives). Sandbox them; always
  DRC/LVS-gate and re-simulate before trusting any generated layout (D-003 posture).
- **Validation honesty** (D-010 pattern): sizing-recipe tuning is process-specific; carry a
  `validated_pdks`-style caveat and surface — never silently apply — off-process tuning.
- **Co-simulation is hard** in open tools; prefer behavioral/Verilog-A models first, full
  digital↔SPICE co-sim as a later spike.
- **Engines, not re-implementation** (unchanged): orchestrate ngspice/Xyce/Magic/openEMS;
  interpret their structured output; never re-implement a simulator or solver.

---

## Recommended decision

Pursue, if at all, as an **opt-in extension** with a new ADR (proposed **D-011**):

> *MandalaThread extends from digital-only to **assisting** mixed-signal/analog/RF — orchestrating
> open simulation (ngspice/Xyce), physical verification (Magic/Netgen/KLayout), and (for RF)
> EM (openEMS/scikit-rf), with the same structured-data + closed-loop + judgment discipline —
> while explicitly **not** automating analog place-and-route (no turnkey open tool exists; any
> auto-layout is a sandboxed, DRC/LVS/re-sim-gated research plugin, per D-003). First targets:
> the **analog sim-driven sizing loop (A1)** and **mixed-signal full-chip LVS integration (A3)**
> on sky130/GF180; RF (A5) on IHP SG13G2 is a later research arc.*

**Concrete first step (A0, ~hours):** wrap one headless ngspice run of an existing sky130 analog
testbench, ingest its `.measure` output into a typed result, and write the ADR. That single
spike proves the data discipline transfers and de-risks the whole arc before any large build.

---

*See also: [`mandalathread-spec.md`](../mandalathread-spec.md) §7 (non-goals), [`docs/roadmap.md`](roadmap.md)
(digital phases P1–P4), [`docs/decisions.md`](decisions.md) D-003 (sandboxed-plugin posture),
D-009 (IHP analog/RF note), D-010 (PDK-as-data / validation-caveat pattern).*
