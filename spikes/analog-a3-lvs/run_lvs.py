#!/usr/bin/env python3
"""A3 mixed-signal LVS demo — typed Netgen LVS over a digital+analog netlist, live.

Runs Netgen LVS twice on a mixed-signal block (a digital buffer + an analog OTA macro):
  1. the netlist against itself          -> clean (matches uniquely),
  2. the netlist against a bugged copy   -> mismatch (OTA mirror mis-wired).
Both reports are ingested into a typed `LvsResult` — the LVS signoff oracle for the analog
assist track. Netgen ships in the LibreLane Nix env, so this needs the LibreLane checkout.

Run:  python3 spikes/analog-a3-lvs/run_lvs.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from mandalathread.analog.lvs import NetgenLvsRunner  # noqa: E402

HERE = Path(__file__).resolve().parent
LIBRELANE = Path(os.environ.get("LIBRELANE_REPO", str(Path.home() / "librelane")))
GOOD = HERE / "mixed_signal.spice"
BUG = HERE / "mixed_signal_bug.spice"
TOP = "msblock"

# A distinct copy of the schematic stands in for the (correct) layout extraction —
# Netgen short-circuits when both inputs are literally the same file path.
_LAYOUT = Path(tempfile.mkdtemp(prefix="a3-lvs-")) / "mixed_signal_layout.spice"
_LAYOUT.write_text(GOOD.read_text())


def _lvs(net2: Path, label: str) -> dict:
    res = NetgenLvsRunner(GOOD, TOP, net2, TOP, librelane_repo=LIBRELANE).run()
    print(f"--- {label}: clean={res.clean} ({res.verdict or 'no verdict'}) ---", file=sys.stderr)
    return {"case": label, **res.to_dict()}


def main() -> int:
    if not LIBRELANE.exists():
        print(f"LibreLane checkout not found at {LIBRELANE} (set LIBRELANE_REPO)", file=sys.stderr)
        return 2
    try:
        out = {
            "clean_case": _lvs(_LAYOUT, "schematic vs (correct) layout"),
            "bug_case": _lvs(BUG, "schematic vs bugged extraction"),
        }
    finally:
        _LAYOUT.unlink(missing_ok=True)
        _LAYOUT.parent.rmdir()
    print(json.dumps(out, indent=2))
    ok = out["clean_case"]["matched"] is True and out["bug_case"]["matched"] is False
    print(f"\nLVS oracle behaves correctly: {ok}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
