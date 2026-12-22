"""S-parameters and RF figures of merit, checked against a written spec.

An EM solver such as openEMS writes a Touchstone ``.sNp`` file. This module reads it
into a :class:`Network`, derives insertion and return loss, or inductance, Q and
self-resonance for a one-port, and checks them with the same
:class:`~mandalathread.analog.models.AnalogSpec` the other analog modules use.

A figure is only as good as the solve behind it: :class:`EmRunner` accepts a file only
if the solver succeeded and wrote it in this run, and a frequency outside the sweep is
an error. Reading a file needs neither openEMS nor scikit-rf.
"""

from __future__ import annotations

import cmath
import math
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..evidence import clip
from .models import AnalogMeasurement, AnalogProvenance, AnalogSpec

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
        """Index of the sampled frequency closest to ``freq_hz``.

        Raises ``ValueError`` outside the sweep: the solver says nothing there.
        """
        lo, hi = self.freqs[0], self.freqs[-1]
        if not lo * (1 - 1e-9) <= freq_hz <= hi * (1 + 1e-9):
            raise ValueError(f"{freq_hz:g} Hz is outside the sweep, which covers "
                             f"{lo:g} to {hi:g} Hz")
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
        """Z_in seen at port 1, from S11: ``Z0 * (1 + S11) / (1 - S11)``.

        Raises ``ValueError`` for an open circuit (S11 = 1), which has no finite Z_in.
        """
        s11 = self.s_param(1, 1, freq_hz)
        if s11 == 1:
            raise ValueError("S11 is 1, an open circuit: there is no finite impedance")
        return self.z0 * (1.0 + s11) / (1.0 - s11)

    def inductance(self, freq_hz: float) -> float:
        """Effective series inductance (H) at the nearest sampled frequency:
        ``Im(Z_in) / (2*pi*f)``."""
        sampled = self.freqs[self.nearest_index(freq_hz)]
        return self.input_impedance(freq_hz).imag / (2.0 * math.pi * sampled)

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
        f0 = 0.0
        for k in range(len(self.freqs)):
            if self.s[k][0][0] == 1:
                continue  # an open circuit has no finite reactance
            x = (self.z0 * (1 + self.s[k][0][0]) / (1 - self.s[k][0][0])).imag
            if prev_x is not None and prev_x > 0 >= x:
                f1 = self.freqs[k]
                return f0 + (f1 - f0) * prev_x / (prev_x - x)  # zero-crossing
            prev_x, f0 = x, self.freqs[k]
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
        elif t in ("y", "z", "g", "h"):
            raise ValueError(f"the file holds {t.upper()}-parameters, not S-parameters")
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
    ``ports`` or inferred from the data row width. A string without a line break is a
    path.

    Raises ``FileNotFoundError`` for a missing file, and ``ValueError`` for data that is
    empty, cut off, not finite or not in rising order of frequency.
    """
    if isinstance(source, Path) or "\n" not in str(source):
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
    if not all(map(math.isfinite, nums)):
        raise ValueError("the Touchstone data holds nan or inf, so the solve diverged")

    if ports is None:
        ports = _infer_ports(nums)
    stride = 1 + 2 * ports * ports
    if not nums or len(nums) % stride:
        raise ValueError(f"the Touchstone data is empty or cut off: {len(nums)} numbers "
                         f"do not fill rows of {stride} for {ports} port(s)")

    freqs: list[float] = []
    s: list[list[list[complex]]] = []
    for off in range(0, len(nums), stride):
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
    if any(b <= a for a, b in zip(freqs, freqs[1:])):
        raise ValueError(f"the frequencies do not rise when read as {ports} port(s)")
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


@dataclass
class RFResult:
    """A :class:`Network`, the figures derived from it, and their check against a spec.
    ``clean`` is None without a spec."""

    network: Network
    measurements: dict[str, AnalogMeasurement] = field(default_factory=dict)
    spec: Optional[AnalogSpec] = None
    provenance: AnalogProvenance = field(default_factory=AnalogProvenance)
    #: the sampled frequency the figures were read at
    at_hz: Optional[float] = None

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
            "at_hz": self.at_hz,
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
    if kind not in ("inductor", "twoport") or kind == "twoport" and net.ports < 2:
        raise ValueError(f"{kind!r} figures cannot be read from {net.ports} port(s)")
    if kind == "inductor":
        meas = inductor_metrics(net, at_hz, units)
    else:
        meas = two_port_metrics(net, at_hz, units)
    prov = provenance or AnalogProvenance(simulator="openems", analysis="em")
    return RFResult(network=net, measurements=meas, spec=spec, provenance=prov,
                    at_hz=net.freqs[net.nearest_index(at_hz)])


def _stamp(path: Path) -> Optional[tuple[int, int, int]]:
    """Changes whenever the file is written again; None if there is no file."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


@dataclass
class EmRunner:
    """Run a script that solves one geometry and writes a Touchstone file, and read it.

    ``driver`` runs the script. The nixpkgs openEMS package has an Octave interface and
    no Python bindings, so an openEMS script needs ``["octave"]``. ``nix_pkgs`` names
    the packages to fetch when ``use_nix`` is set.
    """

    script_path: Path
    touchstone_out: Path
    at_hz: float
    spec: Optional[AnalogSpec] = None
    kind: str = "auto"
    pdk: Optional[str] = None
    use_nix: bool = True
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
        """Raises ``RuntimeError`` if the solver fails or does not write the file; a file
        from an earlier run is never read."""
        before = _stamp(self.touchstone_out)
        proc = subprocess.run(
            self._command(),
            capture_output=True,
            text=True,
            errors="replace",
            cwd=str(self.script_path.parent),
            env={**os.environ, **self.env},
            timeout=timeout,
        )
        after = _stamp(self.touchstone_out)
        if proc.returncode != 0 or after is None or after == before:
            what = "failed" if proc.returncode != 0 else \
                f"did not write {self.touchstone_out}"
            said = [ln.strip() for ln in f"{proc.stdout}\n{proc.stderr}".splitlines()
                    if ln.strip()][-3:]
            raise RuntimeError(clip(f"the EM solve {what} (exit status "
                                    f"{proc.returncode}): {' / '.join(said)}"))
        prov = AnalogProvenance(pdk=self.pdk, simulator="openems", analysis="em",
                                netlist=str(self.script_path))
        return ingest_touchstone(self.touchstone_out, self.at_hz, spec=self.spec,
                                 kind=self.kind, provenance=prov)
