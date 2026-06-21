#!/usr/bin/env bash
# A1 two-stage Miller OTA — compensate phase margin across corners via the analog loop.
# Prereq: OSDI models compiled (spikes/analog-a1-mos-ota/README.md); ngspice via nix.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$here/size_miller.py"
