#!/usr/bin/env python3
"""A5 / RF-EM spike (D-011) — drive one openEMS solve and ingest it as a typed RFResult.

Runs the openEMS FDTD microstrip solve (``msl_ihp.m`` via Octave, the interface the nixpkgs
``openems`` package ships) through :class:`mandalathread.analog.rf.EmRunner`, then signs the
result off against a written RF spec — the EM analogue of how ``spikes/analog-a3-lvs`` drives
Netgen through ``NetgenLvsRunner``. Sandboxed / best-effort per D-011: the EM number is
believed only via the typed spec signoff, never auto-trusted.

    bash spikes/analog-a5-em/run.sh    # pulls openEMS + Octave from nixpkgs ad-hoc
"""

from __future__ import annotations

import json
from pathlib import Path

from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec
from mandalathread.analog.rf import EmRunner, ingest_touchstone

HERE = Path(__file__).resolve().parent

# A matched-line spec at 10 GHz: low insertion loss, decent return loss.
SPEC = AnalogSpec("ihp_msl_10g", {
    "s21_db": MetricSpec("s21_db", Direction.MIN, limit=-2.0, unit="dB"),
    "s11_db": MetricSpec("s11_db", Direction.MAX, limit=-10.0, unit="dB"),
})


def main() -> None:
    runner = EmRunner(
        script_path=HERE / "msl_ihp.m",
        touchstone_out=HERE / "result.s2p",
        at_hz=10e9,
        spec=SPEC,
        kind="twoport",
        pdk="ihp-sg13g2",
        nix_pkgs=["nixpkgs#openems", "nixpkgs#octave"],
        driver=["octave", "--no-window-system", "--norc", "--quiet"],
    )
    print("Running openEMS FDTD solve (this takes a few minutes)…")
    res = runner.run(timeout=3600)

    if not res.network.freqs:
        print("No Touchstone produced — see the EM-readiness finding in README.md.")
        return

    print(f"Ingested {len(res.network.freqs)} freqs, "
          f"{res.network.freqs[0]/1e9:.1f}–{res.network.freqs[-1]/1e9:.1f} GHz, "
          f"Z0={res.network.z0:g} ohm")
    for k, m in res.measurements.items():
        print(f"  {k:8s} = {m.value:+.3f} {m.unit}")
    print(f"  clean (spec {SPEC.name}): {res.clean}  failures={res.failures}")

    (HERE / "result.json").write_text(json.dumps(res.to_dict(), indent=2) + "\n")
    print(f"Wrote {HERE / 'result.json'}")


if __name__ == "__main__":
    main()
