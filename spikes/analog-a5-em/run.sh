#!/usr/bin/env bash
# A5 / RF-EM spike — run one openEMS FDTD microstrip solve and ingest it as a typed RFResult.
# openEMS + Octave are pulled ad-hoc from nixpkgs by EmRunner (absent from host / LL env).
# The openEMS + CSXCAD Octave interfaces ship in separate store paths; resolve both and pass
# them to Octave via OPENEMS_MPATH (EmRunner forwards the environment to the solve).
set -euo pipefail
cd "$(dirname "$0")/../.."
source .venv/bin/activate 2>/dev/null || true

OE="$(nix eval --raw nixpkgs#openems)"
CX="$(nix eval --raw nixpkgs#csxcad)"
export OPENEMS_MPATH="$OE/share/openEMS/matlab:$CX/share/CSXCAD/matlab"

PYTHONPATH="src:${PYTHONPATH:-}" python3 spikes/analog-a5-em/run_em.py
