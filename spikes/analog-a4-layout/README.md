# Arc 4 / A4 — analog auto-layout: readiness finding (NO-GO, 2026-06-21)

**Status: ⛔ open tools not ready for MandalaThread's PDKs — documented finding (the
#73-sanctioned alternative acceptance for A4).** A4 asked for *either* one auto-laid analog
block passing DRC/LVS + post-layout re-sim, *or* "a written finding that the open tools aren't
ready" (D-011, research-only / sandboxed). This is that finding. No code ships — the trusted
default stays **human/assisted analog layout**, exactly as D-011 mandates.

## What was probed (read-only, time-boxed)

The two open analog place-&-route tools D-011 named — **ALIGN** (Intel/UMN/DARPA IDEA) and
**MAGICAL** (UT Austin) — surveyed by cloning each and inspecting its install requirements,
shipped PDKs, and example circuits. (Both repos are reachable and cloneable.)

| | ALIGN (`ALIGN-analoglayout/ALIGN-public`) | MAGICAL (`magical-eda/MAGICAL`) |
|---|---|---|
| Obtainable | yes (build from source) | yes |
| Maintained | active | **last commit 2021-09** (~unmaintained) |
| Build | C++14 (gcc ≥ 6.1) + cmake/scikit-build, optional Boost + lp_solve; `python_requires >=3.10` | C++ + Python; cmake/`build.sh` |
| **Shipped PDKs** | **mock only** — Bulk45nm, Bulk65nm, FinFET14nm, Intel-22nm-mock, a non-uniform dev PDK | **mock only** — `mockPDK` |
| sky130 / GF180 / **IHP SG13G2** | **none** | **none** |
| Target circuits | `current_mirror_ota`, `five_transistor_ota`, `cascode_current_mirror_ota`, `common_source`, … (the exact A4 toy class) | OTAs / comparators (mock PDK) |

## The decisive blocker (architectural, not a build flake)

**Neither tool can target any MandalaThread-validated open PDK.** Both ship only **mock** PDKs
("based on published data in the literature", per ALIGN's `pdks/README.md`) — abstract
45 nm/65 nm/FinFET grids, not silicon-real processes. There is **no upstream sky130, GF180, or
IHP SG13G2 abstraction.**

That breaks the **mandatory D-011 gate** directly. A4's acceptance requires the auto-laid block
to pass **Magic DRC + Netgen LVS + ngspice post-layout re-sim** — and all three need a *real*
PDK: a Magic techfile, a Netgen setup, and ngspice device models. An ALIGN/MAGICAL block laid
on a mock 45 nm/FinFET process has none of those, so it **cannot be gated or re-simulated**, and
the output can never be believed. The whole point of D-011 is that auto-layout output is trusted
*only* after that gate — which is unreachable here.

Crucially, the gap is **not the circuit**: ALIGN ships `current_mirror_ota` and
`five_transistor_ota` as examples — the exact toy A4 would have targeted. The blocker is purely
the **PDK abstraction**. Porting IHP SG13G2 (or sky130) into ALIGN's grid-based cell-generator
abstraction — design rules → DRC/connectivity model → GDS/LEF generation per device — is a
substantial, upstream-unsupported research project in its own right, well beyond a sandboxed
spike, and would itself need independent DRC/LVS validation before any layout it produced could
be trusted.

## Decision

**A4 closes NO-GO on a readiness finding** (ADR **D-019**). MandalaThread keeps **human/assisted
analog layout** as the trusted default; the A1 sim-driven sizing loop + A3 mixed-signal LVS
(both live) remain the assist surface. The A1 re-sim loop and the `analog/lvs.py` Netgen oracle
are already the gate A4 *would* reuse — so the day an open analog-APR tool gains a real
open-PDK abstraction, the gate is ready and the spike can re-run with little new harness work.

**Re-entry condition:** revisit if/when ALIGN (or a successor) ships a **sky130 or IHP SG13G2
PDK abstraction**, or an open analog-APR tool emerges that targets an open PDK directly. Until
then this stays research-only, never a trusted default.

## Scope honesty

This finding is from **read-only repo inspection**, not a build/run: executing ALIGN's
source build (arbitrary external `setup.py` + C++ compile) was declined by the sandbox as
untrusted external code, and was **not** worked around. A build would not change the
conclusion — it would at most confirm the tool runs on a *mock* PDK, which still has no path to
the D-011 gate. Actually building ALIGN and running its mock-PDK `five_transistor_ota` example
(to confirm the engine runs end-to-end) is the only further step possible, needs explicit
authorization to build untrusted external code, and is **off** the path to a real-PDK gate.

See `docs/decisions.md` **D-019**, `docs/mixed-signal-analog-rf.md` §5c, and the A4/A5 scope in
`docs/arc4-a4-a5-research-scope.md`.
