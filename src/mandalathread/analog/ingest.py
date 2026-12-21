"""Ingest SPICE simulator output into a typed :class:`AnalogResult` (A-track A1, D-011).

The promoted, hardened form of the A0 spike parser (``spikes/analog-a0/parse_measure.py``):
parse ngspice ``meas``/``print`` output -> typed measurements -> :class:`AnalogResult`,
the same raw-text->typed-model contract :mod:`mandalathread.ingest` enforces for LibreLane.

Kept engine-specific and small; a Xyce variant would add its own parser here.
"""

from __future__ import annotations

import re
from typing import Optional

from .models import AnalogMeasurement, AnalogProvenance, AnalogResult, AnalogSpec

# ngspice prints measurement results as ``name = value`` (from both `meas` and `print`),
# e.g. ``f_3db               =  9.976272e+02`` or ``gain_dc_db = -4.34295e-06``.
_MEAS_RE = re.compile(
    r"^\s*([a-z_][a-z0-9_]*)\s*=\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*$"
)

# ngspice emits a measurement as "failed" when a `when`/`find` target isn't found.
_FAILED_RE = re.compile(r"^\s*([a-z_][a-z0-9_]*)\s*=\s*failed", re.IGNORECASE)


def parse_measurements(
    text: str, units: Optional[dict[str, str]] = None
) -> dict[str, AnalogMeasurement]:
    """Extract every ``name = value`` measurement from simulator stdout.

    Later occurrences win (ngspice often echoes a value twice — once from ``meas``,
    once from ``print``); a ``= failed`` line drops that measurement so it reads as
    missing (and therefore fails its spec) rather than as a bogus number.
    """
    units = units or {}
    found: dict[str, AnalogMeasurement] = {}
    for line in text.splitlines():
        fail = _FAILED_RE.match(line)
        if fail:
            found.pop(fail.group(1), None)
            continue
        m = _MEAS_RE.match(line)
        if m:
            name, val = m.group(1), float(m.group(2))
            found[name] = AnalogMeasurement(name, val, units.get(name, ""))
    return found


def parse_ngspice(
    text: str,
    spec: Optional[AnalogSpec] = None,
    units: Optional[dict[str, str]] = None,
    provenance: Optional[AnalogProvenance] = None,
) -> AnalogResult:
    """Parse ngspice stdout into a typed :class:`AnalogResult`.

    ``units`` defaults to the spec's per-metric units when a spec is given, so a result
    is self-describing without restating units.
    """
    if units is None and spec is not None:
        units = {k: ms.unit for k, ms in spec.metrics.items() if ms.unit}
    prov = provenance or AnalogProvenance(simulator="ngspice")
    return AnalogResult(
        measurements=parse_measurements(text, units),
        spec=spec,
        provenance=prov,
        raw=text,
    )
