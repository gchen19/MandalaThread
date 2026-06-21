#!/usr/bin/env bash
# A1 real-device demo — size an IHP SiGe HBT CE amp across corners via the analog loop.
# Needs the IHP PDK installed under $PDK_ROOT (default ~/.ciel); pulls ngspice via nix.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$here/size_hbt.py"
