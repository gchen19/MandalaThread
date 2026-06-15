# TapeWright — Next-Session Kickoff

**State (2026-06-15):** **M0–M5 done**; the `tt-gds-action` gate runs **green** for
`tt_um_tapewright_pwm` at [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm)
on a **local self-hosted runner**. The post-M5 roadmap ([`docs/roadmap.md`](docs/roadmap.md))
is nearly complete: **P1, P2, P3 done; P4a + P4b done**; **only P4c remains**. Branch
`feat/multi-pdk` (P4b), off `main` pushed to `gchen19/TapeWright`, **111 tests green**, tree clean.

## Resume the environment (installed; persists across sessions)

```bash
cd ~/TapeWright
.venv/bin/pytest -q                       # harness: 111 tests (~0.2s)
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
pdk`. **MCP:** introspection (+ `pdk_profiles`) + `harden`/`iterate_flow`/`optimize_flow`
+ `propose_judgment`.

## Next actions — finish P4 (see [`docs/roadmap.md`](docs/roadmap.md))

1. **P4c — richer MCP surface.** Expose run artifacts as MCP **resources** (GDS preview,
   report cards), add `compare_runs`, an `explain_violation` prompt, and tools to
   trigger/monitor the TT gate. This is the **last roadmap item**.
2. *(Optional, external)* physical shuttle: commit the design in the TT web app before
   **TTSKY26c deadline 2026-09-07** (D-009). Not required for any milestone.

**Done since last kickoff — P4b multi-PDK** (branch `feat/multi-pdk`): `tapewright.pdk`
profile registry (sky130/gf180mcu/ihp-sg13g2), per-PDK recipe validation
(`validated_pdks` + `pdk_warnings`, surfaced in `classify`/`iterate`/MCP), `tt-submit
--pdk` emits correct gate-level cell models, `tapewright pdk` verb, `pdk_profiles` MCP
tool, `designs/gf180_demo/`. Recorded as **D-010**. Open it as a PR off `main`.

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
