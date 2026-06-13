# TapeWright

**An agent/MCP harness over the open digital ASIC flow (LibreLane / OpenROAD).**

TapeWright is a thin *judgment and interpretation* layer on top of the open-source
RTL-to-GDSII flow. It does **not** re-implement the engines (Yosys, OpenROAD,
Magic, KLayout, Netgen). It adds the two things the raw flow lacks for an AI agent:

1. a structured, typed, queryable view of the flow's dense report output, and
2. a closed **iterate loop** — read a violation/metric, mutate config, re-run.

Third project in the Hephaestus ecosystem, alongside **SilkRoute** (KiCad MCP) and
**DriftPin** (FreeCAD MCP). See [`tapewright-spec.md`](tapewright-spec.md) for the
full brief and [`docs/`](docs/) for the ecosystem assessment, decisions, and setup.

## Status (2026-06-13)

Bootstrapped on Linux x86-64; **M0–M5 done** — the TT signoff gate is **green**.

- ✅ **M0** — LibreLane **3.0.4** + SKY130A via Nix/ciel; `--smoke-test` passes; `spm`
  runs end-to-end to clean signoff. API verified in [`docs/librelane-api-notes.md`](docs/librelane-api-notes.md).
- ✅ **M0.5** — cocotb JUnit → typed pass/fail; the TT design's testbench **passes** on Verilator.
- ✅ **M1** — flow wrapper → structured `RunResult`; custom Step subclasses `librelane.steps.Step`.
- ✅ **M2** — typed model ingested from the **real** `metrics.json` (METRICS 2.1); pattern recipes + classifier.
- ✅ **M3** — MCP server (8 tools) + CLI; `iterate` loop drives **live** LibreLane.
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

**40 unit tests green** (incl. ingest against real spm data + the iterate loop, antenna→clean
and congestion→clean convergence). See the first silicon target in
[`designs/tt_um_tapewright_pwm/`](designs/tt_um_tapewright_pwm/).

## Architecture

| Module | Responsibility |
|---|---|
| `tapewright.models` | Typed metrics/signoff/provenance dataclasses (spec §4) |
| `tapewright.ingest` | Parse LibreLane `metrics.json` / `resolved.json` → typed model |
| `tapewright.config` | Config-as-data: load / **pure** mutate / diff / write |
| `tapewright.patterns` | Violation-class → conservative fix-recipe table; outcome classifier |
| `tapewright.iterate` | The closed loop: run → classify → fix → re-run → stop |
| `tapewright.flow` | LibreLane flow wrapper → structured `RunResult` (nix-shell or in-env) |
| `tapewright.verify` | cocotb JUnit `results.xml` → typed pass/fail (M0.5 on-ramp) |
| `tapewright.tiles` | Tiny Tapeout tile-fit checks (spec §6 DoD #5) |
| `tapewright.steps` | Custom LibreLane Steps (the §3.2 plugin proof) |
| `tapewright.mcp_server` | MCP tool surface (introspection + orchestration) |
| `tapewright.cli` | `tapewright` command-line entrypoint |

## Quickstart

**1. Install the LibreLane toolchain** (one-time) — see
[`docs/m0-setup.md`](docs/m0-setup.md). On this machine it's already done:
`librelane --smoke-test` passes and `spm` runs.

**2. Install TapeWright** (its own venv; pure-Python, no EDA deps):

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"   # add ,mcp for the server: ".[dev,mcp]"
.venv/bin/pytest
```

**3. Introspect a run** (works on any LibreLane run directory):

```bash
tapewright metrics  /path/to/design --latest   # typed metrics summary
tapewright classify /path/to/design --latest   # outcome + suggested fix-recipes
tapewright verify   results.xml                # cocotb JUnit pass/fail
```

Example, against the real `spm` run produced during M0:

```json
{ "pdk": "sky130A", "librelane_version": "3.0.4", "wns_ns": 0.0,
  "instances": 1226, "utilization_pct": 63.0246, "drc": 0, "lvs_pass": true,
  "antenna": 0, "signoff_clean": true, "power_w": 0.00148 }
```

**4. Run the flow / iterate loop** (shells out to LibreLane via nix-shell):

```bash
tapewright harden  <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
tapewright iterate <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 5
```

**5. MCP server** (for Claude Desktop / Cursor / agents):

```bash
pip install -e ".[mcp]"
tapewright-mcp        # exposes get_metrics, get_violations, classify_run,
                      # mutate_config, parse_verification, harden, iterate_flow
```

## How it all works (RTL → green gate)

TapeWright treats the flow as **data in, typed data out**, with a closed loop in
between. It never re-implements an engine and never regex-parses stdout — it drives
LibreLane and reads its structured surfaces.

```
RTL + config (YAML)
  → drive LibreLane via nix-shell ──────────────► tapewright.flow  → RunResult
  → ingest metrics.json / resolved.json ────────► tapewright.ingest → typed RunMetrics
  → classify: clean / pattern-known / judgment ─► tapewright.patterns
       ├─ clean         → accept
       ├─ pattern-known → apply a conservative fix recipe (mutate config), re-run
       └─ judgment      → stop, surface a structured summary to the LLM
  → stop on clean signoff, judgment, flow error, or budget
  → tile-fit check (Tiny Tapeout 1×1) ──────────► tapewright.tiles
```

1. **Design as data.** A design is RTL plus a LibreLane config (`designs/<d>/config.yaml`).
   Config is loaded, **purely** mutated, and diffed as plain dicts — never string-patched
   (`tapewright.config`).
2. **Drive the flow.** `tapewright.flow.LibreLaneRunner` runs LibreLane (via `nix-shell`)
   and returns a structured `RunResult`.
3. **Read the result.** `tapewright.ingest` parses the aggregated `metrics.json` (OpenROAD
   METRICS 2.1) into typed `RunMetrics` (timing / area / routing / signoff / power /
   provenance), normalising sentinels and signoff counts.
4. **Classify + fix.** `tapewright.patterns.classify` routes a completed run; the
   `tapewright.iterate` loop applies the first matching **conservative, auditable** recipe
   and re-runs. Seeded recipes: antenna → diode insertion; small setup slack → post-GRT
   resizer; congestion → lower `FP_CORE_UTIL`. PPA tradeoffs (large setup slack, near-zero
   cells) **escalate** to judgment rather than auto-applying. Every decision and config diff
   is recorded in the run history.
5. **Check the tile.** `tapewright.tiles` verifies the result fits a Tiny Tapeout 1×1 tile.
6. **The acceptance oracle.** The signoff truth is a green **`tt-gds-action`** run — harden →
   DRC → LVS → gate-level cocotb → viewer, the same suite a real shuttle runs (D-004). It is
   proven for the first target `tt_um_tapewright_pwm`, whose gate runs **green** at
   [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm).

Everything above is exposed two ways: the `tapewright` **CLI** and an **MCP server**
(`tapewright-mcp`) for agents.

### Running the gate on your own hardware

The `tt-gds-action` gate can run on a **self-hosted GitHub Actions runner** so the heavy
silicon work executes locally: `gds` / `gl_test` / `viewer` run on the runner (it needs
Docker for LibreLane and a writable `/home/runner/pdk`), while the nix-based `precheck` runs
GitHub-hosted — its single-user nix install can't coexist with a host's root-owned multi-user
nix, and containerizing it proved fragile. The full runner setup and rationale are in the
[`my-tt-pwm` README](https://github.com/gchen19/my-tt-pwm).

## Contributing & governance

- **License:** [Apache-2.0](LICENSE) (see [`NOTICE`](NOTICE)).
- **Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) — dev setup, DCO sign-off,
  and the [`CLA`](CLA.md) required before merge.
- **Governance:** [`GOVERNANCE.md`](GOVERNANCE.md) — roles, decisions (ADRs in
  [`docs/decisions.md`](docs/decisions.md)), and scope guardrails.
- **Conduct:** [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) (Contributor Covenant 2.1).
- **Security:** [`SECURITY.md`](SECURITY.md) — report privately, not via issues.
- **Trademarks:** [`TRADEMARKS.md`](TRADEMARKS.md) — the code is Apache-2.0; the
  "TapeWright" name has a usage policy.
- **Releases:** [`RELEASING.md`](RELEASING.md) + [`CHANGELOG.md`](CHANGELOG.md).
