# MandalaThread — Decision Log

Lightweight ADRs. One entry per decision. Status: **Accepted** | **Provisional** | **Open** |
**Superseded**. Keep terse; link to `docs/ecosystem-assessment.md` for the evidence and to
`mandalathread-spec.md` for the spec sections affected. Re-verify anything date- or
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

LibreSilicon is an open *fab-process* effort (a different layer than MandalaThread's tool-flow over
existing open PDKs). Its flagship org is dormant; the one live component is a two-person
standard-cell *generator* (`thesourcerer8/StdCellLib`); all fabricated silicon to date is
test/characterization structures. Using it would add verification risk versus the
silicon-proven foundry libraries (`sky130_fd_sc_hd`, etc.). **Decision:** do not integrate.
**Revisit-later trigger:** if MandalaThread needs to *generate/augment* a cell library (custom drive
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

**Superseded (2026-12-21):** the project is renamed **MandalaThread** (repo
`gchen19/MandalaThread`, Python package and CLI `mandalathread`, MCP server
`mandalathread-mcp`, env vars `MANDALATHREAD_*`). The text above records the original naming.

## D-008 — M0/M0.5 bootstrapped on Linux x86-64; core harness implemented
**Status:** Accepted (2026-06-13) · **Affects:** §3, §4, §5, §8

Environment is up (Nix + LibreLane 3.0.4 + sky130A via ciel); `--smoke-test` passes; `spm`
runs end-to-end to a clean-signoff GDSII. The `mandalathread` package implements
models/ingest/config/patterns/iterate/flow/verify/steps/mcp_server/cli with 33 passing tests,
including ingest verified against the **real** spm `metrics.json`, and the introspection path
proven on real run output. The custom Step subclasses `librelane.steps.Step` in the env.
Remaining for M4: a Tiny-Tapeout-tile target + a `tt-gds-action` gate.

## D-009 — First physical tapeout targets SKY130 via Tiny Tapeout `TTSKY26c`
**Status:** Accepted (2026-06-13) · resolves O-B · **Affects:** §2, §9, M4 capstone

The optional physical capstone targets **SKY130** through **Tiny Tapeout
`TTSKY26c`** (ChipFoundry → SkyWater), confirming the prior lean. Submission
deadline **2026-09-07** (verified on the live chips page; re-confirm ~2 weeks out);
~$150 (first-100 individuals) / $300 standard, all-in incl. packaged ASIC + demo
board. Rationale: it is the only candidate that is simultaneously **open, turnkey,
and cheap right now**, and SKY130A is exactly the PDK MandalaThread already hardens
clean on (D-008, the `tt_um_tapewright_pwm` tile) — **zero PDK-migration risk**,
and the `tt-gds-action@ttsky26c` acceptance oracle (D-004) is already staged.

Alternatives considered and rejected for the *first digital* run:
- **IHP SG13G2** — TT-IHP has **no open window** (last `TTIHP26a` closed 2026-03-23);
  the direct IHP open-source MPW is heavyweight (€2,800/mm², 90 mm² pooled minimum,
  bare die) and least documented in the digital LibreLane flow. Its strength is
  BiCMOS/analog/RF (out of scope, spec §7). Revisit if MandalaThread extends to analog.
- **GF180MCU** — viable and *faster to deliver* (~Oct–Nov 2026 via wafer.space's
  TT GF shuttles; officially LibreLane-supported) but offers no advantage over
  SKY130 for a digital block and would mean re-validating on an unfamiliar PDK.
  **Kept as the fallback** if speed-to-silicon ever outweighs reusing the proven path.

Re-confirm at submission: exact `TTSKY26c` close date + tile price on the live TT
calculator; that `@ttsky26c` is still the current shuttle tag. *(Evidence: TT chips
list / FAQ / calculator; IHP MPW schedule; wafer.space GF180 runs; OpenLane2 PDK
docs. spec §2/§9.)*

---

## D-010 — Multi-PDK support is PDK-as-data, not per-PDK code forks
**Status:** Accepted (2026-06-15) · **Affects:** roadmap P4b, `pdk.py`, `patterns.py`,
`ttsubmit.py`

Widening beyond sky130 to **GF180MCU** (the D-009 fallback) and **IHP SG13G2** is done
by capturing what actually differs per PDK as **data** (`mandalathread.pdk.PdkProfile`: the
LibreLane `PDK` values that map to a family, the PDK-root subdir, the std-cell library,
the gate-level cell-model Verilog, and a `validated` flag) rather than branching the
flow/recipe code per PDK.

Rationale: MandalaThread's recipes mutate **flow-level OpenROAD/LibreLane variables**
(`FP_CORE_UTIL`, `CLOCK_PERIOD`, the resizer/diode passes) that exist across PDKs — so
the loop is already PDK-agnostic in *mechanism*. What is PDK-specific is (a) the
gate-level cell models the cocotb `gl_test` needs, and (b) whether a recipe's numeric
*tuning* has been **proven** on that PDK. So recipes carry `validated_pdks` (default
`("sky130",)`) and the harness **surfaces a caveat but never blocks** when applying a
recipe off its validated PDK (conservative + auditable, per the roadmap principles).
All three families are now `validated=True`: sky130 (D-008/D-009) and **GF180MCU + IHP
SG13G2** as of the Arc 2 live closes (2026-06-20, below). Note the two scopes stay
distinct: the *PDK* `validated` flag means a clean live close was proven, while each
*recipe's* `validated_pdks` tracks whether its numeric recovery tuning was exercised
there — GF180 and IHP both closed first-pass (no recovery recipe ran), so recipes still
emit a per-PDK re-tune caveat on gf180mcu/ihp-sg13g2 even though the PDKs are validated.

Alternatives rejected: (1) **per-PDK recipe tables** — premature; the variables don't
change, only the tuning, so a flag is cheaper and honest. (2) **block on unvalidated
PDK** — would break the loop on GF180 for no safety gain; surfacing the caveat in the
trajectory / `classify` output preserves auditability without a dead end.

*(Evidence: the recipe variables verified against LibreLane 3.0.4; profiles checked
against the open_pdks PDK layout. Locked in by `tests/test_pdk.py`,
`tests/test_iterate.py::test_second_pdk_converges_through_same_loop`, and the
`designs/gf180_demo/` config.)*

**Live GF180MCU close (2026-06-20, Arc 2).** `gf180_demo` (`gf180_counter`) hardened
**clean live** through the real LibreLane flow on GF180MCU: DRC 0, LVS clean, antenna 0,
setup/hold met across all PVT corners; 177 instances, 86% util. Toolchain: **LibreLane
3.0.4**; **GF180 PDK via ciel `54435919abffb937387ec956209f9cf5fd2dfbee`** (the hash
LibreLane 3.0.4 pins in `pdk_hashes.yaml`). The golden `tests/fixtures/gf180_demo_metrics.json`
arms `tests/test_pdk_validation.py`, which asserts the close is clean *and* that
`pdk.is_validated("gf180mcuD")` flipped to `True` with it. A harness bug surfaced and was
fixed here: `mandalathread harden` now passes LibreLane's `--pdk` flag (in ciel mode the PDK
*family* is resolved from `--pdk`, defaulting to `sky130A`, so a non-sky130 config alone
landed the lookup in the wrong family's tree — "The PDK gf180mcuD was not found"). Close on
*hardware* (a GF180 shuttle) remains future work.

**Live IHP SG13G2 close (2026-06-20, Arc 2).** `ihp_demo` (`ihp_counter`) hardened
**clean live** on IHP SG13G2 (the open 130nm BiCMOS process): DRC 0, LVS clean, antenna 0,
signoff clean; 194 instances, 71% util. Toolchain: **LibreLane 3.0.4**; **IHP PDK via ciel
`c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c`** (the pinned hash). SG13G2 ships a
LibreLane-native PDK config (`libs.tech/librelane`) with default SCL `sg13g2_stdcell`, so
no explicit `--scl` was needed; the `--pdk` fix above carried over unchanged. The golden
`tests/fixtures/ihp_demo_metrics.json` arms `tests/test_pdk_validation.py` (parametrized
over both GF180 and IHP). Only the *digital* flow is validated here — SG13G2's analog/RF
strength stays out of scope (spec §7, D-011).

---

## D-011 — Analog / mixed-signal / RF is an opt-in *assist* extension, never auto-layout
**Status:** **Accepted (2026-06-21)** — ratified on the A0 spike evidence; supersedes the
Provisional (2026-06-15) proposal · resolves the D-009 "revisit if MandalaThread extends to
analog" trigger · **Affects:** §7 (amended), the A-track roadmap, `docs/mixed-signal-analog-rf.md`

> **Ratified 2026-06-21 (backlog Arc 4).** The concrete first step this ADR asked for was
> delivered by the A0 spike: `spikes/analog-a0/` runs a headless **ngspice-45** sim and
> ingests its `meas` output into a typed `AnalogResult` (RC low-pass: f_3db 997.6 Hz vs 1 kHz
> target, DC gain ~0 dB, −3.01 dB at fc → `clean: true`), proving MandalaThread's
> raw-text→typed-model→JSON discipline transfers to the analog SPICE flow (CI-locked by
> `tests/test_analog_a0_spike.py`, ngspice-free). On that evidence the ADR is **ratified
> Provisional → Accepted and spec §7 amended** to make the assist extension accepted scope.
> The hard boundaries are unchanged: assist-only, never auto-layout/auto-close; any analog
> auto-layout stays a sandboxed DRC/LVS/re-sim-gated plugin (A4), RF/EM stays research (A5).
> **A1 — the analog sim-driven sizing loop — is now sanctioned build work** (`src/mandalathread/
> analog/`). Env for A1: ngspice via `nix shell nixpkgs#ngspice`; IHP ships ngspice models
> incl. the SiGe **HBT**; IHP MOS is PSP-103/OSDI (needs an OpenVAF-compiled `.osdi`).

**Decision.** If MandalaThread extends past digital, it does so as an **opt-in extension that
*assists* analog / mixed-signal / RF** — orchestrating open **simulation** (ngspice / Xyce,
OpenVAF Verilog-A), **physical verification** (Magic / Netgen / KLayout), and, for RF, **EM**
(openEMS / scikit-rf) — with the same *structured-data + closed-loop + judgment* discipline
MandalaThread already applies to the digital flow. It explicitly does **not** automate analog
place-and-route: no turnkey open tool exists, so any auto-layout (ALIGN / MAGICAL) is a
**sandboxed, DRC/LVS/re-sim-gated research plugin**, never the trusted default (the D-003
posture). This does not overturn spec §7's auto-P&R non-goal; it scopes the "may assist later"
clause §7 already allows.

**In/out recommendation: IN — assist-only, phased — gated on maintainer ratification + an A0
spike.** Concretely (see `docs/mixed-signal-analog-rf.md` for the evidence and full A0–A5
phasing):
- **In (strong fit, do first):** the **analog sim-driven sizing loop** (A1) — a `flow` SPICE
  wrapper, a typed analog spec/result model (gain / UGBW / phase-margin / noise / offset / PSRR /
  THD / power, per corner + Monte Carlo), sizing-as-data, conservative sizing recipes + `guard` +
  `judgment`, and a Pareto `optimize` frontier; plus **mixed-signal full-chip LVS integration**
  (A3) — typed Netgen LVS over a digital + analog-macro netlist. Both reuse the existing
  architecture almost verbatim (`models`/`ingest`/`flow`/`config`/`patterns`/`guard`/`judgment`/
  `optimize`).
- **Out / research-only (sandboxed, best-effort):** analog **layout automation** (A4 —
  ALIGN/MAGICAL) and **RF** EM / passives synthesis (A5) — genuine open-tool gaps; always
  re-sim + LVS gated, never auto-trusted.
- **Never:** any claim that MandalaThread auto-lays-out or auto-closes analog. It *assists*; a human
  owns analog layout and taste.

**Process / PDK.** Mixed-signal & baseline analog on **sky130** (mature Xschem/Magic analog flow)
or **GF180MCU** (5 V analog-friendly); **RF / high-performance analog on IHP SG13G2** (open SiGe
BiCMOS, the only open process with HBTs) — all three are already `mandalathread.pdk` profiles. Carry
the D-010 `validated_pdks` honesty for process-specific sizing tuning. Per the D-009 IHP caveat,
RF *silicon* is a real-world shuttle-cost/cadence question; the *harness* work is independent.

**Concrete first step (A0, ~hours) before any large build:** wrap one headless ngspice run of an
existing sky130 analog testbench, ingest its `.measure`/raw output into a typed result, and
ratify this ADR. That single spike proves the structured-data discipline transfers and de-risks
the whole arc — exactly how M0.5 (verification-first) preceded the digital build.

Alternatives considered and rejected:
- **Stay strictly digital (status quo).** Safe, but leaves MandalaThread's best-fit *non*-digital
  opportunity — sim-driven sizing + signoff, which *is* automatable and structurally identical to
  the digital loop — on the table. Remains the default until A0 ratifies this ADR.
- **Ship analog auto-P&R as a headline feature.** Rejected: no silicon-proven open turnkey tool;
  it would over-promise and violate both spec §7 and the D-003 "trusted default" posture.
- **Build RF first (IHP SG13G2).** Rejected as the entry point: highest effort and the hardest
  open gaps (EM / passives synthesis); prove the pattern with A1/A3 first.

*(Evidence: `docs/mixed-signal-analog-rf.md` — open-tool maturity survey (ngspice / Xyce /
OpenVAF / Xschem mature; Magic / Netgen / KLayout already in-stack; ALIGN / MAGICAL
research-grade; openEMS / scikit-rf for RF), the MandalaThread-primitive → analog mapping table,
per-track effort, and the A0–A5 phasing. Relates to D-003 (sandboxed-plugin posture), D-009 (IHP
analog/RF note + revisit trigger), D-010 (PDK-as-data + validation caveat). spec §7.)*

---

## D-012 — SoC vehicle: Tiny Tapeout for silicon; full SoC sim/FPGA-validated; Caravel no-go for now
**Status:** Accepted (2026-06-17) · resolves O-D · **Affects:** `docs/soc-roadmap.md`, §2/§9

**Decision.** **Silicon validation stays on Tiny Tapeout. The full RTOS-capable SoC is validated in
simulation (+ optional FPGA), not silicon.** The **Caravel / ChipFoundry full-chip path is NO-GO at
this time** — the ~$15k/run cost (researched below) is not justified when **sim-tested output meets
the goal**. What *does* go to silicon, at TT cost, is a **CPU-core subsystem with *external* QSPI
memory** (see **D-014**) that confirms the **functional intent of the cores in real silicon**. The
core is **PicoRV32 / VexRiscv-class**; SERV (order 08) stays the tiny-core demo (it can technically
boot Zephyr but is ~kHz-effective). Caravel can be revisited if budget/goal change — the research
below is the basis for an *informed* no-go, not a missing path.

**Why on-chip SRAM had driven a Caravel requirement — and why external QSPI removes it.**
`designs/sram_demo` measured a *single* sky130 1 KB SRAM macro at **~12.7 TT tiles**; tens of KB of
*on-chip* SRAM is 100+ tiles → would need a full-chip harness. **D-014 moves RAM off-chip onto QSPI
PSRAM**, shrinking the on-chip footprint to a **core + QSPI controllers + minimal peripherals that
fits a TT multi-tile** — which is exactly why the Caravel requirement (and its cost) falls away for
the silicon-proof goal. TT also stays the fast per-block gate for the peripherals.

**The external path — researched 2026-06-17 (ChipFoundry chipIgnite), the basis for the no-go.**
The Caravel/OpenLane framework, harness, and SKY130 are fully open and usable. Efabless (original
Caravel/chipIgnite host) **ceased operations in 2025**; **ChipFoundry** continued the chipIgnite
Caravel/SKY130 shuttle (Tiny Tapeout runs its own). Verified ChipFoundry numbers:
- **Price ~$14,950/tapeout** (100 QFN parts or bare die, 10 on M.2 cards, **1 Caravel eval board**,
  full RTL→GDSII flow + test framework); **+$3,000**/50 bare die; **$500 deposit**.
- **Caravel ~10 mm² user area + 38 GPIOs** (SKY130) — would fit ~16–32 KB on-chip SRAM + a core, but
  that on-chip SRAM is precisely what D-014 makes unnecessary.
- **Demand-gated** (min ~20/run), ~**5-month** submit→chips; windows **CI2609 (~Sep 2026)** /
  **CI2612 (~Dec 2026)** (deadlines unpublished). Full data in memory `chipfoundry-caravel-shuttle`.

**Conclusion: NO-GO for now.** ~$15k and ~50–100× a TT tile (~$150–300) is not warranted when the
goal is *confirming functional intent*, which sim + FPGA + a TT CPU-subsystem proof already deliver.

**Alternatives.** (1) **Caravel/ChipFoundry now** — *deferred* (cost not justified; revisit on
budget/goal change). (2) **On-chip SRAM on TT** — rejected (12.7-tiles/macro → doesn't fit);
**external QSPI memory (D-014) is the answer instead**. (3) **IHP SG13G2** — no open window,
analog-focused (D-009).

*(Relates to D-002 (FPGA/sim leg), D-008/D-009 (sky130 proven, TT first digital), D-010
(PDK-as-data), D-014 (off-chip QSPI memory). ChipFoundry pricing in memory
`chipfoundry-caravel-shuttle` for a future revisit.)*

## D-013 — SoC power scope: clock-domain CPU states are in-flow; power-gating/retention is a research spike
**Status:** Provisional (2026-06-17) · **Affects:** `docs/soc-roadmap.md` arc S-6, §7-adjacent

**Decision.** "Power handling / CPU states" is scoped to the **clock-domain subset** the open
SKY130/OpenROAD flow actually supports; **multi-rail power gating, retention, and isolation are
explicitly out of scope for silicon** and, if pursued, are an ADR-first **research spike** (mirrors
the D-011 analog posture) — never promised to a tapeout.

**In scope (feasible today).** Clock gating (ICG-cell insertion, supported by OpenROAD; sky130 has
gating cells), **`WFI`/sleep as an architectural clock gate**, **per-peripheral clock enables**, and
a **stopped-clock deep-sleep with wake-on-(timer/GPIO)-interrupt**. This yields demonstrable,
software-visible **CPU states**: *active → clock-gated idle → deep sleep → wake* — a legitimate RTOS
power-management story driven by the kernel idle hook.

**Out of scope (unsupported/immature in the open flow).** Multiple voltage rails / multi-Vdd, power
gating with switch cells, **retention flops**, isolation & level-shifter cells, always-on domains,
UPF/CPF power intent. OpenROAD has *experimental* power-switch/UPF support, but it is unvalidated on
sky130, and the **sky130 standard-cell library largely lacks the retention/isolation/level-shifter/
switch cells** this needs.

**Acceptance (in-scope part).** An RTOS idle hook drives `WFI` → a **measured clock-gated state in
gate-level sim**, with observable active↔idle↔deep-sleep transitions and correct wake on a timer
interrupt.

*(Rationale grounded in OpenROAD clock-gating support vs. immature open power-intent + the sky130
SCL cell set. Relates to D-011 (research-spike posture for hard/out-of-flow capabilities).)*

## D-014 — SoC memory is off-chip QSPI (flash + PSRAM); no on-chip SRAM macros on the silicon path
**Status:** Accepted (2026-06-17) · **Affects:** `docs/soc-roadmap.md` arcs S-1/S-3, D-012

**Decision.** The silicon-bound CPU subsystem uses **external QSPI memory** — **QSPI flash for code**
and **QSPI PSRAM for RAM** — driven by on-chip QSPI controllers, plus only a **small on-chip boot
ROM + a register-file/scratch**. **No on-chip SRAM macros on the Tiny Tapeout silicon path.** This is
what makes the CPU-functional-intent proof **TT-tapeable** and is the direct enabler of the D-012
no-go on Caravel.

**Why.** On-chip SRAM at RTOS scale (tens of KB → 100+ TT tiles, per D-012) was the *only* thing
forcing a full-chip harness. Moving RAM off-chip onto a QSPI PSRAM part shrinks the die to a **core +
two QSPI controllers (flash, PSRAM) + minimal peripherals**, which fits a **TT multi-tile** — enough
to **confirm the cores' functional intent in real silicon** at TT cost (~$150–300 vs ~$15k).

**Honest caveats.**
- **QSPI RAM is serial and slow** (even quad-lane = 4 bits/SPI-clock). **Without a cache an RTOS runs
  sluggishly** — *acceptable for functional validation, not performance.* RTOS-at-speed and any
  performance story stay a **sim/FPGA** matter, not the TT silicon.
- A small **I-cache/line buffer** is an optional later optimization, not required for the proof.
- **On-chip SRAM macro work (`sram_demo` / O-0 multi-macro) is demoted to optional/research** — it is
  **off the SoC critical path** now. Keep it only as a standalone capability demo.

**Acceptance.** A TT-tapeable CPU subsystem (core + QSPI flash + QSPI PSRAM controllers + UART/GPIO)
**boots from the QSPI flash model and executes from the QSPI PSRAM model** in simulation; the same
subsystem fits a TT multi-tile at signoff. (Silicon bring-up of that tile is the functional-intent
proof.)

*(Relates to D-012 (enables the Caravel no-go), S-1/S-3 in `docs/soc-roadmap.md`. Real external part
choice — e.g. an APMemory/ESP-class QSPI PSRAM + a SPI NOR flash — is a board-time decision; a
behavioral model stands in until then.)*

---

## D-015 — SoC core: PicoRV32 (RV32IM) for the S-2 CPU subsystem
**Status:** Accepted (2026-06-20) · implements **D-012** core choice · **Affects:** `docs/soc-roadmap.md`
arcs S-2/S-5/S-6, `designs/rv32_core/`

**Decision.** The S-2 core is **PicoRV32** (YosysHQ, Claire Xenia Wolf), configured **RV32IM**,
vendored verbatim at pinned commit `87c89acc18994c8cf9a2311e871818e87d304568`, **ISC** license. It is
wrapped as a Wishbone master onto an extended version of the S-1 fabric and surrounded by standard
**CLINT** (mtime/mtimecmp + msip) and a **minimal PLIC** (priority/claim) interrupt infrastructure.
This implements the "PicoRV32 / VexRiscv-class" core named in **D-012**.

**Why PicoRV32 over VexRiscv** (both permissive, both named acceptable in D-012):
- **Vendoring cleanliness.** PicoRV32 is a *single hand-written `picorv32.v`* (~3000 lines) copied
  verbatim — clean provenance, trivially re-pinnable. VexRiscv is **SpinalHDL/Scala-generated**: you
  either vendor a large machine-generated Verilog netlist (opaque provenance, regenerate-to-change)
  or add a JVM/SpinalHDL build dependency. PicoRV32 mirrors the SERV vendoring precedent (order 08).
- **Hardening in the open flow.** PicoRV32 is small and synthesis-friendly with no vendor-specific
  constructs; it hardens cleanly on sky130/OpenROAD at a modest tile count. VexRiscv's generated
  netlist is larger and less predictable through the open flow.
- **TT multi-tile area budget.** Smaller core ⇒ more tile headroom for the CLINT/PLIC/peripherals on
  the silicon-bound subsystem (S-5).
- **RV32IM + interrupts/traps an RTOS needs.** `ENABLE_MUL`/`ENABLE_DIV` give RV32IM; `ENABLE_IRQ`
  gives vectored trap entry, a pending-cause, masking, and return — sufficient for preemptive RTOS
  scheduling driven by the CLINT timer + PLIC external interrupts.

**The honest caveat (recorded, not hidden).** PicoRV32 uses its **own IRQ ABI** (fixed entry at
`PROGADDR_IRQ`, the pending-IRQ bitmap in custom q-register `q1`, `retirq`/`maskirq`) rather than the
**standard RISC-V CSR** trap path (`mtvec`/`mepc`/`mcause`/`mstatus`) the roadmap's S-2 text names.
It is *functionally* the same trap infrastructure (`PROGADDR_IRQ` plays the role of `mtvec`), and the
CLINT/PLIC are standard SiFive-layout memory-mapped blocks — only the **delivery into the core** uses
PicoRV32's lines. **Consequence:** a stock RTOS port (S-4) must target PicoRV32's IRQ ABI, or we
revisit VexRiscv if a CSR-native trap path becomes a hard requirement. This is the single deliberate
trade vs. the roadmap wording; it does not block the RTOS goal (FreeRTOS/Zephyr both have PicoRV32
ports).

**Provenance.** `designs/rv32_core/src/picorv32/picorv32.v` + `PROVENANCE.md` (ISC, pinned commit
above, unmodified). The trap-stub custom-opcode macros (`fw/custom_ops.S`) are a reduced copy of the
upstream public-domain `firmware/custom_ops.S`.

**Alternatives.** (1) **VexRiscv** — *deferred* (vendoring/toolchain weight; revisit if standard-CSR
traps become mandatory). (2) **SERV** (order 08) — too slow for a usable RTOS (D-012). (3) **Ibex** —
heavier, would pull the on-chip-SRAM path D-014 explicitly avoids.

*(Relates to D-012 (core class + TT vehicle), D-013 (S-6 clock-gating power scope), D-014 (external
QSPI memory the core fetches from).)*

---

## D-016 — SoC boot: copy-boot via an on-chip bootloader ROM, in a new `qspi_boot` subsystem
**Status:** Accepted (2026-06-20) · implements **D-014** boot path · **Affects:** `docs/soc-roadmap.md`
arc S-3, `designs/qspi_boot/`

**Decision.** S-3 boots by **copying the application from QSPI flash into QSPI PSRAM** with a
**first-stage bootloader held in an on-chip boot ROM**, assembled as a **new `designs/qspi_boot/`
subsystem** (rather than extending `designs/rv32_core/`). The boot ROM holds a small RISC-V
bootloader (`boot/boot.S`); the core's reset vector points at it; it reads a 16-byte image header
from flash, copies the payload into PSRAM word-by-word through the S-1 controllers, and jumps to the
entry in PSRAM. **XIP + an I-cache is deferred** (copy-boot first, per the roadmap).

**Why a new subsystem (not extend rv32_core):**
- `rv32_core` (S-2) boots from a flop RAM preloaded by `$readmemh` — a sim/signoff convenience that
  is *not* the silicon path. S-3 is a structurally different top (boot ROM + two QSPI controllers +
  UART-TX, no flop firmware RAM), so a new subsystem keeps S-2's clean signoff intact and gives S-5
  a single, self-contained assembly target. The roadmap explicitly allows either.
- Shared RTL (`picorv32.v`, `pico_wb_bridge.v`, the QSPI controllers, `gpio.v`) is **copied in** with
  provenance noted in the work order — same-repo vendoring, mirroring how S-2 reused the S-1 fabric
  precedent. The boot ROM, UART-TX, bus fabric, SoC top, bootloader and app are new.

**Why a bootloader-in-ROM (software copy) vs. a hardware copy FSM:** a RISC-V copy loop is auditable
(disassembles to ~25 instructions), reuses the existing memory-mapped controllers verbatim, and is
the realistic silicon boot path. It needs no writable on-chip RAM (the bootloader is pure-register
assembly, no stack) — every load is from flash/ROM, every store is to PSRAM.

**Flash image word-endianness convention (recorded so it is not a silent trap).** The S-1 flash model
assembles a 32-bit read **big-endian** from image bytes. To make a `lw` return a target word value V,
the image lays V down big-endian. For the payload, the target word is the native little-endian app
word `LE(app.bin)`, laid down big-endian by `boot/bin2img.py`; the bootloader copies the flash-read
word straight into PSRAM and the PSRAM model round-trips it unchanged, so app byte order is preserved
end-to-end (flash -> PSRAM -> core fetch). This is a property of the *behavioral model's* read
assembly; a real part + a quad-lane controller would re-derive the convention at board time (D-014).

**Acceptance (sim, per D-012 S-3 level).** Clean: the banner `TW-BOOT OK\n` appears on UART-TX at the
expected boot cycle and a GPIO DONE flag is raised. Two single-fault mutants are caught and localized:
a bootloader copy bug (banner diverges at the first wrong byte) and a QSPI read-timing bug (flash
returns nothing -> bounded timeout, not a hang). The TT-silicon harden is S-5 (sim is S-3's bar).

*(Relates to D-012 (sim acceptance level), D-014 (external QSPI flash+PSRAM, no on-chip SRAM),
D-015 (the PicoRV32 core being booted).)*

---

## D-017 — S-5 silicon signoff: a tightened-floorplan, ROM-baked harden of `qspi_boot`
**Status:** Accepted (2026-06-20) · implements **D-012/D-014** TT-silicon proof · **Affects:**
`docs/soc-roadmap.md` arc S-5, `designs/qspi_boot/` (`config_signoff.yaml`, `src/boot_rom.v`)

**Decision.** The S-5 TT-silicon harden of `tt_um_qspi_boot` uses a **second LibreLane config**
(`config_signoff.yaml`) distinct from the S-3 `config.yaml`, with two deliberate differences:

1. **Tightened, TT-grid-aligned floorplan** — `DIE_AREA [0,0,800,500]` (= 25 of the 160×100 µm 1×1
   tiles, a **5×5** multi-tile) at `PL_TARGET_DENSITY_PCT 55`. The S-3 config's generous 900×900 at
   26% util was a de-risk; the S-5 config reports the **honest measured tile count** (matches the
   serv_riscv O-0 precedent: harden tight at ~50% util, then `tiles_needed(die)`). **Measured
   (boot-fixed re-harden, 2026-06-20): 25 tiles, 52.75% util, 73 084 instances, 0 macros, DRC 0 /
   LVS pass / antenna 0 / WNS 0 ns.** (The original 2026-06-20 harden reported 73 728 inst / 51.98%
   util before the ROM-bake fix in point 3; the all-zero ROM synthesized to slightly more logic.)

2. **Bootloader baked into the boot ROM via `VERILOG_DEFINES`, not `SYNTH_PARAMETERS`.** yosys runs
   `$readmemh` only when the filename is a **string literal at parse time**, so a post-parse
   `chparam` (`SYNTH_PARAMETERS ROM_INIT="…boot.hex"`) does **not** populate the ROM — it stores the
   *path* as the parameter value and the ROM synthesizes to zero (verified: yosys printed
   `ROM_INIT = 832'<ascii-of-the-path>`). A `VERILOG_DEFINES` macro **is** a parse-time literal, so
   `boot_rom.v`'s new `` `ifdef ROM_INIT_HEX `` branch (`$readmemh(`ROM_INIT_HEX, mem)`) fires and
   yosys emits the `$meminit` for `u_rom.mem`. The boot ROM is **constant logic on silicon** (no SRAM
   macro, D-014) — its contents are fixed at synthesis; unlike `rv32_core`'s read/write flop RAM it
   **cannot** be reloaded at GL-sim time, so the real bootloader must be baked in. RTL sim is
   unaffected (the cocotb Makefile keeps passing the `ROM_INIT` *parameter*; the `ifdef` branch only
   runs when the parameter is empty, i.e. only at the harden). `ROM_INIT_HEX` must be an **absolute**
   path (`VERILOG_DEFINES` is not `dir::`-expanded); the committed config carries a `REPLACE_WITH_ABS`
   placeholder and the harden command rewrites it (see `docs/work/13-tt-silicon-subsystem.md`).

3. **The zero-init loop must NOT run on the bake path** *(GL-boot fix, added 2026-06-20)*. The boot ROM
   originally did `for (i…) mem[i]=0;` **then** `$readmemh(`ROM_INIT_HEX, mem)` in one `initial` block.
   In RTL sim this is correct — `initial`-block statements apply in source order, so the hex words
   land last and survive. **yosys does not preserve that ordering.** It lowers each statement to a
   separate `$meminit` cell and, after `flatten`, `memory_collect` merges them by *priority* (not
   source order). The 256-word zero `$meminit` then **overrode** the `$readmemh` `$meminit`, baking the
   ROM to **all zeros** — confirmed by synthesizing `boot_rom.v` standalone (`write_verilog` showed
   `mem[0]=32'd0` for every word; the first bootloader word `0x020002B7` appeared nowhere). The
   synthesized ROM's first read returns `0x00000000`, an **illegal RISC-V instruction**, so PicoRV32
   traps on its very first fetch and PC never leaves `0x0` — exactly the "traps immediately at ~cycle
   25" symptom (verified by hierarchical probe of the flattened netlist: `mem_rdata_q=0x00000000`,
   `reg_pc` stuck at 0). **Fix:** guard the zero-fill loop under `` `else `` so that when
   `ROM_INIT_HEX` is defined (the synth bake path only), `$readmemh` is the **sole** memory
   initializer and yields a single unambiguous `$meminit`. Re-synthesis then bakes the real words
   (`mem[0]=0x020002B7`, …); the re-hardened netlist **boots in GL sim**, emitting `TW-BOOT OK` on
   UART-TX at **cycle 17420** with GPIO DONE raised — the identical oracle/cycle as the RTL run. RTL
   sim is unaffected (it never defines `ROM_INIT_HEX`, so it keeps the zero-loop + `ROM_INIT`-param
   path, which RTL `initial` ordering handles correctly). The fix is **testbench-independent** — it is
   an RTL/synth change in `src/boot_rom.v` that makes the *silicon* ROM contents correct.

**GL-boot status: ✅ GREEN (blocker closed 2026-06-20).** The two earlier-applied GL fixes (drop
`USE_POWER_PINS` — this LibreLane netlist instances cells without power pins, so defining it floats
every supply to X; and Verilator `--x-initial 0 --x-assign 0` to deterministically boot PicoRV32's
unreset register file) were necessary but **not sufficient** on their own — the all-zero ROM bake
above was the true root cause. With all three fixes the re-hardened netlist closes clean
(DRC 0 / LVS pass / antenna 0 / WNS 0; 25 tiles, 52.75% util, 73 084 inst) **and** boots in GL sim.
The committed GL-boot gate is `designs/qspi_boot/test/Makefile.gl.vlt` (Verilator) running the same
`test_qspi_boot.py` oracle that gates the RTL; `tb_gl_probe.v` is the committed diagnostic that
localized the divergence (flat-netlist hierarchical probe of `mem_rdata_q` / `reg_pc` / `trap`). GL/
cocotb runs locally, not in the `pytest -q` gate.

*(Relates to D-012 (TT-silicon functional-intent proof), D-014 (off-chip QSPI, no on-chip SRAM macro
→ logic ROM fixed at synth), D-016 (the boot subsystem being hardened).)*

---

## D-018 — RTOS = FreeRTOS with a custom PicoRV32-IRQ-ABI port (S-4 system verification)
**Status:** Accepted (2026-06-20) · implements **D-012** (full RTOS SoC validated in sim) · **Affects:**
`docs/soc-roadmap.md` arc S-4, `designs/soc_rtos/`

**Decision.** Arc S-4's RTOS is **FreeRTOS-Kernel V11.1.0+** (MIT), vendored with provenance
(`designs/soc_rtos/rtos/PROVENANCE.md`, pinned commit `e146d64`), running on a **custom port written
against the PicoRV32 IRQ ABI** rather than the stock FreeRTOS RISC-V port.

**Why FreeRTOS over Zephyr.** FreeRTOS-Kernel is a small, auditable, single-purpose scheduler
(`tasks.c` + `list.c` + a heap + headers) that vendors cleanly and links bare-metal with no build
system, board layer, or device tree — the right size for a TT-scale PicoRV32 booting from slow QSPI
PSRAM. Zephyr is a full OS with its own build/DTS/HAL machinery, far heavier than the goal ("boots +
schedules ≥2 tasks") needs. MIT licensing permits vendoring + modification with attribution.

**Why a custom port (the load-bearing part).** The stock FreeRTOS GCC/RISC-V port assumes the
**standard RISC-V trap CSRs** (`mstatus`/`mtvec`/`mepc`/`mcause`), `ecall`, and `mret`. **PicoRV32
implements none of these** — it uses its own IRQ ABI (D-015): a fixed entry at `PROGADDR_IRQ`, the
pending-IRQ bitmap in `q1`, the interrupted PC in `q0`, `retirq` to return, `maskirq` to mask. So the
port layer (`rtos/port/portmacro.h`, `port.c`, `portasm.S`) is **original to MandalaThread**:
context save/restore + first-task launch via the q-register ABI; the **CLINT machine-timer interrupt
(`mti`, irq[3])** is the preemption tick and the **CLINT software interrupt (`msi`, irq[5])** is the
`portYIELD` doorbell; critical sections use `maskirq`. Task notifications (in `tasks.c`) provide the
interrupt-driven task signalling, so `queue.c` is not linked (keeps the boot image small over QSPI).

**Honest caveat — the tick period is environment-sized.** Because the silicon-path RTOS runs from
**external QSPI PSRAM** where every fetch/load/store is a slow serial transaction (D-014), a context
switch + scheduler round is ~100k+ clk. The CLINT tick period (`configCLINT_TICK_PERIOD`, port.c)
must comfortably exceed that or the timer re-fires mid-handler and starves the lower-priority tasks;
the committed value (500 000 mtime units) is sized for slow PSRAM (the acceptance target). This is the
same "QSPI RAM is slow → RTOS-at-speed is a sim/FPGA story" caveat the roadmap already records
(D-012/D-014); functional intent is proven, performance is not.

*(Relates to D-012 (full RTOS SoC accepted in sim), D-015 (PicoRV32 IRQ ABI, not standard CSRs),
D-014 (off-chip QSPI PSRAM → slow → tick-period caveat), D-016 (the S-3 boot flow S-4 reuses).)*

---

## D-019 — Analog auto-layout (A4): NO-GO on a readiness finding — open tools target no open PDK
**Status:** Accepted (2026-06-21) — closes the A4 track of #73 on D-011's "or a written finding
that the open tools aren't ready" acceptance · **Affects:** `docs/mixed-signal-analog-rf.md` §5c,
the A-track, `spikes/analog-a4-layout/`

**Decision.** MandalaThread does **not** integrate an open analog place-&-route tool now. The two
D-011 named — **ALIGN** (Intel/UMN) and **MAGICAL** (UT Austin) — were probed (read-only, time-
boxed); both are obtainable but **ship only mock PDKs** (ALIGN: Bulk45/65nm + FinFET14nm + Intel-
22nm-mock; MAGICAL: `mockPDK`, and unmaintained since 2021-09). **Neither targets sky130, GF180,
or IHP SG13G2** — no open-PDK abstraction exists upstream. Human/assisted analog layout stays the
trusted default (unchanged from D-011); the A1 sizing loop + A3 LVS remain the analog assist.

**Why this is decisive (not a build flake).** D-011 requires any auto-laid block to pass **Magic
DRC + Netgen LVS + ngspice post-layout re-sim on a real PDK** before it is believed. A block laid
on an abstract mock 45 nm/FinFET process has no Magic techfile, no Netgen setup, and no ngspice
models — so it **cannot be gated or re-simulated**, and the gate is the whole point. The blocker is
**the PDK abstraction, not the circuit**: ALIGN ships `current_mirror_ota` / `five_transistor_ota`
(the exact A4 toy class) as examples. Porting IHP (or sky130) into ALIGN's grid-based cell-
generator abstraction is a substantial, upstream-unsupported research project that would itself
need DRC/LVS validation — well beyond a sandboxed spike.

**Re-entry condition.** Revisit if/when ALIGN (or a successor) ships a **sky130 or IHP SG13G2 PDK
abstraction**, or an open analog-APR tool emerges that targets an open PDK directly. The gate A4
would reuse already exists (the A1 re-sim loop + `analog/lvs.py` Netgen oracle), so re-running the
spike then is little new harness work.

**Scope honesty.** Finding is from read-only repo inspection; executing ALIGN's source build
(untrusted external `setup.py` + C++ compile) was declined by the sandbox and not worked around. A
build would at most confirm the engine runs on a *mock* PDK — still no path to a real-PDK gate.

*(With this, the analog A-track is complete: A0 (spike) / A1 (sizing) / A3 (LVS) / A5 (RF-EM
ingest) shipped; A4 closes NO-GO. Relates to D-011 (assist-only, sandboxed, gated posture — A4 was
its explicit research-only carve-out), D-003 (sandboxed-plugin / never-trusted-default posture),
D-010 (PDK-as-data + validated_pdks honesty).)*

---

## D-020 — Purpose: the run doctor for LibreLane, next to OpenROAD-MCP
**Status:** Proposed (2026-12-22), for the owner to accept with the PR · **Affects:** README,
CLI, MCP server, CI action, scope of every later feature · **Supersedes** the
"agent/MCP harness over the flow" framing of the spec

**Context.** Since this project started, others have covered much of the ground around it.
OpenROAD-MCP (from the OpenROAD project) gives an agent an interactive OpenROAD session. Tiny
Tapeout publishes agent skills for making and submitting a project. LanEx is a GUI for LibreLane
with a list of fixes for common problems. Waveform and netlist-tracing servers exist too. None
of the ones we looked at takes the run directory of a failed CI job and says what to change for
the shuttle in question.

**Decision.** MandalaThread does three things: explain a finished or failed LibreLane run,
run that explanation as a CI step for Tiny Tapeout and wafer.space, and show how a design's
blocks connect. The iterate loop stays, built on the same rules.

**It does not** open an OpenROAD console, wrap OpenROAD commands, trace gate-level netlists, view
waveforms or layouts, or support ORFS. For those it points at the tool that does, and
`handoff` prepares the run for OpenROAD-MCP.

**Rules that follow.**
1. A fix is proposed only if it can act on the target. `FP_CORE_UTIL` on a fixed die cannot.
2. A waiver is never a fix.
3. A missing result is "incomplete", never "clean".
4. Every fix states how we know it. No published success percentages: our sample of failed runs
   is small and was not drawn at random.

**Prior art.** LanEx (Apache-2.0) had a table of common LibreLane problems and fixes before us.
No code or text was taken from it.

---

## Open decisions (pending — resolve as you go)

- ~~**O-A — Final project name.**~~ **Resolved (2026-06-13) → TapeWright** (see D-007).
- ~~**O-B — Target PDK for the physical capstone.**~~ **Resolved (2026-06-13) → SKY130 via
  Tiny Tapeout `TTSKY26c`** (deadline 2026-09-07; GF180 as fallback). See D-009.
- ~~**O-C — Exact LibreLane Step/State/Variable API.**~~ **Resolved (2026-06-13):** verified
  against the installed **3.0.4** and recorded in `docs/librelane-api-notes.md`
  (`librelane.steps.Step` + `Step.factory.register()`, `flows.Flow`, `state.State`/`DesignFormat`,
  `config.Config`/`Variable`; metric keys + run-dir layout). *(spec §3)*
- ~~**O-D — SoC manufacturing vehicle & budget.**~~ **Resolved (2026-06-17) → NO-GO on
  Caravel/ChipFoundry for now** (D-012 Accepted). **Silicon validation stays on Tiny Tapeout** — a
  **CPU subsystem with external QSPI memory** (D-014) confirms the cores' functional intent in
  silicon at TT cost; the **full RTOS SoC is sim/FPGA-validated, not silicon**. ChipFoundry data
  (~$14,950/run, ~10 mm² user area, CI2609/CI2612 windows) is recorded in D-012 + memory
  `chipfoundry-caravel-shuttle` for a future revisit if budget/goal change. *(spec §2/§9.)*
