"""Build LibreLane run-directory fixtures for tests/test_diagnose.py.

Built into a temporary directory at test time rather than committed, because
each run carries the real ~1 MB spm resolved config.

These are *constructed*, not captured: the machine that wrote them could not
run LibreLane (its Nix binary cache was unreachable). They follow LibreLane
3.0.4's source exactly where it matters to the parser:

* step dirs are ``<ordinal>-<slugified step id>`` (flows/flow.py dir_for_step)
  over the Classic flow's step list (flows/classic.py);
* every step writes state_in.json + config.json (meta.step = its id) before it
  runs, and state_out.json + runtime.txt only when it finishes
  (steps/step.py start());
* error.log holds bare ERROR-level messages; checker lines use the
  "<value> <description> found.[ - deferred]" format (steps/checker.py), and a
  failed subprocess logs the three records from steps/step.py run_subprocess.

The metrics and resolved config are the real ones from a LibreLane 3.0.4 spm
run (tests/fixtures/spm_*.json), with single values changed per scenario.
OpenROAD's GPL-0302 message text below is illustrative; the parser keys on the
code.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

FIX = Path(__file__).resolve().parent / "fixtures"

CLASSIC = """Verilator.Lint Checker.LintTimingConstructs Checker.LintErrors
Checker.LintWarnings Yosys.JsonHeader Yosys.Synthesis Checker.YosysUnmappedCells
Checker.YosysSynthChecks Checker.NetlistAssignStatements OpenROAD.CheckSDCFiles
OpenROAD.STAPrePNR OpenROAD.Floorplan OpenROAD.DumpRCValues
Odb.CheckMacroAntennaProperties Odb.SetPowerConnections OpenROAD.CutRows
OpenROAD.TapEndcapInsertion OpenROAD.GeneratePDN OpenROAD.GlobalPlacementSkipIO
OpenROAD.IOPlacement OpenROAD.GlobalPlacement Odb.WriteVerilogHeader
Checker.PowerGridViolations OpenROAD.STAMidPNR OpenROAD.RepairDesignPostGPL
OpenROAD.DetailedPlacement OpenROAD.CTS OpenROAD.ResizerTimingPostCTS
OpenROAD.GlobalRouting OpenROAD.CheckAntennas OpenROAD.RepairDesignPostGRT
OpenROAD.ResizerTimingPostGRT OpenROAD.DetailedRouting Checker.TrDRC
Odb.ReportDisconnectedPins Checker.DisconnectedPins Odb.ReportWireLength
Checker.WireLength OpenROAD.FillInsertion OpenROAD.RCX OpenROAD.STAPostPNR
Magic.StreamOut KLayout.StreamOut Magic.WriteLEF KLayout.XOR Checker.XOR
Magic.DRC KLayout.DRC Checker.MagicDRC Checker.KLayoutDRC
Magic.SpiceExtraction Checker.IllegalOverlap Netgen.LVS Checker.LVS
Checker.SetupViolations Checker.HoldViolations Checker.MaxSlewViolations
Checker.MaxCapViolations Misc.ReportManufacturability""".split()


def slugify(value: str) -> str:  # librelane/common/misc.py slugify
    value = re.sub(r"[^\w\s\-\.]", "", value).strip().lower()
    return re.sub(r"[\s\.]+", "-", value)


def make_run(base: Path, name: str, *, stop_at: str | None = None, error_log: str = "",
             metric_overrides: dict | None = None,
             config_overrides: dict | None = None) -> Path:
    run = Path(base) / name
    if run.exists():
        shutil.rmtree(run)
    run.mkdir()
    resolved = json.loads((FIX / "spm_resolved.json").read_text())
    resolved.update(config_overrides or {})
    (run / "resolved.json").write_text(json.dumps(resolved, indent=1))
    width = len(str(len(CLASSIC)))
    for i, sid in enumerate(CLASSIC, 1):
        d = run / f"{str(i).zfill(width)}-{slugify(sid)}"
        d.mkdir()
        (d / "state_in.json").write_text("{}\n")
        (d / "config.json").write_text(json.dumps(
            {"meta": {"librelane_version": "3.0.4", "step": sid}}))
        if sid == stop_at:
            break
        (d / "state_out.json").write_text("{}\n")
        (d / "runtime.txt").write_text("00:00:01.000\n")
    (run / "error.log").write_text(error_log)
    (run / "warning.log").write_text("")
    (run / "flow.log").write_text("")
    if stop_at is None:
        metrics = json.loads((FIX / "spm_metrics.json").read_text())
        metrics.update(metric_overrides or {})
        (run / "final").mkdir()
        (run / "final" / "metrics.json").write_text(json.dumps(metrics, indent=1))
    return run


SCENARIOS = ("clean", "drc_lvs_deferred", "timing_deferred", "placement_abort",
             "lint_abort")


def make_all(base: Path) -> dict[str, Path]:
    out = {}
    out["clean"] = make_run(base, "clean")
    out["drc_lvs_deferred"] = make_run(base, "drc_lvs_deferred",
             metric_overrides={"magic__drc_error__count": 12,
                               "design__lvs_error__count": 3},
             error_log="12 Magic DRC errors found. - deferred\n"
                       "3 LVS errors found. - deferred\n")
    out["timing_deferred"] = make_run(base, "timing_deferred",
             metric_overrides={
                 "timing__setup_vio__count": 9,
                 "timing__setup_vio__count__corner:nom_tt_025C_1v80": 4,
                 "timing__setup_vio__count__corner:nom_ss_100C_1v60": 5,
                 "timing__setup__ws": -0.42, "timing__setup__wns": -0.42,
             })
    out["placement_abort"] = make_run(base, "placement_abort", stop_at="OpenROAD.GlobalPlacement",
             config_overrides={"FP_CORE_UTIL": 65},
             error_log=(
                 "[GPL-0302] Use a higher -density or re-floorplan with a larger "
                 "core area.\n"
                 "Subprocess had a non-zero exit.\n"
                 "Last 3 line(s):\n"
                 "[ERROR GPL-0302] Use a higher -density or re-floorplan with a "
                 "larger core area.\n"
                 "Error: gpl.tcl, 34 GPL-0302\n"
                 "child process exited abnormally\n"
                 "\n"
                 "Full log file: 'runs/RUN_fixture/21-openroad-globalplacement/"
                 "openroad-globalplacement.log'\n"))
    out["lint_abort"] = make_run(base, "lint_abort", stop_at="Checker.LintErrors",
             error_log="2 Lint errors found.\n")

    return out
