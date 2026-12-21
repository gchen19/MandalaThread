#!/usr/bin/env bash
# Arc 4 / A0 spike runner — headless ngspice -> typed result.
#
# ngspice is not in the LibreLane nix env or on the host; we pull it ad-hoc from
# nixpkgs (no sudo, reproducible-ish via the pinned nixpkgs registry). See README.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# -b: batch; the .control block drives the analysis + meas; stdout is piped to the
# typed-ingest parser, exactly mirroring how `mandalathread.flow` captures LibreLane.
nix shell nixpkgs#ngspice --command ngspice -b "$here/rc_lowpass.spice" \
  | python3 "$here/parse_measure.py"
