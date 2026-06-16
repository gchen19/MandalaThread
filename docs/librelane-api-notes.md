# LibreLane API Notes

> **Status: VERIFIED against the installed LibreLane 3.0.4** (Linux x86-64, Nix,
> 2026-06-13). These are facts read off the real install + a real `spm` run, not
> research guesses. Re-verify if the pinned version changes (resolves decision O-C).

---

## 0. Pinned version / environment

| | |
|---|---|
| LibreLane version | **3.0.4** (`librelane.__version__`; git tag `3.0.4`) |
| Install | Nix (`nix-shell` in `~/librelane`), FOSSi cache `nix-cache.fossi-foundation.org` |
| LibreLane Python | **3.13.9** (inside the nix-shell) |
| Package path | `…/python3-3.13.9-env/lib/python3.13/site-packages/librelane` |
| PDK | `sky130A` via `ciel`; store at `~/.ciel/ciel/sky130/versions/<open_pdks_hash>` |
| `/nix` store size after toolchain | ~5.8 GB |
| Top-level modules | `__main__, __version__, common, config, container, env_info, flows, logging, plugins, state, steps, …` |

---

## 1. Confirmed API surface (mental model grounded)

Import paths all import cleanly in 3.0.4:

```python
from librelane.steps  import Step          # base class; module librelane.steps.step
from librelane.flows  import Flow          # module librelane.flows.flow
from librelane.state  import State, DesignFormat   # module librelane.state.state
from librelane.config import Config, Variable      # librelane.config.{config,variable}
```

- **`Step`** — base class to subclass. Public surface includes: `id`, `name`,
  `inputs`, `outputs`, `run`, `run_subprocess`, `load`, `get_log_path`,
  `get_implementation_id`, `output_processors`, `layout_preview`.
  Registration: **`Step.factory.register()`** (decorator). A custom step's
  `run(self, state_in, **kwargs)` returns a `(views_update, metrics_update)` tuple.
  *Verified:* `tapewright.steps.make_metric_annotation_step()` subclasses
  `librelane.steps.step.Step` and registers without error in the nix env.
- **`Flow`** — public: `factory`, `FlowFactory`, `Steps`, `init_with_config`,
  `run`, `run_dir`, `start`, `step_objects`, `toolbox`, `config_vars`,
  `get_all_config_variables`, `display_help`. The Classic flow is the default CLI
  flow. (`get_all_config_variables()` is the way to validate recipe variable names.)
- **`State`** — module `librelane.state.state`; serialised per step to
  `state_in.json` / `state_out.json` (see §3).
- **`DesignFormat`** — factory/registry style (`by_id`, `factory`, `register`,
  `value`, `folder`). The concrete format ids appear as keys in `state_out.json`.

---

## 2. Run-directory layout (from a real `spm` run)

`librelane <config>` creates `…/<design>/runs/RUN_<timestamp>/`:

```
RUN_2026-06-13_00-32-19/
├── 01-verilator-lint/ … 76-misc-reportmanufacturability/   # one dir per step
│   ├── state_in.json        # State entering the step
│   ├── state_out.json       # State leaving the step (design-format → path + metrics)
│   └── or_metrics_out.json  # per-step OpenROAD METRICS 2.1 (OpenROAD steps only)
├── resolved.json            # the fully-resolved config snapshot (provenance)
└── final/
    ├── metrics.json         # ★ aggregated metrics (303 keys) — primary ingest point
    └── metrics.csv
```

Key flow steps observed (76 total): verilator-lint → yosys-synthesis →
openroad-floorplan → …pdn… → ioplacement → globalplacement → cts → resizer →
globalrouting → checkantennas → diodesonports → detailedrouting → fillinsertion →
rcx → magic/klayout-streamout → magic/klayout-drc → netgen-lvs → setup/hold checkers.

**Final State design-format keys** (`state_out.json`): `def, gds, klayout_gds,
mag, mag_gds, lef, lib, nl, pnl, vh, odb, sdc, sdf, spef, spice, json_h, metrics,
render`. → the final **GDSII** is the `gds` key.

`resolved.json` shape: flat config dict (e.g. `PDK: sky130A`, `CLOCK_PERIOD: 10`,
`FP_CORE_UTIL: 45`, `RUN_*` toggles, `DIODE_CELL`, …) plus a `meta` block:
`{version, flow, librelane_version: "3.0.4", substituting_steps, step}`.

---

## 3. Metric keys (METRICS 2.1) — what `tapewright.ingest` maps

`final/metrics.json` is a flat dict of `__`-delimited names; many have a
`__corner:<corner>` suffix (e.g. `nom_tt_025C_1v80`). The **non-suffixed**
aggregate is the worst across corners — ingest prefers it. Verified keys:

| Concept | Metric key | spm value |
|---|---|---|
| Worst setup negative slack | `timing__setup__wns` | 0 (met) |
| Setup TNS | `timing__setup__tns` | 0 |
| Setup violation count | `timing__setup_vio__count` | 0 |
| Hold wns / vio | `timing__hold__wns` / `timing__hold_vio__count` | 0 / 0 |
| Instance count | `design__instance__count` | 1226 |
| Cell area (µm²) | `design__instance__area` | 7214.42 |
| Die / core area | `design__die__area` / `design__core__area` | 10367.1 / 7214.42 |
| Utilisation (0-1) | `design__instance__utilization` | 0.630246 |
| Est. wirelength | `route__wirelength__estimated` | 6388.81 |
| Routing DRC | `route__drc_errors` | 0 |
| Antenna | `route__antenna_violation__count`, `antenna__violating__nets` | 0, 0 |
| Magic / KLayout DRC | `magic__drc_error__count` / `klayout__drc_error__count` | 0 / 0 |
| LVS errors | `design__lvs_error__count` | 0 |
| Power (W) | `power__total` (`__internal__/__switching__/__leakage__total`) | 0.001477 |

**Gotcha:** STA emits `1.7976931348623157e+308` (float-max) as an "infinite /
no-path slack" sentinel; ingest normalises it to `None` (see `ingest._num`). Clock
period is **not** a metric — pull `CLOCK_PERIOD` from `resolved.json`.

---

## 4. Gotchas / surprises

- **`config.json` vs `config.yaml`:** the packaged `spm` example uses
  `librelane/examples/spm/config.yaml` (not `config.json`). `config.json` only
  exists for `spm-user_project_wrapper`.
- **`nixpkgs` warning under `nix-shell --run`:** you'll see `error: file 'nixpkgs'
  was not found in the Nix search path … uses bash from your environment`. This is
  cosmetic — the Determinate installer sets no `<nixpkgs>` channel, so `nix-shell`
  can't build an interactive bash and falls back to the env bash. The toolchain and
  `librelane` still run correctly. (Avoid by `nix develop` or setting `NIX_PATH`.)
- **In-process vs subprocess:** `librelane` lives in the nix Python 3.13 env. To use
  it in-process (needed for custom Steps), run TapeWright under that interpreter
  (`PYTHONPATH=.../src`); otherwise drive it as a subprocess (the default in
  `tapewright.flow`). Custom-Step import was verified via `PYTHONPATH=src` inside
  the nix-shell.

## Macro / SRAM keys (verified for order 09, sram_demo)

Verified by name against a real LibreLane 3.0.4 resolved config
(`tests/fixtures/spm_resolved.json`) and the installed PDK:

- **Macro definition (3.x):** `MACROS` — a dict `module -> {gds:[...], lef:[...],
  lib:{"*":[...]}, nl:[...], instances:{name:{location:[x,y], orientation}}}`.
  Simpler alternative: `EXTRA_LEFS` / `EXTRA_GDS` / `EXTRA_VERILOG_MODELS`.
- **PDN over macro:** `PDN_CONNECT_MACROS_TO_GRID` (bool), `PDN_MACRO_CONNECTIONS`
  (power-pin hookup), `PDN_HORIZONTAL_HALO` / `PDN_VERTICAL_HALO`.
- **Macro placement halo:** `FP_MACRO_HORIZONTAL_HALO` / `FP_MACRO_VERTICAL_HALO`;
  fixed placement via `MACROS.<m>.instances.<i>.location` or `MACRO_PLACEMENT_CFG`.
- **Macro-bearing metrics (emitted even for standard-cell runs, as 0):**
  `design__instance__count__macros`, `design__instance__area__macros`.

Packaged sky130 SRAM macros ship with the installed sky130A PDK under
`$PDK_ROOT/sky130A/libs.ref/sky130_sram_macros/{gds,lef,lib,spice,verilog}/`
(e.g. `sky130_sram_1kbyte_1rw1r_8x1024_8`) — no OpenRAM generation needed.
The exact PDN/placement *values* still need runner confirmation during hardening.
