#!/usr/bin/env python3
"""Arc 4 / A0 spike — ingest ngspice `meas` output into a typed result.

This is the A0 proof that MandalaThread's *structured-data discipline* (raw tool text
-> typed model -> JSON, the same shape as `mandalathread.ingest` for LibreLane) carries
over to the analog SPICE flow. It is intentionally self-contained (stdlib only) and
lives under `spikes/` — when D-011 is ratified, the A1 build promotes this parser
into `src/mandalathread/analog/` with the real typed `models` and a proper `flow` runner.

Reads ngspice stdout on stdin, extracts `meas` results (lines like
``f_3db = 1.00e+03``), and emits a typed `AnalogResult` as JSON, with a pass/fail
check against an expected spec (what "clean" means for an analog run).
"""

from __future__ import annotations

import dataclasses
import json
import re
import sys
from typing import Optional

# ngspice prints measurement results as e.g.:
#   gain_dc_db          =  0.000000e+00
#   f_3db               =  1.000462e+03
_MEAS_RE = re.compile(
    r"^\s*([a-z_][a-z0-9_]*)\s*=\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*$"
)


@dataclasses.dataclass(frozen=True)
class Measurement:
    """One scalar measurement extracted from a SPICE analysis."""

    name: str
    value: float
    unit: str = ""


@dataclasses.dataclass
class AnalogResult:
    """Typed view of one analog run — the analog analogue of RunMetrics."""

    analysis: str
    measurements: dict[str, Measurement]
    expected: dict[str, float] = dataclasses.field(default_factory=dict)
    tol_pct: float = 5.0
    checks: dict[str, bool] = dataclasses.field(default_factory=dict)

    @property
    def clean(self) -> Optional[bool]:
        """True iff every expected measurement is within tolerance (None if none set)."""
        if not self.checks:
            return None
        return all(self.checks.values())

    def to_json(self) -> str:
        out = {
            "analysis": self.analysis,
            "measurements": {
                k: {"value": m.value, "unit": m.unit}
                for k, m in self.measurements.items()
            },
            "expected": self.expected,
            "tol_pct": self.tol_pct,
            "checks": self.checks,
            "clean": self.clean,
        }
        return json.dumps(out, indent=2)


# Units we know about for this spike's measurements (best-effort labelling).
_UNITS = {"f_3db": "Hz", "gain_dc_db": "dB", "gain_at_fc": "dB"}


def parse(text: str) -> dict[str, Measurement]:
    found: dict[str, Measurement] = {}
    for line in text.splitlines():
        m = _MEAS_RE.match(line)
        if m:
            name, val = m.group(1), float(m.group(2))
            found[name] = Measurement(name, val, _UNITS.get(name, ""))
    return found


def main() -> int:
    text = sys.stdin.read()
    measurements = parse(text)

    # Expected spec for the RC low-pass (fc = 1 kHz, DC gain = 0 dB, -3 dB at fc).
    expected = {"f_3db": 1000.0, "gain_dc_db": 0.0, "gain_at_fc": -3.0}
    tol_pct = 5.0
    checks: dict[str, bool] = {}
    for name, exp in expected.items():
        if name not in measurements:
            checks[name] = False
            continue
        got = measurements[name].value
        # dB targets near zero -> use an absolute 0.5 dB band; Hz -> relative tol.
        if _UNITS.get(name) == "dB":
            checks[name] = abs(got - exp) <= 0.5
        else:
            checks[name] = abs(got - exp) <= abs(exp) * tol_pct / 100.0

    result = AnalogResult(
        analysis="ac",
        measurements=measurements,
        expected=expected,
        tol_pct=tol_pct,
        checks=checks,
    )
    print(result.to_json())
    if not measurements:
        print("ERROR: no ngspice measurements found on stdin", file=sys.stderr)
        return 2
    return 0 if result.clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
