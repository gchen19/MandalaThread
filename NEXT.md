# TapeWright — Next-Session Kickoff

**State (2026-06-15):** **M0–M5 done**; the `tt-gds-action` gate runs **green** for
`tt_um_tapewright_pwm` at [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm)
on a **local self-hosted runner**. The post-M5 roadmap ([`docs/roadmap.md`](docs/roadmap.md))
is **complete: P1–P4 all done** (P4c richer MCP shipped this session). Open PRs:
`feat/multi-pdk` (P4b, [#16](https://github.com/gchen19/TapeWright/pull/16)) and
`feat/mcp-resources` (P4c, stacked on it) — **merge in order**. **121 tests green**, tree clean.
Only **optional/external** items remain (no milestone depends on them — see below).

## Resume the environment (installed; persists across sessions)

```bash
cd ~/TapeWright
.venv/bin/pytest -q                       # harness: 121 tests (~0.7s)
.venv/bin/tapewright version              # CLI -> 0.0.1
.venv/bin/tapewright pdk                   # P4b: known PDK profiles (sky130/gf180mcu/ihp-sg13g2)

# LibreLane toolchain (run from a shell with nix on PATH; nix is flaky/sandbox-only
# on this box — see memory tt-gate-local-runner). ~3 min/run:
.venv/bin/tapewright harden  designs/tt_um_tapewright_pwm/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
.venv/bin/tapewright iterate designs/congestion_demo/config.yaml      --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
.venv/bin/tapewright iterate designs/gf180_demo/config.yaml           --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5  # P4b: 2nd PDK
```

## What the closed loop does now (post-M5)

```
verify (cocotb gate, P3b) → harden (LibreLane) → ingest typed metrics
  → classify: clean / pattern-known / needs-judgment / flow-error
  → recover aborts (P1b: placement-overflow → lower util → retry)
  → apply a conservative fix recipe — guarded so it can't regress (P1c)
  → escalate to the judgment layer: LLM/heuristic proposes a bounded change (P2)
  → optimize past closure: Pareto sweep of clean configs (P3a)
  → report card + persistent run history throughout (P1a, P1c)
```

**CLI surface:** `version · metrics · classify · report · diff · history · verify ·
harden · iterate [--judge heuristic] [--verify-cmd …] · optimize --sweep … · tt-submit ·
pdk`. **MCP:** introspection (+ `pdk_profiles`, `compare_runs`) +
`harden`/`iterate_flow`/`optimize_flow` + `propose_judgment` + `tt_gate_status`/`tt_gate_trigger`;
**resources** `tapewright://report/{path}` & `tapewright://gds-preview/{path}`; **prompt**
`explain_violation`.

## Next actions — roadmap P1–P4 complete

The phased roadmap is **done**. What remains is **optional/external**, gated on real-world
deadlines, not code:

1. **Land the two open PRs in order:** `feat/multi-pdk` (P4b,
   [#16](https://github.com/gchen19/TapeWright/pull/16)) then `feat/mcp-resources` (P4c).
   *(I cannot self-merge to `main` — the harness blocks it; a human merges.)*
2. *(Optional, external)* **physical shuttle:** commit the design in the TT web app before
   **TTSKY26c deadline 2026-09-07** (D-009). Not required for any milestone.
3. *(If desired)* a fresh capability arc beyond the current roadmap (e.g. analog/IHP
   validation, an in-process LibreLane Step path, or live multi-PDK hardening on hardware).

**Done this session:** **P4b multi-PDK** (`feat/multi-pdk`) — `tapewright.pdk` profile
registry, per-PDK recipe validation, `tt-submit --pdk`, `tapewright pdk`, `pdk_profiles`
MCP tool, `designs/gf180_demo/`; **D-010**. **P4c richer MCP** (`feat/mcp-resources`) —
report-card + GDS-preview resources, `compare_runs`, `explain_violation` prompt, TT-gate
tools. The roadmap's P4 acceptance (2nd PDK closes through the loop; MCP exposes report
cards as resources) is **met**.

## Map

| Where | What |
|---|---|
| [`docs/roadmap.md`](docs/roadmap.md) | post-M5 phased plan (P1–P4), phase status table |
| `tapewright-spec.md` | implementation brief + milestone status (§8) |
| `docs/decisions.md` | D-001..D-010 (accepted; D-010 = multi-PDK as data) |
| `src/tapewright/` | package — core: models, ingest, config, patterns, iterate, flow, verify, tiles, steps, mcp_server, cli; **post-M5:** `report`, `guard`, `history`, `judgment`, `optimize`, `ttsubmit`, `pdk` |
| `designs/tt_um_tapewright_pwm/` | first silicon target (+ `tt-submission/` gate staging) |
| `designs/congestion_demo/` | dense MAC — placement-overflow recovery demo (P1b) |
| `designs/gf180_demo/` | small counter — multi-PDK breadth demo on GF180MCU (P4b) |
| `gchen19/my-tt-pwm` (separate repo) | the green TT gate on the self-hosted runner; see memory [[tt-gate-local-runner]] |

## Gotchas (from memory)

- **Host nix is sandbox-only**: usable in the Claude Code Bash sandbox, not for the
  systemd self-hosted runner. So live LibreLane runs are flaky from a session; the gate's
  heavy jobs run via Docker on the runner, and TT `precheck` runs GitHub-hosted.
- Concurrent git activity has happened here before — check `git status`/branch before committing.
