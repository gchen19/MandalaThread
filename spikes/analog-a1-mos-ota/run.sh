#!/usr/bin/env bash
# A1 real-MOS demo — size an IHP PSP-103 5T OTA across corners via the analog loop.
# Prereq: OpenVAF-compiled OSDI models (see size_ota_mos.py header); ngspice via nix.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$here/size_ota_mos.py"
