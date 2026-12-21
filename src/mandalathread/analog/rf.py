"""RF / EM assist — typed S-parameters + figures of merit (A-track A5, D-011).

The frequency-domain analogue of :mod:`mandalathread.analog.ingest`/:mod:`~.flow`: ingest an
**EM field solve** (openEMS) — emitted as a **Touchstone** ``.sNp`` file — into a typed
:class:`Network`, derive RF figures of merit (insertion / return loss; inductance / Q /
self-resonant frequency for a one-port passive), and sign them off through the **same**
:class:`~mandalathread.analog.models.AnalogSpec` oracle the analog sizing loop already uses.

Boundary (D-011): **research-only, sandboxed, best-effort.** This is an opt-in RF *assist* —
MandalaThread never auto-synthesises or auto-closes RF. An EM result is believed only after it is
ingested here and checked against a written spec; one geometry passing is not a general
guarantee (carry the D-010 ``validated_pdks`` honesty).

The Touchstone parser and the FoM math are **dependency-free** (stdlib ``math``/``cmath``), so
they are CI-locked tool-free exactly like :mod:`~.ingest` (ngspice-free) and :mod:`~.lvs`
(Netgen-free). scikit-rf / openEMS are only needed to *produce* a Touchstone file, not to read
one. The live EM run lives in ``spikes/analog-a5-em/`` (:class:`EmRunner`).
"""

from __future__ import annotations

import cmath
import math
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import ingest
from .models import (
    AnalogMeasurement,
    AnalogProvenance,
    AnalogResult,
    AnalogSpec,
)

# Touchstone frequency-unit multipliers -> Hz.
_FREQ_UNITS = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}


@dataclass
class Network:
    """Typed view of an N-port S-parameter set (one Touchstone file).

    ``s[k]`` is the S-matrix at ``freqs[k]`` as a row-major list of lists of complex
    numbers (``s[k][i][j]`` = S(i+1, j+1)). Ports are 1-indexed in the accessor methods to
    match Touchstone / schematic convention.
    """

    freqs: list[float]  # Hz, ascending
    s: list[list[list[complex]]]  # per-frequency S-matrix
    z0: float = 50.0  # reference impedance (ohms)
    ports: int = 0
    raw: str = ""

    def __post_init__(self) -> None:
        if not self.ports and self.s:
            self.ports = len(self.s[0])

    # -- frequency selection -------------------------------------------------
    def nearest_index(self, freq_hz: float) -> int:
        """Index of the sampled frequency closest to ``freq_hz``."""
        return min(range(len(self.freqs)), key=lambda k: abs(self.freqs[k] - freq_hz))

    # -- scalar S-parameters -------------------------------------------------
    def s_param(self, i: int, j: int, freq_hz: Optional[float] = None) -> complex:
        """Complex S(i, j) (1-indexed) at the nearest sampled frequency."""
        k = self.nearest_index(freq_hz) if freq_hz is not None else 0
        return self.s[k][i - 1][j - 1]

    def s_db(self, i: int, j: int, freq_hz: Optional[float] = None) -> float:
        """S(i, j) in dB (``-inf`` for a true zero) at the nearest frequency."""
        mag = abs(self.s_param(i, j, freq_hz))
        return 20.0 * math.log10(mag) if mag > 0 else float("-inf")

    # -- one-port passive figures of merit -----------------------------------
    def input_impedance(self, freq_hz: Optional[float] = None) -> complex:
        """Z_in seen at port 1, from S11: ``Z0 * (1 + S11) / (1 - S11)``."""
        s11 = self.s_param(1, 1, freq_hz)
        return self.z0 * (1.0 + s11) / (1.0 - s11)

    def inductance(self, freq_hz: float) -> float:
        """Effective series inductance (H) from Im(Z_in): ``Im(Z) / (2*pi*f)``."""
        return self.input_impedance(freq_hz).imag / (2.0 * math.pi * freq_hz)

    def quality_factor(self, freq_hz: float) -> float:
        """Inductor Q at ``freq_hz``: ``Im(Z_in) / Re(Z_in)``."""
        z = self.input_impedance(freq_hz)
        return z.imag / z.real if z.real else float("inf")

    def self_resonant_freq(self) -> Optional[float]:
        """Lowest frequency where Im(Z_in) crosses + -> - (inductive -> capacitive).

        Linearly interpolated between the bracketing samples; ``None`` if no such
        crossing is sampled (the passive stays inductive over the swept band).
        """
        prev_x: Optional[float] = None
        for k in range(len(self.freqs)):
            x = (self.z0 * (1 + self.s[k][0][0]) / (1 - self.s[k][0][0])).imag
            if prev_x is not None and prev_x > 0 >= x:
                f0, f1 = self.freqs[k - 1], self.freqs[k]
                return f0 + (f1 - f0) * prev_x / (prev_x - x)  # zero-crossing
            prev_x = x
        return None


def _parse_option_line(line: str) -> tuple[float, str, float]:
    """Parse a Touchstone ``#`` option line -> (freq_mult_to_hz, format, z0)."""
    toks = line[1:].split()
    freq_mult, fmt, z0 = 1e9, "ma", 50.0  # Touchstone defaults: GHz S MA R 50
    i = 0
    while i < len(toks):
        t = toks[i].lower()
        if t in _FREQ_UNITS:
            freq_mult = _FREQ_UNITS[t]
        elif t in ("ma", "db", "ri"):
            fmt = t
        elif t in ("s", "y", "z", "g", "h"):
            pass  # parameter type; we model S-parameters
        elif t == "r" and i + 1 < len(toks):
            z0 = float(toks[i + 1])
            i += 1
        i += 1
    return freq_mult, fmt, z0


def _to_complex(a: float, b: float, fmt: str) -> complex:
    """Convert a Touchstone (a, b) value pair to a complex number per ``fmt``."""
    if fmt == "ri":
        return complex(a, b)
    if fmt == "db":
        a = 10.0 ** (a / 20.0)  # dB magnitude -> linear
    return cmath.rect(a, math.radians(b))  # ma (or db, now linear): magnitude / angle°


def parse_touchstone(source: Any, ports: Optional[int] = None) -> Network:
    """Parse Touchstone (``.sNp``) text or a file path into a typed :class:`Network`.

    Supports 1- and 2-port files in DB / MA / RI format with any frequency unit. The
    port count is taken from the ``.sNp`` suffix when ``source`` is a path, else from
    ``ports`` or inferred from the data row width.
    """
    # A Path, or a short newline-free str that names an existing file, is read as a path;
    # anything else is treated as raw Touchstone text (a multi-line literal can't be a path).
    looks_like_path = isinstance(source, Path) or (
        isinstance(source, str) and "\n" not in source and len(source) < 4096
    )
    if looks_like_path and Path(str(source)).expanduser().exists():
        path = Path(str(source)).expanduser()
        text = path.read_text()
        if ports is None and len(path.suffix) >= 4 and path.suffix[2:-1].isdigit():
            ports = int(path.suffix[2:-1])  # ".s2p" -> 2
    else:
        text = str(source)

    freq_mult, fmt, z0 = 1e9, "ma", 50.0
    nums: list[float] = []
    for raw_line in text.splitlines():
        line = raw_line.split("!", 1)[0].strip()  # strip inline / full comments
        if not line:
            continue
        if line.startswith("#"):
            freq_mult, fmt, z0 = _parse_option_line(line)
            continue
        nums.extend(float(tok) for tok in line.split())

    if ports is None:
        ports = _infer_ports(nums)
    stride = 1 + 2 * ports * ports

    freqs: list[float] = []
    s: list[list[list[complex]]] = []
    for off in range(0, len(nums) - stride + 1, stride):
        row = nums[off : off + stride]
        freqs.append(row[0] * freq_mult)
        vals = row[1:]
        mat = [
            [_to_complex(vals[2 * (i * ports + j)], vals[2 * (i * ports + j) + 1], fmt)
             for j in range(ports)]
            for i in range(ports)
        ]
        # Touchstone 2-port lists S11 S21 S12 S22 — i.e. transposed vs row-major; undo it.
        if ports == 2:
            mat = [[mat[0][0], mat[1][0]], [mat[0][1], mat[1][1]]]
        s.append(mat)
    return Network(freqs=freqs, s=s, z0=z0, ports=ports, raw=text)


def _infer_ports(nums: list[float]) -> int:
    """Infer the port count from a flat value stream when no ``.sNp`` suffix is given.

    A Touchstone record is ``freq`` + ``2*N*N`` values, so the value count must divide by
    ``stride = 1 + 2N²`` and the frequency column (every ``stride``-th value) must be
    strictly ascending. The smallest N meeting both wins — the monotonic-frequency test
    reliably tells a 1-port from a 2-port (an S-parameter never out-rises a frequency axis).
    """
    for n in (1, 2, 3, 4):
        stride = 1 + 2 * n * n
        if not nums or len(nums) % stride:
            continue
        freqs = nums[0::stride]
        if freqs[0] >= 0 and all(a < b for a, b in zip(freqs, freqs[1:])):
            return n
    return 2


# ---------------------------------------------------------------------------
# Typed RF result — reuses the AnalogSpec oracle (clean / checks / failures).
# ---------------------------------------------------------------------------

@dataclass
class RFResult:
    """Typed RF run: a :class:`Network` + derived scalar measurements + spec signoff.

    The derived ``measurements`` are :class:`AnalogMeasurement`\\ s so an RF spec ("S21 >=
    -1 dB", "q >= 8", "l_nh in [0.4, 0.6]") signs off through the very same
    :class:`AnalogSpec`/:class:`~mandalathread.analog.models.MetricSpec` oracle as the analog
    sizing loop — one signoff contract for time- and frequency-domain alike.
    """

    network: Network
    measurements: dict[str, AnalogMeasurement] = field(default_factory=dict)
    spec: Optional[AnalogSpec] = None
    provenance: AnalogProvenance = field(default_factory=AnalogProvenance)

    @property
    def checks(self) -> dict[str, bool]:
        return self.spec.evaluate(self.measurements) if self.spec else {}

    @property
    def clean(self) -> Optional[bool]:
        c = self.checks
        return all(c.values()) if c else None

    @property
    def failures(self) -> list[str]:
        return [k for k, ok in self.checks.items() if not ok]

    def to_dict(self) -> dict[str, Any]:
        return {
            "measurements": {
                k: {"value": m.value, "unit": m.unit}
                for k, m in self.measurements.items()
            },
            "ports": self.network.ports,
            "z0": self.network.z0,
            "freq_hz": [self.network.freqs[0], self.network.freqs[-1]]
            if self.network.freqs
            else [],
            "n_freqs": len(self.network.freqs),
            "spec": self.spec.name if self.spec else None,
            "provenance": {
                "pdk": self.provenance.pdk,
                "simulator": self.provenance.simulator,
                "analysis": self.provenance.analysis,
                "netlist": self.provenance.netlist,
            },
            "checks": self.checks,
            "clean": self.clean,
        }


def two_port_metrics(
    net: Network, at_hz: float, units: Optional[dict[str, str]] = None
) -> dict[str, AnalogMeasurement]:
    """Insertion/return-loss FoMs for a 2-port at one frequency (a line / match block)."""
    units = units or {}
    return {
        "s21_db": AnalogMeasurement("s21_db", net.s_db(2, 1, at_hz), units.get("s21_db", "dB")),
        "s11_db": AnalogMeasurement("s11_db", net.s_db(1, 1, at_hz), units.get("s11_db", "dB")),
    }


def inductor_metrics(
    net: Network, at_hz: float, units: Optional[dict[str, str]] = None
) -> dict[str, AnalogMeasurement]:
    """One-port inductor FoMs (L in nH, Q, SRF in Hz) at one frequency."""
    units = units or {}
    srf = net.self_resonant_freq()
    meas = {
        "l_nh": AnalogMeasurement("l_nh", net.inductance(at_hz) * 1e9, units.get("l_nh", "nH")),
        "q": AnalogMeasurement("q", net.quality_factor(at_hz), units.get("q", "")),
    }
    if srf is not None:
        meas["srf_hz"] = AnalogMeasurement("srf_hz", srf, units.get("srf_hz", "Hz"))
    return meas


def ingest_touchstone(
    source: Any,
    at_hz: float,
    spec: Optional[AnalogSpec] = None,
    kind: str = "auto",
    provenance: Optional[AnalogProvenance] = None,
) -> RFResult:
    """Touchstone file/text -> typed :class:`RFResult` with derived FoMs at ``at_hz``.

    ``kind`` selects the FoM set: ``"twoport"`` (S21/S11), ``"inductor"`` (L/Q/SRF), or
    ``"auto"`` (by port count). Units default to the spec's per-metric units.
    """
    net = parse_touchstone(source)
    units = (
        {k: ms.unit for k, ms in spec.metrics.items() if ms.unit} if spec else None
    )
    if kind == "auto":
        kind = "inductor" if net.ports == 1 else "twoport"
    if kind == "inductor":
        meas = inductor_metrics(net, at_hz, units)
    else:
        meas = two_port_metrics(net, at_hz, units)
    prov = provenance or AnalogProvenance(simulator="openems", analysis="em")
    return RFResult(network=net, measurements=meas, spec=spec, provenance=prov)


# ---------------------------------------------------------------------------
# Sandboxed EM runner — drive one openEMS field solve -> Touchstone -> typed.
# ---------------------------------------------------------------------------

@dataclass
class EmRunner:
    """Run one **openEMS** FDTD solve headlessly and ingest its Touchstone -> RFResult.

    The analog/EM analogue of :class:`mandalathread.analog.flow.SpiceRunner`: a parametric
    geometry *script* writes a Touchstone file; we run it and ingest the result. Kept
    **driver-agnostic** — the nixpkgs ``openems`` package ships the FDTD engine plus its
    **Octave** interface (``AddMSLPort``/``calcPort``), not Python bindings, so the spike
    drives it with ``octave``; ``driver``/``nix_pkgs``/``env`` make any interface usable.
    openEMS is pulled ad-hoc from nixpkgs (like ngspice — absent from the host / LL env).

    **Sandboxed / best-effort (D-011)** — the result is believed only via :attr:`RFResult`
    spec signoff, never auto-trusted.
    """

    script_path: Path
    touchstone_out: Path
    at_hz: float
    spec: Optional[AnalogSpec] = None
    kind: str = "auto"
    pdk: Optional[str] = None
    use_nix: bool = True  # pull openEMS from nixpkgs ad-hoc (absent from host / LL env)
    nix_pkgs: list[str] = field(default_factory=lambda: ["nixpkgs#openems"])
    driver: list[str] = field(default_factory=lambda: ["python3"])
    env: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.script_path = Path(self.script_path).expanduser().resolve()
        self.touchstone_out = Path(self.touchstone_out).expanduser().resolve()

    def _command(self) -> list[str]:
        inner = [*self.driver, str(self.script_path)]
        if self.use_nix:
            return ["nix", "shell", *self.nix_pkgs, "--command", *inner]
        return inner

    def run(self, timeout: Optional[float] = None) -> RFResult:
        """Run the EM solve and ingest the emitted Touchstone (best-effort; never raises)."""
        subprocess.run(
            self._command(),
            capture_output=True,
            text=True,
            cwd=str(self.script_path.parent),
            env={**os.environ, **self.env},
            timeout=timeout,
        )
        prov = AnalogProvenance(
            pdk=self.pdk,
            simulator="openems",
            analysis="em",
            netlist=str(self.script_path),
        )
        return ingest_touchstone(
            self.touchstone_out,
            self.at_hz,
            spec=self.spec,
            kind=self.kind,
            provenance=prov,
        )
