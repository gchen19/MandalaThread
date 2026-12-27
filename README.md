<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/gchen19/MandalaThread/main/docs/brand/logo-dark.svg">
    <img src="https://raw.githubusercontent.com/gchen19/MandalaThread/main/docs/brand/logo.svg" alt="MandalaThread" width="480">
  </picture>
</h1>

**The run doctor for LibreLane.** When a chip hardening run fails, MandalaThread reads the
run directory and tells you which step or check failed, why, and which change can fix it on
the target you are building for. It also draws how the blocks of a design connect.

```console
$ mandalathread diagnose .
The flow stopped at OpenROAD.GlobalPlacementSkipIO: [GPL-0301] Utilization 129.732 % exceeds 100%.
  sky130A, LibreLane 3.0.4, Tiny Tapeout, 1x1 tiles

Fix 1: Use tiles: "1x2" in info.yaml (now 1x1).
  The cells need 130 % of the current tile. On 1x2 they would fill about 61 %.
  Note: More tiles cost more, and not every shuttle offers every size. The estimate counts
  cell area only, so routing may still need more.
  Evidence: this kind of fix worked on another design that we hardened.
    -  tiles: "1x1"
    +  tiles: "1x2"
```

It needs only the files the run left behind: no LibreLane, no PDK and no re-run. So it works
on a downloaded CI artifact, in a CI job, or as a tool for an AI agent.

## Add it to your CI

One step after your hardening step. It never changes the result of the job.

**Tiny Tapeout** (`.github/workflows/gds.yaml`, in the `gds` job):

```yaml
      - name: Build GDS
        id: gds                       # add this line to the existing step
        uses: TinyTapeout/tt-gds-action@ttsky27a

      - name: Explain the failure
        if: ${{ failure() && steps.gds.outcome == 'failure' }}
        continue-on-error: true
        uses: gchen19/MandalaThread@92bbf596db71f79e32a955d0f3a5f949ef36223f  # 0.4.0
```

Whole files to copy from: [Tiny Tapeout](https://github.com/gchen19/MandalaThread/blob/main/ci/examples/tinytapeout.yml),
[wafer.space](https://github.com/gchen19/MandalaThread/blob/main/ci/examples/wafer-space.yml).

The answer appears in the job summary and as an annotation on the job. The action
uses the runner's Python, needs no token and sends nothing anywhere. If LibreLane never
started, it checks `info.yaml` and the source list instead, which is where many failed jobs stop.

With `if: ${{ !cancelled() }}` instead, it also looks at jobs that pass. Some mistakes do not fail a
job, such as a `CLOCK_PERIOD` that does not match `clock_hz` in `info.yaml`.

## Install

```bash
pip install "mandalathread[mcp]"
```

Leave out `[mcp]` if you do not need the MCP server. Python 3.10 or newer, Linux or macOS.

## Commands

| Command | What it does |
|---|---|
| `diagnose <dir>` | Why a run failed and what can fix it. Exit code 0 fine, 1 failed, 2 no run found. |
| `preflight <repo>` | Checks the project files of a Tiny Tapeout, wafer.space or plain LibreLane project before you spend time hardening it. |
| `inspect <dir>` | Blocks and how they connect, clocks and resets, as text, HTML, SVG, Mermaid or DOT. |
| `path <run>` | The worst failing timing path, drawn through the blocks it crosses. |
| `handoff <run>` | A script that opens the run in OpenROAD, for OpenROAD-MCP or by hand. |
| `metrics`, `report`, `diff`, `history` | Numbers of one run, a report card, and comparisons. |
| `harden`, `iterate`, `optimize` | Run LibreLane once, in a fix-and-retry loop, or as a sweep. |
| `lint`, `lec`, `cdc`, `verify` | Pre-hardening checks. They say "not checked" when they could not check. |

`<dir>` can be a run, a design or a project directory; the newest run in it is used.

[![Block diagram of a RISC-V core, drawn by `mandalathread inspect`](https://raw.githubusercontent.com/gchen19/MandalaThread/main/docs/examples/rv32_core.svg)](https://github.com/gchen19/MandalaThread/blob/main/docs/examples/README.md)

`inspect` reads the RTL with Yosys if it is installed, or else the netlist in the newest run
([examples](https://github.com/gchen19/MandalaThread/blob/main/docs/examples/README.md)). LibreLane flattens the design, so for many cells of a
timing path the block is only a guess or unknown; `path` says which.

## Use it alongside

MandalaThread reads finished runs. Other tools do the rest well, and we suggest installing
them too:

| For | Use |
|---|---|
| Asking OpenROAD questions about a live design: timing reports, what-if placement, images | [OpenROAD-MCP](https://github.com/The-OpenROAD-Project/OpenROAD-MCP) |
| Creating and submitting a Tiny Tapeout project | [Tiny Tapeout skills](https://github.com/TinyTapeout/skills) |
| Looking at waveforms from an agent | [wavepeek](https://github.com/kleverhq/wavepeek) |
| Tracing one signal through a gate-level netlist | [naja-scope](https://github.com/keplertech/naja-scope) |
| A graphical front end for LibreLane | [LanEx](https://github.com/lanex-eda/lanex) |
| Viewing the layout | `librelane --last-run --flow OpenInKLayout <config>`. Diagnose first: this writes into the run |

MandalaThread has no OpenROAD console on purpose. `mandalathread handoff` writes the load
script for the corner that fails and lists the exact OpenROAD-MCP calls to make, so an agent with both servers can go
from "setup fails by 1.1 ns" to asking OpenROAD about that path.

## MCP server

```bash
claude mcp add mandalathread --env MANDALATHREAD_ROOT="$PWD" \
  --env LIBRELANE_REPO="$HOME/librelane" -- mandalathread-mcp
claude mcp add openroad-mcp -- \
  nix shell "$HOME/librelane#openroad" --command npx -y openroad-mcp@1.1.0
```

The second line runs OpenROAD-MCP (Node 22 or newer) with LibreLane's own OpenROAD, which can
open the databases that LibreLane wrote. If a matching `openroad` is on your `PATH`, plain
`npx -y openroad-mcp` is enough.

| Tools | |
|---|---|
| Read a run | `list_runs`, `diagnose_run`, `run_metrics`, `run_violations`, `compare_runs` |
| Look at a design | `preflight_project`, `design_overview`, `block_diagram`, `explain_path` |
| Run LibreLane in the background | `start_harden`, `start_iterate`, `job_status`, `cancel_job` |
| Hand over | `openroad_handoff` |

Every path you pass must be inside `MANDALATHREAD_ROOT`, except `pdk_root`. The `start_` tools need `librelane`
on the `PATH` or `LIBRELANE_REPO`, and `PDK_ROOT` if the PDK is not in `~/.ciel`. See
[SECURITY.md](https://github.com/gchen19/MandalaThread/blob/main/SECURITY.md) for what the limits do and do not protect.

## What to trust

**Every fix says how we know it:** *measured* (we hardened a design with and without it),
*observed* (it worked in a public project), *documented* (LibreLane or OpenROAD source) or
*inferred*. If no rule matches, it says so and shows the evidence; it does not guess.

**It never suggests switching a check off** (`ERROR_ON_*`, narrower corners) as a fix, and it
reports a run that passed only that way. A missing result is "incomplete", never "clean", and so is
timing that was not really checked, for example because registers have no clock.

**It doubts your settings before your design.** If a value that you changed can explain the failure,
that comes first, as a question: you may have chosen it on purpose.

| | Tested with |
|---|---|
| Diagnosis | 18 hardens of our own (sky130A, LibreLane 3.0.4), 132 single faults that we put into working designs (sky130A, gf180mcuD, ihp-sg13g2; LibreLane 3.0.4), and 41 failed public Tiny Tapeout runs (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l; LibreLane 3.0.x, 3.1.0.dev3 and 3.1.0rc1) |
| Check table | Compared with the LibreLane 3.0.4, 3.0.5, 3.0.19, 3.1.0rc2 and 3.1.0 source |
| Running the flow | LibreLane 3.0.4 through Nix on sky130A, gf180mcuD and ihp-sg13g2; through its container on sky130A |
| GitHub action | Its script, on all of those runs in a simulated runner; the action in a real Tiny Tapeout project: a job that passed, one that failed and one whose config was refused (sky130A, LibreLane 3.1.0) |
| OpenROAD handoff | OpenROAD-MCP 1.1.0 with the OpenROAD of LibreLane 3.0.4 |
| wafer.space | The template's layout and settings only; no failed wafer.space run has been seen yet |

Not covered: OpenLane 1, ORFS, and commercial tools.

## Documentation

- [How it works](https://github.com/gchen19/MandalaThread/blob/main/docs/architecture.md): modules, how a run is judged, how to add a rule
- [Decisions](https://github.com/gchen19/MandalaThread/blob/main/docs/decisions.md) and [changelog](https://github.com/gchen19/MandalaThread/blob/main/CHANGELOG.md)
- [Setting up LibreLane](https://github.com/gchen19/MandalaThread/blob/main/docs/m0-setup.md) for `harden` and `iterate`
- [`designs/`](https://github.com/gchen19/MandalaThread/tree/main/designs): example designs, from a PWM tile to a RISC-V core

## Contributing

A failed run that MandalaThread explains badly is the most useful thing you can send: open an
issue with the `diagnose --format json` output. See [CONTRIBUTING.md](https://github.com/gchen19/MandalaThread/blob/main/CONTRIBUTING.md).

Apache-2.0. See [NOTICE](https://github.com/gchen19/MandalaThread/blob/main/NOTICE) for third-party designs under `designs/`.
