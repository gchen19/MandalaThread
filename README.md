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
