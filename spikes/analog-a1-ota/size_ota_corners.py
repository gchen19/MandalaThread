#!/usr/bin/env python3
"""A1 corner fan-out demo — size the behavioral OTA across ss/tt/ff, live.

Same behavioral OTA as `size_ota.py`, but each sizing step now runs **three** real ngspice
sims (one per corner) and signs off on the *worst* one via `make_corner_run_fn` +
`worst_case_result`. The slow (ss) corner gates convergence, so the loop sizes further than
the single-corner (tt) run did — exactly the point of corner-aware sizing.

Corners are behavioural here (a per-corner transconductance factor); real PVT corners select
the IHP `.lib` sections (mos_ss/tt/ff) once PSP-103/OSDI is wired (see README). Monte-Carlo
is the same fan-out with sample labels.

Run:  python3 spikes/analog-a1-ota/size_ota_corners.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from mandalathread.analog.corners import make_corner_run_fn  # noqa: E402
from mandalathread.analog.flow import SpiceRunner  # noqa: E402
from mandalathread.analog.loop import size_analog  # noqa: E402
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec  # noqa: E402

HERE = Path(__file__).resolve().parent
TEMPLATE = (HERE / "ota_behavioral.spice.tmpl").read_text()

GM0 = 3e-4
# Behavioural PVT: the slow corner has less transconductance, the fast corner more.
CORNER_FACTOR = {"ss": 0.7, "tt": 1.0, "ff": 1.4}

SPEC = AnalogSpec(
    name="ota_gain",
    metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB")},
)


def per_corner(params: dict, corner: str):
    """params + corner -> one live ngspice sim -> typed AnalogResult."""
    w = params.get("w_input", 1.0)
    gm = GM0 * w * CORNER_FACTOR[corner]
    netlist = TEMPLATE.replace("@@GM@@", repr(gm))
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
    run_fn = make_corner_run_fn(per_corner, ["ss", "tt", "ff"])
    run = size_analog(run_fn, {"w_input": 1.0}, budget=12)
    print(json.dumps(run.to_dict(), indent=2))
    final_w = (
        run.final_result.provenance.config_snapshot.get("w_input")
        if run.final_result
        else "?"
    )
    print(
        f"\nconverged={run.converged} in {len(run.steps)} step(s); "
        f"final w_input={final_w} (worst corner = ss); "
        f"worst-case gain={run.final_result.measurements.get('gain_db').value if run.final_result else '?'} dB",
        file=sys.stderr,
    )
    return 0 if run.converged else 1


if __name__ == "__main__":
    raise SystemExit(main())
