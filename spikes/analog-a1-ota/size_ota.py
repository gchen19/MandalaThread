#!/usr/bin/env python3
"""A1 sizing demo — drive a behavioral OTA to a gain spec via the analog loop, live.

Ties the three A1 pieces together against *real* ngspice: a templated netlist →
`SpiceRunner` → typed `AnalogResult` → `size_analog` closed loop with the
`boost_input_pair_gain` recipe. The device is behavioural (see the .tmpl header), so
this proves the *loop*; a real IHP-transistor Miller OTA (PSP-103/OSDI) is the next step.

Run:  python3 spikes/analog-a1-ota/size_ota.py   (pulls ngspice via nix)
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

# Make the package importable when run directly from the repo.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from mandalathread.analog.flow import SpiceRunner  # noqa: E402
from mandalathread.analog.loop import size_analog  # noqa: E402
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec  # noqa: E402

HERE = Path(__file__).resolve().parent
TEMPLATE = (HERE / "ota_behavioral.spice.tmpl").read_text()

# Behavioural mapping: input-pair width -> transconductance (gain = Gm * 100k).
GM0 = 3e-4

SPEC = AnalogSpec(
    name="ota_gain",
    metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB")},
)


def run_fn(params: dict) -> "object":
    """params -> a live ngspice sim -> typed AnalogResult (the loop's run_fn)."""
    w = params.get("w_input", 1.0)
    gm = GM0 * w
    netlist = TEMPLATE.replace("@@GM@@", repr(gm))
    with tempfile.NamedTemporaryFile(
        "w", suffix=".spice", dir=HERE, delete=False
    ) as fh:
        fh.write(netlist)
        path = Path(fh.name)
    try:
        result = SpiceRunner(path, spec=SPEC, pdk="ihp-sg13g2", analysis="ac").run(
            corner="tt"
        )
    finally:
        path.unlink(missing_ok=True)
    # Record the knob so `boost_input_pair_gain` can scale it next iteration.
    result.provenance.config_snapshot = dict(params)
    return result


def main() -> int:
    run = size_analog(run_fn, {"w_input": 1.0}, budget=8)
    print(json.dumps(run.to_dict(), indent=2))
    print(
        f"\nconverged={run.converged} "
        f"in {len(run.steps)} step(s); "
        f"final w_input="
        f"{run.final_result.provenance.config_snapshot.get('w_input') if run.final_result else '?'}",
        file=sys.stderr,
    )
    return 0 if run.converged else 1


if __name__ == "__main__":
    raise SystemExit(main())
