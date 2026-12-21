#!/usr/bin/env python3
"""A1 two-stage Miller OTA — compensate phase margin across corners, live.

The capstone A1 demo: a real two-stage Miller OTA (IHP PSP-103 MOS via OSDI) whose
**phase margin** the sizing loop tunes by growing the Miller cap `c_c` until PM ≥ 60°
holds across mos_ss/tt/ff — the canonical Miller-compensation move, driven by the harness
with worst-corner signoff. DC gain is checked too (≥ 40 dB).

Prereq: OSDI models compiled (see spikes/analog-a1-mos-ota/README.md); ngspice via nix.
Run:  python3 spikes/analog-a1-miller-ota/size_miller.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from mandalathread.analog.corners import make_corner_run_fn  # noqa: E402
from mandalathread.analog.flow import SpiceRunner  # noqa: E402
from mandalathread.analog.loop import size_analog  # noqa: E402
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec  # noqa: E402

HERE = Path(__file__).resolve().parent
TEMPLATE = (HERE / "miller_ota.spice.tmpl").read_text()

PDK_ROOT = Path(os.environ.get("PDK_ROOT", str(Path.home() / ".ciel")))
NG = PDK_ROOT / "ihp-sg13g2" / "libs.tech" / "ngspice"
LIB = NG / "models" / "cornerMOSlv.lib"
OSDI = NG / "osdi"
OSDI_MODELS = ["psp103.osdi", "psp103_nqs.osdi", "r3_cmc.osdi", "mosvar.osdi"]

CORNERS = ["mos_ss", "mos_tt", "mos_ff"]
SPEC = AnalogSpec(
    name="miller_ota",
    metrics={
        "phase_margin": MetricSpec("phase_margin", Direction.MIN, limit=60.0, unit="deg"),
        "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
    },
)

_WORK = Path(tempfile.mkdtemp(prefix="miller-ota-"))


def per_corner(params: dict, corner: str):
    cc = params.get("c_c", 1.0)
    netlist = (
        TEMPLATE.replace("@@LIB@@", str(LIB))
        .replace("@@CORNER@@", corner)
        .replace("@@CC@@", repr(cc))
    )
    path = _WORK / f"miller_{corner}.spice"
    path.write_text(netlist)
    result = SpiceRunner(path, spec=SPEC, pdk="ihp-sg13g2", analysis="ac").run(corner=corner)
    result.provenance.config_snapshot = dict(params)
    return result


def main() -> int:
    missing = [m for m in OSDI_MODELS if not (OSDI / m).exists()]
    if missing or not LIB.exists():
        print(
            f"Missing OSDI models {missing} under {OSDI}.\n"
            f"Compile: cd {NG.parent}/verilog-a && PATH=~/.local/bin:$PATH ./openvaf-compile-va.sh",
            file=sys.stderr,
        )
        return 2
    (_WORK / ".spiceinit").write_text(
        "\n".join(f"osdi {OSDI / m}" for m in OSDI_MODELS) + "\n"
    )
    try:
        run_fn = make_corner_run_fn(per_corner, CORNERS)
        run = size_analog(run_fn, {"c_c": 1.0}, budget=10)
    finally:
        for p in _WORK.glob("*"):
            p.unlink()
        _WORK.rmdir()
    print(json.dumps(run.to_dict(), indent=2))
    fr = run.final_result
    if fr:
        print(
            f"\nconverged={run.converged} in {len(run.steps)} step(s); "
            f"final Cc={fr.provenance.config_snapshot.get('c_c')} pF; "
            f"worst-corner PM={fr.measurements.get('phase_margin').value:.1f} deg, "
            f"gain={fr.measurements.get('gain_db').value:.1f} dB",
            file=sys.stderr,
        )
    return 0 if run.converged else 1


if __name__ == "__main__":
    raise SystemExit(main())
