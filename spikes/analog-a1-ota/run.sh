#!/usr/bin/env bash
# A1 sizing demo — drive a behavioral OTA to a gain spec via the analog loop, live.
# Pulls ngspice ad-hoc from nixpkgs (the loop's SpiceRunner does this internally).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$here/size_ota.py"
