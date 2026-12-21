"""Mixed-signal LVS via Netgen — typed (A-track A3, D-011).

The mixed-signal half of the analog assist track: run **Netgen** LVS over a netlist that
mixes digital standard cells and analog macros, and ingest its report into a typed
:class:`LvsResult` — the same raw-text→typed-model discipline the rest of MandalaThread uses
(:mod:`mandalathread.ingest` for LibreLane metrics, :mod:`mandalathread.analog.ingest` for ngspice).

"Clean" here is the LVS oracle: the two netlists (layout-extracted vs schematic/source)
match uniquely. Netgen runs in the LibreLane Nix env (it ships there), so by default we wrap
the call in ``nix-shell`` from the LibreLane checkout — mirroring
:class:`mandalathread.flow.LibreLaneRunner`.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

# "Number of devices: 2                       |Number of devices: 2"
_COUNT_RE = re.compile(r"Number of (devices|nets):\s*(\d+)\s*\|Number of \1:\s*(\d+)")
# A per-net or per-device mismatch block header in the side-by-side report.
_NET_MISMATCH_RE = re.compile(r"^Net:\s")
_PROP_ERR_RE = re.compile(r"Property (errors|error)\b", re.IGNORECASE)


@dataclass
class LvsResult:
    """Typed view of one Netgen LVS comparison."""

    matched: bool
    cells: tuple[str, str] = ("", "")
    device_counts: tuple[Optional[int], Optional[int]] = (None, None)
    net_counts: tuple[Optional[int], Optional[int]] = (None, None)
    net_mismatches: int = 0
    device_mismatches: bool = False
    property_errors: bool = False
    verdict: str = ""  # the raw "Final result: ..." line
    raw: str = ""

    @property
    def clean(self) -> Optional[bool]:
        """LVS signoff: True iff the netlists match uniquely."""
        return self.matched

    def to_dict(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "cells": list(self.cells),
            "device_counts": list(self.device_counts),
            "net_counts": list(self.net_counts),
            "net_mismatches": self.net_mismatches,
            "device_mismatches": self.device_mismatches,
            "property_errors": self.property_errors,
            "verdict": self.verdict,
        }


def parse_netgen(text: str, cells: tuple[str, str] = ("", "")) -> LvsResult:
    """Parse a Netgen ``-batch lvs`` comparison report into a typed result."""
    devices: tuple[Optional[int], Optional[int]] = (None, None)
    nets: tuple[Optional[int], Optional[int]] = (None, None)
    for m in _COUNT_RE.finditer(text):
        kind, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        if kind == "devices":
            devices = (a, b)
        else:
            nets = (a, b)

    verdict = ""
    for line in text.splitlines():
        if line.startswith("Final result:"):
            verdict = line.strip()
            break

    # Netgen says "match uniquely" only on a true clean match; any "do not match"
    # (or the absence of a unique-match verdict) is a fail.
    matched = "match uniquely" in verdict.lower() if verdict else (
        "match uniquely" in text.lower() and "do not match" not in text.lower()
    )
    net_mismatches = sum(
        1 for ln in text.splitlines() if _NET_MISMATCH_RE.match(ln.strip())
    )
    return LvsResult(
        matched=matched,
        cells=cells,
        device_counts=devices,
        net_counts=nets,
        net_mismatches=0 if matched else net_mismatches,
        device_mismatches=(not matched) and "DEVICE mismatches" in text,
        property_errors=bool(_PROP_ERR_RE.search(text)) and "no property errors" not in text.lower(),
        verdict=verdict,
        raw=text,
    )


@dataclass
class NetgenLvsRunner:
    """Run Netgen LVS on two netlists and return a typed :class:`LvsResult`."""

    netlist1: Path
    cell1: str
    netlist2: Path
    cell2: str
    librelane_repo: Optional[Path] = None  # for nix-shell (Netgen lives there)
    use_nix: bool = True

    def __post_init__(self) -> None:
        self.netlist1 = Path(self.netlist1).expanduser().resolve()
        self.netlist2 = Path(self.netlist2).expanduser().resolve()
        if self.librelane_repo:
            self.librelane_repo = Path(self.librelane_repo).expanduser().resolve()

    def _command(self, logfile: str) -> list[str]:
        inner = [
            "netgen", "-batch", "lvs",
            f"{self.netlist1} {self.cell1}",
            f"{self.netlist2} {self.cell2}",
            "nosetup", logfile,
        ]
        if self.use_nix:
            if not self.librelane_repo:
                raise ValueError("use_nix=True requires librelane_repo")
            return ["nix-shell", "--run", shlex.join(inner)]
        return inner

    def run(self) -> LvsResult:
        with tempfile.NamedTemporaryFile("r", suffix=".lvs.log", delete=False) as fh:
            logpath = fh.name
        cwd = str(self.librelane_repo) if self.use_nix else None
        proc = subprocess.run(
            self._command(logpath), cwd=cwd, capture_output=True, text=True
        )
        try:
            report = Path(logpath).read_text()
        except OSError:
            report = ""
        # Netgen writes the comparison to the logfile; fall back to stdout if empty.
        text = report or (proc.stdout or "")
        Path(logpath).unlink(missing_ok=True)
        return parse_netgen(text, cells=(self.cell1, self.cell2))
