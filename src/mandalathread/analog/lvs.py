"""Layout versus schematic with Netgen, for netlists that mix digital and analog cells.

``clean`` is True only if Netgen says that the circuits match uniquely, with matching
pins and without property errors such as a wrong resistor value. Netgen exits with
status 0 even if it compared nothing, so the verdict comes from its report. Without a
verdict there, the result is "not checked" and not a mismatch.

Netgen comes with the LibreLane environment, so by default the call runs in the
``nix-shell`` of a LibreLane checkout.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..evidence import clip

# "Number of devices: 4 (3)                   |Number of devices: 4 (3)"
_COUNT_RE = re.compile(
    r"Number of (devices|nets):\s*(\d+)[^|\n]*\|\s*Number of \1:\s*(\d+)")
_NET_MISMATCH_RE = re.compile(r"^Net:\s", re.MULTILINE)
_BLACK_BOX_RE = re.compile(
    r"^Circuit 1 cell (\S+) and Circuit 2 cell \S+ are black boxes", re.MULTILINE)


@dataclass
class LvsResult:
    """One Netgen comparison. ``matched`` is None when there is no verdict."""

    matched: Optional[bool]
    cells: tuple[str, str] = ("", "")
    device_counts: tuple[Optional[int], Optional[int]] = (None, None)
    net_counts: tuple[Optional[int], Optional[int]] = (None, None)
    net_mismatches: int = 0
    device_mismatches: bool = False
    property_errors: bool = False
    #: cells compared by their pins only, because a netlist has no contents for them
    black_boxes: list[str] = field(default_factory=list)
    verdict: str = ""  # the "Final result:" text of the report
    error: str = ""  # why there is no verdict
    raw: str = ""

    @property
    def clean(self) -> Optional[bool]:
        """True if the circuits match and no property differs. None if not checked."""
        return None if self.matched is None else self.matched and not self.property_errors

    @property
    def status(self) -> str:
        return {True: "clean", False: "mismatch", None: "not checked"}[self.clean]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "clean": self.clean,
            "matched": self.matched,
            "cells": list(self.cells),
            "device_counts": list(self.device_counts),
            "net_counts": list(self.net_counts),
            "net_mismatches": self.net_mismatches,
            "device_mismatches": self.device_mismatches,
            "property_errors": self.property_errors,
            "black_boxes": self.black_boxes,
            "verdict": self.verdict,
            "error": self.error,
        }


def parse_netgen(text: str, cells: tuple[str, str] = ("", "")) -> LvsResult:
    """Read the report of ``netgen -batch lvs``."""
    counts: dict[str, tuple[int, int]] = {}
    for m in _COUNT_RE.finditer(text):  # the top cell comes last
        counts[m.group(1)] = (int(m.group(2)), int(m.group(3)))
    result = LvsResult(
        matched=None, cells=cells, raw=text,
        device_counts=counts.get("devices", (None, None)),
        net_counts=counts.get("nets", (None, None)),
        black_boxes=sorted(set(_BLACK_BOX_RE.findall(text))))

    _, found, final = text.rpartition("Final result:")
    lines = [ln.strip() for ln in final.splitlines() if ln.strip(" .")]
    if not found or not lines:
        result.error = "the report has no final result"
        return result
    result.verdict = f"Final result: {lines[0]}"
    if "not checked" in final.lower():
        result.error = result.verdict
        return result

    # "match uniquely with port errors" and "match with 2 symmetries" are no match.
    result.matched = "Circuits match uniquely." in final
    result.property_errors = re.search(r"property errors|missing properties", final,
                                       re.IGNORECASE) is not None
    if not result.matched:
        result.net_mismatches = len(_NET_MISMATCH_RE.findall(text))
        result.device_mismatches = "DEVICE mismatches" in text
    return result


def _tcl_word(text: str) -> str:
    """Netgen passes its arguments through Tcl. In braces, Tcl takes text literally."""
    if re.search(r"[{}\\\x00-\x1f]", text):
        raise ValueError(f"Netgen cannot take a name with braces, backslashes or control "
                         f"characters: {text!r}")
    return "{" + text + "}" if re.search(r"[^\w./+-]", text) else text


@dataclass
class NetgenLvsRunner:
    """Compare a cell of one netlist with a cell of another."""

    netlist1: Path
    cell1: str
    netlist2: Path
    cell2: str
    librelane_repo: Optional[Path] = None  # its nix-shell provides Netgen
    use_nix: bool = True

    def __post_init__(self) -> None:
        self.netlist1 = Path(self.netlist1).expanduser().resolve()
        self.netlist2 = Path(self.netlist2).expanduser().resolve()
        if self.librelane_repo:
            self.librelane_repo = Path(self.librelane_repo).expanduser().resolve()

    def _command(self, logfile: str) -> list[str]:
        inner = [
            "netgen", "-batch", "lvs",
            f"{_tcl_word(str(self.netlist1))} {_tcl_word(self.cell1)}",
            f"{_tcl_word(str(self.netlist2))} {_tcl_word(self.cell2)}",
            "nosetup", logfile,
        ]
        if self.use_nix:
            if not self.librelane_repo:
                raise ValueError("use_nix=True requires librelane_repo")
            return ["nix-shell", "--run", shlex.join(inner)]
        return inner

    def run(self) -> LvsResult:
        """Raises ``FileNotFoundError`` if a netlist or the program is missing."""
        for path in (self.netlist1, self.netlist2):
            if not path.is_file():
                raise FileNotFoundError(f"no such file: {path}")
        with tempfile.TemporaryDirectory(prefix="mandalathread-lvs-") as d:
            log = Path(d) / "lvs.log"
            proc = subprocess.run(
                self._command(str(log)),
                cwd=str(self.librelane_repo) if self.use_nix else None,
                capture_output=True, text=True, errors="replace")
            text = log.read_text(errors="replace") if log.exists() else ""
        result = parse_netgen(text, cells=(self.cell1, self.cell2))
        if proc.returncode != 0 or result.matched is None:
            said = [ln.strip() for ln in f"{proc.stdout}\n{proc.stderr}".splitlines()
                    if ln.strip()][-3:]
            why = result.error or "Netgen did not finish"
            result.matched = None
            result.error = clip(f"{why} (exit status {proc.returncode}): "
                                f"{' / '.join(said)}")
        return result
