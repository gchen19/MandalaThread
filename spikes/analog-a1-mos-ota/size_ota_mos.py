#!/usr/bin/env python3
"""A1 real-MOS demo — size an IHP PSP-103 5T OTA across corners, live.

The MOS counterpart to the HBT demo, unblocked by provisioning **OpenVAF**: IHP's MOS is
PSP-103 (Verilog-A), compiled to `.osdi` with OpenVAF and loaded into ngspice via a
`.spiceinit`. Every sim is a live ngspice run of a real `sg13_lv_nmos`/`pmos` 5T OTA; the
sizing loop lengthens the devices (`l_dev`) until the gain spec is met across mos_ss/tt/ff.

Prereq (one-time): compile the OSDI models —
  cd $PDK_ROOT/ihp-sg13g2/libs.tech/verilog-a && PATH=~/.local/bin:$PATH ./openvaf-compile-va.sh

Run:  python3 spikes/analog-a1-mos-ota/size_ota_mos.py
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
TEMPLATE = (HERE / "ota_5t.spice.tmpl").read_text()

PDK_ROOT = Path(os.environ.get("PDK_ROOT", str(Path.home() / ".ciel")))
NG = PDK_ROOT / "ihp-sg13g2" / "libs.tech" / "ngspice"
LIB = NG / "models" / "cornerMOSlv.lib"
OSDI = NG / "osdi"
OSDI_MODELS = ["psp103.osdi", "psp103_nqs.osdi", "r3_cmc.osdi", "mosvar.osdi"]

CORNERS = ["mos_ss", "mos_tt", "mos_ff"]  # slow / typical / fast
SPEC = AnalogSpec(
    name="mos_ota_gain",
    metrics={"gain_db": MetricSpec("gain_db", Direction.MIN, limit=28.0, unit="dB")},
)

# A workdir holding the OSDI-loading .spiceinit; ngspice runs with cwd here (SpiceRunner
# runs from the netlist's dir), so the models load at startup.
_WORK = Path(tempfile.mkdtemp(prefix="mos-ota-"))


def _write_spiceinit() -> None:
    lines = [f"osdi {OSDI / m}" for m in OSDI_MODELS]
    (_WORK / ".spiceinit").write_text("\n".join(lines) + "\n")


def per_corner(params: dict, corner: str):
    ldev = params.get("l_dev", 0.5)
    netlist = (
        TEMPLATE.replace("@@LIB@@", str(LIB))
        .replace("@@CORNER@@", corner)
        .replace("@@LDEV@@", repr(ldev))
    )
    path = _WORK / f"ota_{corner}.spice"
    path.write_text(netlist)
    result = SpiceRunner(path, spec=SPEC, pdk="ihp-sg13g2", analysis="ac").run(corner=corner)
    result.provenance.config_snapshot = dict(params)
    return result


def main() -> int:
    missing = [m for m in OSDI_MODELS if not (OSDI / m).exists()]
    if missing or not LIB.exists():
        print(
            f"Missing OSDI models {missing} under {OSDI}.\n"
            "Compile them first with OpenVAF:\n"
            f"  cd {NG.parent}/verilog-a && PATH=~/.local/bin:$PATH ./openvaf-compile-va.sh",
            file=sys.stderr,
        )
        return 2
    _write_spiceinit()
    try:
        run_fn = make_corner_run_fn(per_corner, CORNERS)
        run = size_analog(run_fn, {"l_dev": 0.5}, budget=8)
    finally:
        for p in _WORK.glob("*"):
            p.unlink()
        _WORK.rmdir()
    print(json.dumps(run.to_dict(), indent=2))
    fr = run.final_result
    print(
        f"\nconverged={run.converged} in {len(run.steps)} step(s); "
        f"final l_dev={fr.provenance.config_snapshot.get('l_dev') if fr else '?'} um; "
        f"worst-corner gain={fr.measurements.get('gain_db').value if fr else '?'} dB "
        f"(spec >= 28 dB across {', '.join(CORNERS)})",
        file=sys.stderr,
    )
    return 0 if run.converged else 1


if __name__ == "__main__":
    raise SystemExit(main())
