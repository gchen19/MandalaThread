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

Bootstrapped on Linux x86-64. **M0 is done and the core is built and tested:**

- ✅ LibreLane **3.0.4** installed via Nix (FOSSi cache); `--smoke-test` passes; the
  `spm` example runs end-to-end to a clean-signoff GDSII.
- ✅ Typed report model + ingest from the **real** LibreLane `metrics.json`
  (METRICS 2.1), verified against an spm run.
- ✅ Pattern recipe table + the iterate loop (classify → fix → re-run).
- ✅ Flow wrapper, custom-Step proof (subclasses `librelane.steps.Step`), MCP
  server, and a CLI.
- ✅ 33 unit tests green (incl. real-spm-data ingest).

Not yet: a Tiny-Tapeout-tile target run and a `tt-gds-action` acceptance gate
(spec §6 / M4). The introspection + iterate machinery is in place to drive it.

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

## The iterate loop (the point)

```
run flow → ingest typed metrics + signoff
         → classify: clean / pattern-known / needs-judgment
         → pattern-known: apply a conservative recipe (mutate config), re-run
         → needs-judgment: stop, surface a structured summary to the LLM
         → stop on clean signoff, judgment, flow error, or budget
```

Recipes are seeded and auditable (antenna → diode insertion; small setup slack →
post-GRT resizer; congestion → lower `FP_CORE_UTIL`; large setup slack / near-zero
cells → escalate). Every decision and config diff is recorded in the run history.

## License

Apache-2.0 (see [`tapewright-spec.md`](tapewright-spec.md) §2 for the CLA/governance plan).
