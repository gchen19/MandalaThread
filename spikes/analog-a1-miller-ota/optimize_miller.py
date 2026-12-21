#!/usr/bin/env python3
"""A1 Pareto demo — the Miller OTA's UGBW-vs-phase-margin trade-off, live.

Sweeps the Miller cap `c_c` over the real two-stage OTA (PSP-103 MOS via OSDI) and reports
the **Pareto frontier** of UGBW vs phase margin among spec-clean points (gain ≥ 40 dB,
PM ≥ 45° stability floor). Larger Cc trades UGBW for phase margin, so the frontier is the
classic Miller-compensation design curve — surfaced by `optimize_analog`. Nominal corner
(mos_tt) for a crisp curve; the sizing demos show the worst-corner machinery.

Run:  python3 spikes/analog-a1-miller-ota/optimize_miller.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from mandalathread.analog.flow import SpiceRunner  # noqa: E402
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec  # noqa: E402
from mandalathread.analog.optimize import optimize_analog  # noqa: E402

HERE = Path(__file__).resolve().parent
TEMPLATE = (HERE / "miller_ota.spice.tmpl").read_text()

PDK_ROOT = Path(os.environ.get("PDK_ROOT", str(Path.home() / ".ciel")))
NG = PDK_ROOT / "ihp-sg13g2" / "libs.tech" / "ngspice"
LIB = NG / "models" / "cornerMOSlv.lib"
OSDI = NG / "osdi"
OSDI_MODELS = ["psp103.osdi", "psp103_nqs.osdi", "r3_cmc.osdi", "mosvar.osdi"]

# Clean gate: usable DC gain + a stability floor. Objectives rank the survivors.
SPEC = AnalogSpec(
    name="miller_ota",
    metrics={
        "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
        "phase_margin": MetricSpec("phase_margin", Direction.MIN, limit=45.0, unit="deg"),
    },
)
OBJECTIVES = [("ugbw", "max"), ("phase_margin", "max")]
CC_SWEEP = [1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0]  # pF

_WORK = Path(tempfile.mkdtemp(prefix="miller-opt-"))


def run_fn(params: dict):
    cc = params.get("c_c", 1.0)
    netlist = (
        TEMPLATE.replace("@@LIB@@", str(LIB))
        .replace("@@CORNER@@", "mos_tt")
        .replace("@@CC@@", repr(cc))
    )
    path = _WORK / "miller.spice"
    path.write_text(netlist)
    result = SpiceRunner(path, spec=SPEC, pdk="ihp-sg13g2", analysis="ac").run(corner="mos_tt")
    result.provenance.config_snapshot = dict(params)
    return result


def main() -> int:
    missing = [m for m in OSDI_MODELS if not (OSDI / m).exists()]
    if missing or not LIB.exists():
        print(f"Missing OSDI models {missing} under {OSDI}; compile with OpenVAF first.",
              file=sys.stderr)
        return 2
    (_WORK / ".spiceinit").write_text(
        "\n".join(f"osdi {OSDI / m}" for m in OSDI_MODELS) + "\n"
    )
    try:
        res = optimize_analog(run_fn, {"c_c": 1.0}, {"c_c": CC_SWEEP}, objectives=OBJECTIVES)
    finally:
        for p in _WORK.glob("*"):
            p.unlink()
        _WORK.rmdir()
    print(json.dumps(res.to_dict(), indent=2))
    print("\nPareto frontier (UGBW vs phase margin), clean points only:", file=sys.stderr)
    for p in sorted(res.frontier, key=lambda q: q.params["c_c"]):
        print(
            f"  Cc={p.params['c_c']:>5} pF  UGBW={p.metrics['ugbw'] / 1e6:6.2f} MHz  "
            f"PM={p.metrics['phase_margin']:5.1f} deg  gain={p.metrics['gain_db']:.1f} dB",
            file=sys.stderr,
        )
    best = res.best
    if "ugbw" in best and "phase_margin" in best:
        print(
            f"best UGBW: Cc={best['ugbw'].params['c_c']} pF "
            f"({best['ugbw'].metrics['ugbw'] / 1e6:.1f} MHz); "
            f"best PM: Cc={best['phase_margin'].params['c_c']} pF "
            f"({best['phase_margin'].metrics['phase_margin']:.1f} deg)",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
