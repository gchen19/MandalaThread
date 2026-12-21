# Arc 4 A4 / A5 — analog auto-layout + RF/EM (research-only) — scoping

**Status:** COMPLETE (2026-06-21) · **A5 DONE** (`src/mandalathread/analog/rf.py` +
`spikes/analog-a5-em/`, live openEMS run); **A4 closed NO-GO** on a readiness finding (ADR D-019,
`spikes/analog-a4-layout/`) — both A-track research items resolved, **#73 closeable** · governed by
**D-011**
(assist-only, sandboxed, re-sim/LVS-gated; A4/A5 are explicitly *best-effort research, never
trusted defaults*). Prerequisite strong-fit tracks **A1** (sizing/corners/optimize) and **A3**
(mixed-signal LVS) are **done** and live in `src/mandalathread/analog/`.

This document reviews what #73 scopes, fixes the next concrete steps, names the expected
outputs, and defines a toy problem per track that confirms the tools work for their intended
(gated, opt-in) use.

---

## 1. What #73 actually asks for

#73 is the *research-only remainder* of the analog A-track — the two tracks D-011 deliberately
held **out of trusted scope** because they are genuine open-tool gaps:

| Track | Goal | Open tools | D-011 posture | Acceptance (per #73) |
|---|---|---|---|---|
| **A4** | analog place-&-route of one small cell | ALIGN, MAGICAL | sandboxed plugin; **always** DRC/LVS + re-sim gated; a human owns layout/taste | one auto-laid block passes DRC/LVS **+ post-layout re-sim**, **OR** a written finding that the open tools aren't ready |
| **A5** | RF / EM assist for passives | openEMS, scikit-rf | opt-in, sandboxed | one EM run ingested into a typed model; **decide in/out** for a broader RF track |

The acceptance bars are asymmetric and that is the point: **A5 must produce a reusable typed
artifact** (it extends the harness's raw-text→typed discipline to S-parameters); **A4 is allowed
to terminate in a negative finding** (an honest "ALIGN/MAGICAL aren't ready for IHP" is a valid,
useful result). Neither track may ever flip a default — output is believed only after the
existing A1 re-sim loop and A3 LVS oracle confirm it.

### Why these are spikes, not features
Both are speculative scope-expansion. The committed analog value (sim-driven sizing + signoff +
mixed-signal LVS) already shipped. A4/A5 answer a *strategic* question — "is there a credible open
path to analog layout / RF on MandalaThread's terms?" — not a product requirement. Scope each as a
**time-boxed evaluation** whose first-class deliverable is a decision, with working code as the
evidence.

---

## 2. Recommended sequencing: **A5 first, then A4**

#73 lists A4 before A5, but A5 is the better entry point and A4 should follow (or be deferred):

- **A5 is the cleaner structural fit.** "Touchstone S-parameters → typed network metrics via
  scikit-rf" is *exactly* the `raw-text → typed-model` contract `analog/ingest.py` already
  enforces for ngspice. It produces a reusable `analog/rf.py` + model types regardless of how the
  EM-run question resolves. Low risk, concrete artifact.
- **A5 leverages IHP's real differentiator.** SG13G2's SiGe HBT + RF passive stack is *why* IHP is
  in the PDK set (D-011 §7). An EM-verified passive on IHP is the most on-mission RF proof.
- **openEMS is already reachable** (`nixpkgs#openems` 0.0.36 resolves on this host); scikit-rf is a
  pure-Python `pip install`. The A5 toolchain is in hand today.
- **A4 is the hardest open gap and the most likely null result.** ALIGN/MAGICAL are research-grade,
  IHP-untested, and heavy to stand up. Doing A5 first means A4 can *reuse* A5/A1/A3 as its gate
  (re-sim + LVS) and can be honestly time-boxed: if the tools don't install/run on IHP within the
  box, write the finding and stop.

> **Recommendation:** schedule **A5** as the next spike (`spikes/analog-a5-em/`). Treat **A4** as a
> strictly time-boxed follow-on (`spikes/analog-a4-layout/`) explicitly permitted to end in a
> written readiness finding.

---

## 3. A5 — RF / EM assist (do first)

### 3.1 Scope
Wrap **openEMS** (FDTD field solver) + **scikit-rf** (touchstone / network analysis) so a single
passive on **IHP SG13G2** can be EM-simulated, its S-parameters ingested into a **typed** result,
and RF figures-of-merit (Z₀, insertion loss, L, Q, SRF, NF later) extracted — the analog of the
ngspice `flow`→`ingest`→`models` path, for the frequency domain.

### 3.2 Next steps (in order)
1. **Typed RF model first, tool-free.** Extend `analog/models.py` (or add `analog/rf.py`) with an
   `RFResult` / `NetworkMetrics` type carrying: frequency vector, an S-parameter matrix (port
   count N), Z₀, and derived scalars (insertion loss S21 dB, return loss S11 dB, and — for a
   one-port-reduced inductor — L, Q, self-resonant frequency). Reuse `MetricSpec`/`Direction`/
   `AnalogSpec` so an RF spec ("S21 ≥ −1 dB at 10 GHz", "Q ≥ 8 at 5 GHz") signs off through the
   **same** oracle as the analog sizing loop.
2. **Touchstone ingest via scikit-rf.** `parse_touchstone(path) → RFResult`. This is the CI-locked
   unit: ship a small **captured `.s2p`** fixture so the parser/derivations are tested **tool-free**
   (mirrors how `ingest`/`lvs` are CI-locked without ngspice/Netgen).
3. **openEMS runner (sandboxed).** An `EmRunner` that drives one openEMS FDTD job headlessly
   (geometry from a parametric generator → FDTD → touchstone), wrapped via `nix shell nixpkgs#openems`
   the way `SpiceRunner` wraps ngspice. Output flows straight into `parse_touchstone`.
4. **One real EM run** of the toy passive (§3.4) → typed `RFResult` → spec check → `result.json`.
5. **Decision:** in/out for a broader RF track (S-param/NF/HB spec model, parametric passives,
   matching-network synthesis). Record as an ADR amendment to D-011 or a new ADR (e.g. **D-016**).

### 3.3 Expected outputs
- **Code:** `src/mandalathread/analog/rf.py` — `RFResult`/`NetworkMetrics`, `parse_touchstone`,
  `EmRunner`; exported from `analog/__init__.py`. RF specs reuse the existing `AnalogSpec` oracle.
- **Tests:** `tests/test_analog_rf.py` — touchstone parse + FoM derivation, **scikit-rf-free and
  openEMS-free** (captured `.s2p` fixtures; stubbed runner), matching the existing CI discipline.
- **Spike:** `spikes/analog-a5-em/` — parametric geometry, `run_em.py`, `README.md`, `result.json`
  (the live proof), following the `analog-a3-lvs/` layout.
- **Decision:** a written in/out call for the broader RF track, logged in `docs/decisions.md` and
  reflected in `docs/backlog.md` + `docs/mixed-signal-analog-rf.md`.

### 3.4 Toy problem (A5)
**Primary — a 50 Ω microstrip / CPW transmission line on the IHP SG13G2 top metal.** A short line
is the right confirmation vehicle because it is:
- **Fast to mesh and solve** in openEMS (a few minutes; no fine spiral geometry), so the loop is
  cheap to iterate.
- **Independently checkable** — extracted Z₀ should land near the analytic 50 Ω target and S21 loss
  should scale sensibly with length/frequency, so a *wrong* toolchain is obvious without trusting
  the tool. This is the "is the EM-run plumbing correct?" check.
- **A clean two-port** → a natural `.s2p` → exercises the full `EmRunner → parse_touchstone →
  RFResult → spec` path end to end.

Spec to sign off on (illustrative): `S11 ≤ −15 dB` and `S21 ≥ −1 dB` at 10 GHz for a matched line.

**Stretch — a spiral inductor on IHP** → reduce to a one-port and extract **L, Q, SRF**. Higher
value (inductors are the RF differentiator and the weakest open synthesis area) but slower/harder
to mesh; pursue only if the microstrip toy proves the plumbing. Whichever runs, the CI-locked
**unit** stays a *captured* touchstone so coverage never depends on a field solve.

---

## 4. A4 — analog auto-layout (time-boxed follow-on)

### 4.1 Scope
Evaluate **ALIGN** and/or **MAGICAL** as a **sandboxed** analog place-&-route plugin for one tiny
cell, with the result believed **only** after passing Magic DRC + **Netgen LVS** (the A3 oracle we
already have) + ngspice **post-layout re-sim** (the A1 loop we already have). Trusted default stays
human/assisted layout.

### 4.2 Next steps (in order)
1. **Readiness probe (time-box this hard).** Can ALIGN or MAGICAL be installed and run at all on
   this host, and is there *any* IHP SG13G2 (or, fallback, sky130) support? Capture the exact
   versions, install path, and PDK-support state. If this fails inside the box → **write the
   finding and stop** (a valid #73 outcome).
2. **Constraint capture as data.** Express symmetry / matching groups for the toy cell as a typed
   constraint object (never auto-accepted).
3. **Run + gate.** Auto-lay the cell → Magic DRC → `NetgenLvsRunner` (reuse `analog/lvs.py`) →
   parasitic-extracted netlist → `SpiceRunner` + corner fan-out re-sim against the cell's A1 spec.
   The plugin reports `clean` **iff DRC ∧ LVS ∧ post-layout-resim all pass**.
4. **Decision:** auto-layout shows promise (→ keep as a flagged experimental plugin) vs not ready
   (→ documented negative finding). Either is an acceptable close.

### 4.3 Expected outputs
- **Either** `src/mandalathread/analog/layout.py` — a sandboxed `LayoutPlugin` wrapping ALIGN/MAGICAL
  whose output is *only* returned alongside the DRC/LVS/re-sim verdict (never a trusted default),
  plus `spikes/analog-a4-layout/` with one auto-laid cell that clears the gate;
- **or** a written **readiness finding** in `docs/mixed-signal-analog-rf.md` / `docs/decisions.md`
  documenting why the open tools aren't ready (versions tried, failure modes, IHP/sky130 support
  state) — explicitly the #73-sanctioned alternative acceptance.
- Whichever, the gate (DRC + LVS + re-sim) is non-negotiable per D-011; A4 adds no new oracle, it
  *reuses* A1 + A3.

### 4.4 Toy problem (A4)
**A current mirror (2 devices) or a 5T-OTA differential pair (4 devices)** — the smallest cells
with a real **symmetry/matching** constraint, which is the entire reason analog APR is hard. We
already have a sized 5T OTA (`spikes/analog-a1-mos-ota/`) and a current-mirror miswire as the A3
LVS bug fixture, so the **golden schematic, the LVS reference, and the re-sim spec already exist** —
the toy reuses the A1/A3 assets verbatim and only adds the layout-generation step under test. If
the auto-laid mirror passes DRC + LVS + post-layout re-sim within its A1 gain/PM spec, the tool
cleared a genuine analog-matching cell. If it can't even be stood up, that's the finding.

---

## 5. Guardrails carried from D-011 (apply to both)

- **Opt-in & sandboxed.** A4/A5 live behind explicit entry points; they never run in, or alter, the
  digital or A1/A3 default paths.
- **Always re-sim / LVS gated.** No EM or layout output is believed until the existing A1 re-sim
  loop and/or A3 LVS oracle confirm it. MandalaThread never *claims* to auto-lay-out or auto-close
  analog/RF.
- **PDK honesty (D-010).** Any IHP-specific result carries the `validated_pdks` caveat; an EM/layout
  pass on one geometry is not a general guarantee.
- **A negative finding is a deliverable**, not a failure — especially for A4.
- **RF silicon ≠ harness work (D-009).** A real RF tape-out is a separate shuttle-cost/cadence
  question; #73 is purely the *harness* capability.

---

## 6. Definition of done for #73

- [x] **A5 — DONE (2026-06-21):** `analog/rf.py` (`Network` / `parse_touchstone` /
      `two_port_metrics` / `inductor_metrics` / `RFResult` / `EmRunner`), CI-locked tool-free in
      `tests/test_analog_rf.py` (11 tests, scikit-rf/openEMS-free). One **real openEMS FDTD solve**
      of a SiO₂ (εr 4.1) microstrip line ingested into a typed `RFResult` and signed off against an
      RF spec (`s21_db ≥ −2 dB`, `s11_db ≤ −10 dB` @ 10 GHz → **clean**: S11 −33.9 dB, S21
      −0.024 dB). Live in `spikes/analog-a5-em/` (`result.s2p` + `result.json`). **In/out for a
      broader RF track is the maintainer's call** — the spike supplies the evidence (recommend
      *in*: the EM→Touchstone→typed plumbing works cleanly; the open gaps are passives *synthesis*
      and NF/HB, not ingest).
- [x] **A4 — DONE (2026-06-21), NO-GO on a written readiness finding** (D-011's alternative
      acceptance; ADR **D-019**). Probed ALIGN + MAGICAL (read-only, time-boxed): both ship **mock
      PDKs only** (ALIGN Bulk45/65nm + FinFET14nm; MAGICAL `mockPDK`, unmaintained since 2021),
      **neither targets sky130/GF180/IHP** — so the mandatory Magic-DRC + Netgen-LVS + ngspice
      re-sim gate on a real PDK is unreachable. Blocker is the PDK abstraction, not the circuit
      (ALIGN ships `current_mirror_ota`/`five_transistor_ota`). Finding in `spikes/analog-a4-layout/`;
      human/assisted layout stays the trusted default. Re-entry: an open analog-APR tool with a real
      open-PDK abstraction.
- [ ] `docs/backlog.md` Arc 4 + `docs/mixed-signal-analog-rf.md` §5c/§5d updated to reflect the
      outcomes; #73 closed with the decisions summarized.

---

## 7. Environment notes

- **openEMS:** `nix shell nixpkgs#openems` (0.0.36 resolves on this host); wrap headless like
  `SpiceRunner` wraps ngspice. Python bindings (`openEMS`/`CSXCAD`) ship in the nixpkgs package.
- **scikit-rf:** `pip install scikit-rf` into the project venv (pure Python; only the touchstone
  parser + network math are needed for ingest — keep the CI unit fixture-driven so it isn't a hard
  CI dep).
- **ngspice / Magic / Netgen:** unchanged — ngspice via `nix shell nixpkgs#ngspice`; Magic/Netgen
  ship in the LibreLane Nix env (`nix-shell` from the LibreLane checkout), already used by
  `analog/lvs.py`. OpenVAF compiled `.osdi` at `~/.local/bin` for IHP PSP-103 MOS re-sim.
- **ALIGN / MAGICAL:** not installed; the first A4 step is the readiness probe (§4.2.1).

See `src/mandalathread/analog/`, `docs/mixed-signal-analog-rf.md` (§5c/§5d, §6 phasing), and
`docs/decisions.md` **D-011** for the governing posture.
