#!/usr/bin/env python3
"""A1 real-device demo — size an IHP SiGe HBT CE amp to a gain spec across corners.

The real-device counterpart to the behavioral OTA demos: every sim is a live ngspice
run of IHP's flagship **SiGe HBT** (npn13G2, VBIC — no OpenVAF/OSDI needed, unlike the
PSP-103 MOS). The sizing loop grows the emitter-finger count `nx` until the gain spec is
met in the **worst** HBT corner (hbt_wcs/typ/bcs) via the corner fan-out.

Run:  python3 spikes/analog-a1-hbt/size_hbt.py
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
TEMPLATE = (HERE / "hbt_ce_amp.spice.tmpl").read_text()

PDK_ROOT = Path(os.environ.get("PDK_ROOT", str(Path.home() / ".ciel")))
LIB = PDK_ROOT / "ihp-sg13g2" / "libs.tech" / "ngspice" / "models" / "cornerHBT.lib"

CORNERS = ["hbt_wcs", "hbt_typ", "hbt_bcs"]  # slow / typical / fast
SPEC = AnalogSpec(
    name="hbt_ce_gain",
    metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, limit=28.0, unit="dB")},
)


def per_corner(params: dict, corner: str):
    """params + corner -> one live ngspice sim of the real HBT amp -> typed result."""
    nx = params.get("nx", 1.0)
    netlist = (
        TEMPLATE.replace("@@LIB@@", str(LIB))
        .replace("@@CORNER@@", corner)
        .replace("@@NX@@", repr(nx))
    )
    with tempfile.NamedTemporaryFile("w", suffix=".spice", dir=HERE, delete=False) as fh:
        fh.write(netlist)
        path = Path(fh.name)
    try:
        result = SpiceRunner(path, spec=SPEC, pdk="ihp-sg13g2", analysis="ac").run(
            corner=corner
        )
    finally:
        path.unlink(missing_ok=True)
    result.provenance.config_snapshot = dict(params)
    return result


def main() -> int:
    if not LIB.exists():
        print(f"IHP HBT models not found at {LIB}\n"
              "Install with: ciel enable --pdk-family ihp-sg13g2 "
              "c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c", file=sys.stderr)
        return 2
    run_fn = make_corner_run_fn(per_corner, CORNERS)
    run = size_analog(run_fn, {"nx": 1.0}, budget=8)
    print(json.dumps(run.to_dict(), indent=2))
    fr = run.final_result
    print(
        f"\nconverged={run.converged} in {len(run.steps)} step(s); "
        f"final Nx={fr.provenance.config_snapshot.get('nx') if fr else '?'}; "
        f"worst-corner gain={fr.measurements.get('gain_db').value if fr else '?'} dB "
        f"(spec >= 28 dB across {', '.join(CORNERS)})",
        file=sys.stderr,
    )
    return 0 if run.converged else 1


if __name__ == "__main__":
    raise SystemExit(main())
