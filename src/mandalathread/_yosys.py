"""Run Yosys on files whose names we did not choose.

Used by the lint, clock-crossing and equivalence checks. A script is passed in a
file, never on a shell command line, and every file name in it is quoted. Yosys has
no escape character and expands ``*`` and ``?`` even inside quotes, so names it
cannot take literally are refused instead of guessed at.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, Optional, Union

PathLike = Union[str, Path]

_UNQUOTABLE = re.compile(r'["*?\x00-\x1f\x7f]')
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_ERROR = re.compile(r"^(?:\S.*?:\d+: )?ERROR: .+$", re.M)


class YosysError(RuntimeError):
    """Yosys did not finish the script. The message is its own error line."""

    def __init__(self, message: str, log: str = ""):
        super().__init__(message)
        self.log = log


def quote(path: PathLike) -> str:
    """``path`` as one Yosys script argument."""
    s = str(path)
    if _UNQUOTABLE.search(s):
        raise YosysError(f"Yosys cannot read a file with this name: {s!r}")
    # Yosys looks for "+/x" in its own share directory.
    return f'"./{s}"' if s.startswith("+/") else f'"{s}"'


def module_name(name: str) -> str:
    """``name`` if it is a plain Verilog identifier, which needs no quoting."""
    if not _IDENT.match(name or ""):
        raise YosysError(f"not a plain Verilog module name: {name!r}")
    return name


def as_paths(files: Union[PathLike, Iterable[PathLike]]) -> list[Path]:
    """One path or several, checked to exist."""
    out = [Path(files)] if isinstance(files, (str, Path)) else [Path(f) for f in files]
    if not out:
        raise FileNotFoundError("no Verilog file given")
    for p in out:
        if not p.is_file():
            raise FileNotFoundError(f"{p} not found")
    return out


def error_line(log: str) -> Optional[str]:
    m = _ERROR.search(log)
    return m.group(0).strip() if m else None


def run(script: Iterable[str], yosys: str = "yosys",
        timeout: Optional[float] = None) -> str:
    """Run the commands and return the log.

    Raises ``FileNotFoundError`` without Yosys, and :class:`YosysError` if it exits
    with an error or runs out of time.
    """
    exe = shutil.which(yosys)
    if exe is None:
        raise FileNotFoundError(f"{yosys} not found on PATH")
    with tempfile.TemporaryDirectory(prefix="mandalathread-") as tmp:
        path = Path(tmp) / "script.ys"
        path.write_text("\n".join(script) + "\n")
        try:
            proc = subprocess.run([exe, "-s", str(path)], capture_output=True,
                                  text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            raise YosysError(f"Yosys did not finish in {timeout:g} s") from None
    log = proc.stdout + "\n" + proc.stderr
    if proc.returncode != 0:
        raise YosysError(
            error_line(log) or f"Yosys exited with status {proc.returncode}", log)
    return log
