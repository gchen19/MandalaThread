#!/usr/bin/env bash
# A3 mixed-signal LVS demo — typed Netgen LVS over a digital+analog netlist.
# Netgen ships in the LibreLane Nix env; set LIBRELANE_REPO if not ~/librelane.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$here/run_lvs.py"
