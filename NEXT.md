# MandalaThread — Next-Session Kickoff

> **Historical.** Notes from June 2026; commands and tool names below are out of date. See the
> [README](README.md) and [D-020](docs/decisions.md).

**State (2026-06-15):** **M0–M5 done** and the **post-M5 roadmap P1–P4 is complete and
merged to `main`** ([`docs/roadmap.md`](docs/roadmap.md)). The `tt-gds-action` gate runs
**green** for `tt_um_tapewright_pwm` at [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm)
on a **local self-hosted runner**. Branch `main` @ P4c merge, **121 tests green**, tree clean.
No open PRs. What's left is **optional/external** (no milestone depends on it) — so the next
session is free to either ship the optional shuttle or open a fresh capability arc.

## Resume the environment (installed; persists across sessions)

```bash
cd ~/MandalaThread
.venv/bin/pytest -q                       # harness: 121 tests (~0.4s)
.venv/bin/mandalathread version              # CLI -> 0.0.1
.venv/bin/mandalathread pdk                   # P4b: known PDK profiles (sky130/gf180mcu/ihp-sg13g2)

# LibreLane toolchain (host nix now runs in-session — Determinate multi-user daemon,
# fixed 2026-06-17; see memory tt-gate-local-runner). ~3 min/run:
.venv/bin/mandalathread harden  designs/tt_um_tapewright_pwm/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
.venv/bin/mandalathread iterate designs/congestion_demo/config.yaml      --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
.venv/bin/mandalathread iterate designs/gf180_demo/config.yaml           --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5  # P4b: 2nd PDK
```

## What the closed loop does now (post-M5, P1–P4)

```
verify (cocotb gate, P3b) → harden (LibreLane) → ingest typed metrics
  → classify: clean / pattern-known / needs-judgment / flow-error
  → recover aborts (P1b: placement-overflow → lower util → retry)
  → apply a conservative fix recipe — guarded so it can't regress (P1c)
  → escalate to the judgment layer: LLM/heuristic proposes a bounded change (P2)
  → optimize past closure: Pareto sweep of clean configs (P3a)
  → report card + persistent run history throughout (P1a, P1c)
  → PDK-as-data: same loop on sky130 / gf180mcu / ihp-sg13g2, recipes carry a
    validated-PDK caveat (P4b); run artifacts exposed as MCP resources (P4c)
```

**CLI surface:** `version · metrics · classify · report · diff · history · verify ·
harden · iterate [--judge heuristic] [--verify-cmd …] · optimize --sweep … · tt-submit ·
pdk`. **MCP:** introspection (+ `pdk_profiles`, `compare_runs`) +
`harden`/`iterate_flow`/`optimize_flow` + `propose_judgment` + `tt_gate_status`/`tt_gate_trigger`;
**resources** `mandalathread://report/{path}` & `mandalathread://gds-preview/{path}`; **prompt**
`explain_violation`.

## Next actions — roadmap complete; pick one (all optional)

The phased roadmap P1–P4 is **done and merged**. Nothing below is required for any milestone.
**Each is scoped as a pick-up-able arc in [`docs/backlog.md`](docs/backlog.md)** — goal, task
checklist, acceptance, blockers, and a suggested Ralph-loop framing + completion-promise:

1. **Arc 1 — first silicon:** the TTSKY26c physical shuttle, deadline **2026-09-07** (D-009);
   `mandalathread tt-submit designs/tt_um_tapewright_pwm --out <dir>` scaffolds the bundle.
2. **Arc 2 — live multi-PDK:** harden live on GF180/IHP and flip the P4b `validated=False`
   flags green. **Arc 3 — in-process LibreLane Step** path (custom steps, no nix subprocess,
   wiring `steps/annotate.py` + `tiles.py` into the flow). **Arc 4 — analog/IHP** spike
   (spec §7 out of scope today; ADR first).
3. **Arc 5 — release hygiene:** backfill the P1/P2/P3/P4a CHANGELOG entries (only M4/M5,
   P4b, P4c are itemised under `[Unreleased]`) and cut a tag per `RELEASING.md`. *Fully
   loopable — the best first loop to run.*

## Map

| Where | What |
|---|---|
| [`docs/roadmap.md`](docs/roadmap.md) | post-M5 phased plan (P1–P4 ✅), phase status table |
| [`docs/backlog.md`](docs/backlog.md) | post-roadmap optional arcs (1–5), scoped for a Ralph loop |
| [`docs/observability-roadmap.md`](docs/observability-roadmap.md) | **next work**: prove the 9 deferred designs to signoff (O-0) + instrumentation/visibility arcs (O-1..O-8) |
| [`docs/soc-roadmap.md`](docs/soc-roadmap.md) | **the destination**: RTOS-capable RISC-V SoC — memory → core+CLINT → boot/flash → system-verif+FPGA → full-chip flow → low-power (S-1..S-6); see D-012/D-013/O-D |
| `mandalathread-spec.md` | implementation brief + milestone status (§8) |
| `docs/decisions.md` | D-001..D-010 (accepted; D-010 = multi-PDK as data) |
| `src/mandalathread/` | package — core: models, ingest, config, patterns, iterate, flow, verify, tiles, steps, mcp_server, cli; **post-M5:** `report`, `guard`, `history`, `judgment`, `optimize`, `ttsubmit`, `pdk` |
| `designs/tt_um_tapewright_pwm/` | first silicon target (+ `tt-submission/` gate staging) |
| `designs/congestion_demo/` | dense MAC — placement-overflow recovery demo (P1b) |
| `designs/gf180_demo/` | small counter — multi-PDK breadth demo on GF180MCU (P4b) |
| `gchen19/my-tt-pwm` (separate repo) | the green TT gate on the self-hosted runner; see memory [[tt-gate-local-runner]] |

## Gotchas (from memory)

- **Host nix now runs in-session** (Determinate multi-user daemon, fixed 2026-06-17 via
  `ops/nix-reinstall.sh` — see memory [[tt-gate-local-runner]]). `nix-shell` and a live
  `mandalathread harden` work from a normal session (~3 min/run). The daemon is global, so the
  systemd self-hosted runner should now see `/nix` too — **verify on its first job**, don't
  assume. The TT gate's heavy jobs still run via Docker on the runner; TT `precheck` is
  GitHub-hosted. (Was previously sandbox-only / private-mount-ns — that blocker is gone.)
- Concurrent git activity has happened here before — check `git status`/branch before committing.
- Autonomous self-merge to `main` is blocked unless the user explicitly asks; merging a
  stacked PR's base branch with `--delete-branch` auto-closes (un-reopenably) the
  dependent PR — see memory [[autonomous-pr-merge-blocked]].
