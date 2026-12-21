"""Headless SPICE flow runner (A-track A1, D-011).

The analog analogue of :class:`mandalathread.flow.LibreLaneRunner`: run a SPICE netlist
headlessly and return a typed :class:`AnalogResult`, never a string. ngspice is not in the
LibreLane nix env or on the host (see the A0 spike findings), so by default we pull it
ad-hoc from nixpkgs (``nix shell nixpkgs#ngspice``); set ``use_nix=False`` when ngspice is
already on PATH. Engines run elsewhere — MandalaThread orchestrates and interprets (spec §7).
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import ingest
from .models import AnalogProvenance, AnalogResult, AnalogSpec


@dataclass
class SpiceRunner:
    """Run one SPICE netlist (with an embedded ``.control``/``meas`` deck) -> typed result."""

    netlist_path: Path
    spec: Optional[AnalogSpec] = None
    pdk: Optional[str] = None
    analysis: Optional[str] = None  # informational: "ac" | "tran" | "dc" | "noise"
    use_nix: bool = True  # pull ngspice from nixpkgs ad-hoc (no host install / sudo)
    nix_pkg: str = "nixpkgs#ngspice"
    simulator: str = "ngspice"
    extra_args: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.netlist_path = Path(self.netlist_path).expanduser().resolve()

    def _command(self) -> list[str]:
        # -b: batch mode; the netlist's `.control` block drives the analysis + `meas`.
        inner = [self.simulator, "-b", str(self.netlist_path), *self.extra_args]
        if self.use_nix:
            return ["nix", "shell", self.nix_pkg, "--command", *inner]
        return inner

    def run(self, corner: Optional[str] = None) -> AnalogResult:
        """Run the sim and ingest stdout into a typed result (best-effort; never raises).

        ngspice runs with cwd set to the netlist's directory, so a ``.spiceinit`` placed
        beside the netlist (e.g. to ``osdi``-load IHP's PSP-103 MOS models) is picked up.
        """
        proc = subprocess.run(
            self._command(),
            capture_output=True,
            text=True,
            cwd=str(self.netlist_path.parent),
        )
        prov = AnalogProvenance(
            pdk=self.pdk,
            simulator=self.simulator,
            corner=corner,
            analysis=self.analysis,
            netlist=str(self.netlist_path),
        )
        result = ingest.parse_ngspice(proc.stdout, spec=self.spec, provenance=prov)
        return result
