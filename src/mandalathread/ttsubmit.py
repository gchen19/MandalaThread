"""Scaffold a Tiny Tapeout submission from a design (roadmap P4a).

Captures the staging done by hand for ``gchen19/my-tt-pwm``: given a design dir
(``src/``, ``info.yaml``, ``docs/``), generate the files to drop into a repo made
from ``TinyTapeout/ttsky-verilog-template`` — the gate-level cocotb harness
(``tb.v`` wrapping the ``tt_um_*`` module, a ``Makefile``, a ``test.py`` copied
from the design or stubbed), the pinned ``gds.yaml`` workflow, and a runbook — so
``tt-gds-action`` runs green. The runner setup itself (Docker, ``/home/runner/pdk``,
precheck-on-GitHub-hosted) is documented in the generated README and in memory
``tt-gate-local-runner``.

Templates use ``@@TOKEN@@`` placeholders (not ``str.format``) so literal Verilog/
YAML braces pass through untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from . import pdk as pdk_profiles

_TB_V = """\
`default_nettype none
`timescale 1ns / 1ps

/* Gate-level-capable testbench: cocotb attaches to this `tb` wrapper, so the same
   test runs against RTL (`make`) and the hardened netlist (`make GATES=yes`). */
module tb ();

  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end

  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;
`ifdef GL_TEST
  wire VPWR = 1'b1;
  wire VGND = 1'b0;
`endif

  @@TOP@@ user_project (
`ifdef GL_TEST
      .VPWR(VPWR),
      .VGND(VGND),
`endif
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

endmodule
"""

_MAKEFILE = """\
# Tiny Tapeout cocotb harness. RTL: `make`   Gate-level: `make GATES=yes`
SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = @@SOURCES@@

ifneq ($(GATES),yes)
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
else
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST -DFUNCTIONAL -DUSE_POWER_PINS -DSIM -DUNIT_DELAY=\\#1
@@GL_SOURCES@@
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v
endif

COMPILE_ARGS 		+= -I$(SRC_DIR)
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb
COCOTB_TEST_MODULES = test
include $(shell cocotb-config --makefiles)/Makefile.sim
"""

_TEST_STUB = """\
# SPDX-License-Identifier: Apache-2.0
# Minimal cocotb test stub — replace with your design's checks. Drives the TT pins
# via the `tb` wrapper so it runs for both RTL and the gate-level netlist.
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles


@cocotb.test()
async def test_project(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 1)
    # TODO: drive ui_in / assert on uo_out for your design.
"""

_GDS_YAML = """\
name: gds

on:
  push:
  workflow_dispatch:

jobs:
  gds:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v6
        with:
          submodules: recursive
      - uses: TinyTapeout/tt-gds-action@@@SHUTTLE@@
        with:
          pdk: @@PDK@@

  precheck:
    needs: gds
    runs-on: ubuntu-24.04
    steps:
      - uses: TinyTapeout/tt-gds-action/precheck@@@SHUTTLE@@

  gl_test:
    needs: gds
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v6
        with:
          submodules: recursive
      - uses: TinyTapeout/tt-gds-action/gl_test@@@SHUTTLE@@

  viewer:
    needs: gds
    runs-on: ubuntu-24.04
    permissions:
      pages: write
      id-token: write
    steps:
      - uses: TinyTapeout/tt-gds-action/viewer@@@SHUTTLE@@
"""

_README = """\
# @@TOP@@ — Tiny Tapeout submission

Scaffolded by `mandalathread tt-submit`. To run the gate:

1. Create a repo **from** `TinyTapeout/ttsky-verilog-template` (provides the
   `tt` submodule and CI scaffold).
2. Copy this folder's contents over the template (src/, info.yaml, docs/, test/,
   `.github/workflows/gds.yaml`); delete the template's example stubs.
3. Push → the `gds` / `precheck` / `gl_test` / `viewer` jobs run.

Pinned to `tt-gds-action@@@SHUTTLE@@` / `@@PDK@@`. To run the heavy jobs on a
local self-hosted runner, see the MandalaThread `my-tt-pwm` README (Docker for
LibreLane, a writable `/home/runner/pdk`, and `precheck` on GitHub-hosted).
"""


@dataclass
class ScaffoldResult:
    out_dir: Path
    files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pdk: Optional[str] = None  # resolved PDK family (P4b), e.g. "sky130"
    shuttle: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "out_dir": str(self.out_dir),
            "files": self.files,
            "warnings": self.warnings,
            "pdk": self.pdk,
            "shuttle": self.shuttle,
        }


def validate_info(info: dict[str, Any]) -> list[str]:
    """Return warnings about an info.yaml that would trip the TT precheck."""
    warnings: list[str] = []
    project = info.get("project", {})
    top = project.get("top_module", "")
    if not top:
        warnings.append("info.yaml: project.top_module is missing")
    elif not top.startswith("tt_um_"):
        warnings.append(f"info.yaml: top_module '{top}' should start with 'tt_um_'")
    if not project.get("source_files"):
        warnings.append("info.yaml: project.source_files is empty")
    if info.get("yaml_version") != 6:
        warnings.append("info.yaml: yaml_version should be 6 (current template)")
    pinout = info.get("pinout", {})
    if any(isinstance(v, list) for v in pinout.values()):
        warnings.append("info.yaml: pinout is list-form; the template uses flat ui[n]/uo[n]")
    return warnings


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def scaffold(
    design_dir: str | Path,
    out_dir: str | Path,
    *,
    shuttle: str = "ttsky26c",
    pdk: str = "sky130A",
) -> ScaffoldResult:
    """Generate a TT-submission bundle from ``design_dir`` into ``out_dir``."""
    design_dir, out_dir = Path(design_dir), Path(out_dir)
    info_path = design_dir / "info.yaml"
    if not info_path.exists():
        raise FileNotFoundError(f"{info_path} not found; need a TT info.yaml")
    info = yaml.safe_load(info_path.read_text()) or {}
    project = info.get("project", {})
    top = project.get("top_module") or design_dir.name
    sources = project.get("source_files") or [f"{top}.v"]

    warnings = validate_info(info)

    # Resolve the PDK to a profile so the gate-level harness uses the right
    # cell-model Verilog (roadmap P4b). Unknown PDK -> fall back to sky130 lines
    # but flag it; unvalidated PDK -> proceed but warn the sources are best-effort.
    profile = pdk_profiles.profile_for(pdk)
    if profile is None:
        warnings.append(
            f"PDK '{pdk}' is unrecognised; gate-level sources fall back to sky130A — "
            "set --pdk to a known PDK (sky130A/gf180mcuD/ihp-sg13g2) or edit test/Makefile."
        )
        profile = pdk_profiles.KNOWN_PDKS[pdk_profiles.DEFAULT_FAMILY]
    elif not profile.validated:
        warnings.append(
            f"PDK '{pdk}' ({profile.family}) is not yet validated by MandalaThread; the "
            f"gate-level sources follow the open_pdks layout but verify them against the "
            f"TT '{shuttle}' template before relying on gl_test."
        )
    gl_sources = pdk_profiles.gl_makefile_lines(profile)

    files: list[str] = []

    def add(rel: str, text: str) -> None:
        _write(out_dir / rel, text)
        files.append(rel)

    # Copy the design's sources, metadata, docs.
    for src in sources:
        src_path = design_dir / "src" / src
        if src_path.exists():
            add(f"src/{src}", src_path.read_text())
        else:
            warnings.append(f"src/{src} not found in design")
    add("info.yaml", info_path.read_text())
    docs = design_dir / "docs" / "info.md"
    if docs.exists():
        add("docs/info.md", docs.read_text())
    else:
        warnings.append("docs/info.md not found in design")

    # Generated harness + workflow.
    add("test/tb.v", _TB_V.replace("@@TOP@@", top))
    add("test/Makefile",
        _MAKEFILE.replace("@@SOURCES@@", " ".join(sources))
        .replace("@@GL_SOURCES@@", gl_sources))
    existing_test = _find_test(design_dir / "test")
    add("test/test.py", existing_test.read_text() if existing_test else _TEST_STUB)
    add(".github/workflows/gds.yaml",
        _GDS_YAML.replace("@@SHUTTLE@@", shuttle).replace("@@PDK@@", pdk))
    add("README.md",
        _README.replace("@@TOP@@", top).replace("@@SHUTTLE@@", shuttle).replace("@@PDK@@", pdk))

    return ScaffoldResult(
        out_dir=out_dir, files=files, warnings=warnings,
        pdk=profile.family, shuttle=shuttle,
    )


def _find_test(test_dir: Path) -> Optional[Path]:
    """A gate-level-style cocotb test in the design, if one exists."""
    if not test_dir.is_dir():
        return None
    for name in ("test.py", "test_pwm.py"):
        if (test_dir / name).exists():
            return test_dir / name
    return None
