"""Lint warnings that usually mean a functional bug, as typed records.

Five classes are read from Yosys, Verilator and Icarus output: inferred latches,
undriven nets, multiply driven nets, implicit nets and width truncations. Everything
else those tools print is style and is left out, so the result never says "clean";
it says that none of these five was reported.

A tool that stopped early has not checked anything. Its error lines, a non-zero exit
status and an empty or cut-off log become a record with the rule ``not_checked``. It
blocks like a real bug, so a syntax error cannot pass a gate that looks for latches.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional, Union

from . import _yosys
from .evidence import clip, parse_step_log

RULE_INFERRED_LATCH = "inferred_latch"
RULE_WIDTH_TRUNCATION = "width_truncation"
RULE_UNDRIVEN_NET = "undriven_net"
RULE_MULTI_DRIVEN = "multi_driven"
RULE_IMPLICIT_NET = "implicit_net"
RULE_NOT_CHECKED = "not_checked"

#: Rules that should stop a flow before hardening. A truncation or an implicit net is
#: often intended, so those two only inform.
ESCALATING_RULES = frozenset(
    {RULE_INFERRED_LATCH, RULE_UNDRIVEN_NET, RULE_MULTI_DRIVEN, RULE_NOT_CHECKED})


@dataclass
class LintWarning:
    """One finding. ``file``, ``line`` and ``signal`` are None where the tool did not
    name them; ``message`` is the tool's own text."""

    severity: str = "warning"
    rule: str = ""
    file: Optional[str] = None
    line: Optional[int] = None
    signal: Optional[str] = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def location(self) -> str:
        """``file:line:signal``, with ``?`` for what is not known."""
        parts = [self.file or "?", "?" if self.line is None else str(self.line)]
        if self.signal:
            parts.append(self.signal)
        return ":".join(parts)


MAX_LINE = 2_000  # what the patterns look at; a longer line would take them very long


def _lines(text: str) -> list[str]:
    return [line[:MAX_LINE] for line in text.splitlines()]


def _not_checked(message: str) -> LintWarning:
    return LintWarning("error", RULE_NOT_CHECKED, message=message)


def _unique(warnings: list[LintWarning]) -> list[LintWarning]:
    """One record per signal: tools repeat a warning for every bit or instance."""
    seen, out = set(), []
    for w in warnings:
        key = (w.rule, w.file, w.line, w.signal or w.message)
        if key not in seen:
            seen.add(key)
            out.append(w)
    return out


# --- Yosys --------------------------------------------------------------------

# "Latch inferred for signal `\mod.\sig' from process `\mod.$proc$file.v:8$3': ..."
_Y_LATCH = re.compile(
    r"^Latch inferred for signal `\\(?P<mod>[^.]+)\.\\(?P<sig>[^']+)'"
    r"(?:.*?\$proc\$(?P<file>[^:]+):(?P<line>\d+))?")
# "Warning: Wire mod.\sig [3] is used but has no driver."; no index for one bit
_Y_UNDRIVEN = re.compile(
    r"Warning:\s*Wire\s+(?P<mod>[^.\s]+)\.\\(?P<sig>\S+?)(?:\s*\[\d+\])?\s+"
    r"is used but has no driver")
_Y_MULTI = re.compile(
    r"Warning:\s*multiple conflicting drivers for\s+"
    r"(?P<mod>[^.\s]+)\.\\(?P<sig>[^\s:]+)")
_Y_IMPLICIT = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+): Warning: Identifier `\\(?P<sig>[^']+)' is "
    r"implicitly declared")


def parse_yosys_log(text: str) -> list[LintWarning]:
    out: list[LintWarning] = []
    for line in _lines(text):
        for rule, rx in ((RULE_INFERRED_LATCH, _Y_LATCH), (RULE_UNDRIVEN_NET, _Y_UNDRIVEN),
                         (RULE_MULTI_DRIVEN, _Y_MULTI), (RULE_IMPLICIT_NET, _Y_IMPLICIT)):
            m = rx.search(line)
            if m:
                g = m.groupdict()
                out.append(LintWarning(
                    rule=rule, file=g.get("file"), signal=g["sig"],
                    line=int(g["line"]) if g.get("line") else None,
                    message=clip(line.strip())))
                break
    return _unique(out)


# --- Verilator ----------------------------------------------------------------

# "%Warning-WIDTHTRUNC: file.v:8:14: message"
_VERILATOR = re.compile(
    r"^%(?P<sev>Warning|Error)-(?P<code>[A-Z0-9_]+):\s*"
    r"(?P<file>.+?):(?P<line>\d+):(?:\d+:)?\s*(?P<msg>.*)")
_QUOTED = re.compile(r"'([^']+)'")
#: the source line Verilator echoes; the only place a truncated signal is named
_ECHO = re.compile(r"^\s*\d+\s*\|\s*assign\s+(\w+)")

_VERILATOR_RULES = {
    "LATCH": RULE_INFERRED_LATCH,
    "UNDRIVEN": RULE_UNDRIVEN_NET,
    "MULTIDRIVEN": RULE_MULTI_DRIVEN,
    "IMPLICIT": RULE_IMPLICIT_NET,
    "WIDTHTRUNC": RULE_WIDTH_TRUNCATION,
}


def parse_verilator_log(text: str) -> list[LintWarning]:
    out: list[LintWarning] = []
    lines = _lines(text)
    for i, line in enumerate(lines):
        m = _VERILATOR.match(line)
        rule = _VERILATOR_RULES.get(m.group("code")) if m else None
        if not rule:
            continue
        if rule == RULE_WIDTH_TRUNCATION:
            sig = next((e.group(1) for e in map(_ECHO.match, lines[i + 1:i + 5]) if e),
                       None)
        else:
            q = _QUOTED.search(m.group("msg"))
            sig = q.group(1) if q else None
        out.append(LintWarning(m.group("sev").lower(), rule, m.group("file"),
                               int(m.group("line")), sig, clip(m.group("msg"))))
    return _unique(out)


# --- Icarus -------------------------------------------------------------------

_ICARUS_IMPLICIT = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):\s*warning:\s*implicit definition of wire"
    r"\s*'(?P<sig>[^']+)'")
_ICARUS_ERROR = re.compile(
    r"^(?P<file>[^%].*?):(?P<line>\d+):\s*(?P<msg>(?:error:|syntax error).*)$")


def parse_iverilog_log(text: str) -> list[LintWarning]:
    out: list[LintWarning] = []
    for line in _lines(text):
        m = _ICARUS_IMPLICIT.match(line)
        if m:
            out.append(LintWarning("warning", RULE_IMPLICIT_NET, m.group("file"),
                                   int(m.group("line")), m.group("sig"),
                                   clip(line.strip())))
            continue
        m = _ICARUS_ERROR.match(line)
        if m:
            out.append(LintWarning("error", RULE_NOT_CHECKED, m.group("file"),
                                   int(m.group("line")), None, clip(m.group("msg"))))
    return _unique(out)


# --- did the tool finish? -----------------------------------------------------


def _errors(text: str) -> list[LintWarning]:
    """The errors that kept Yosys or Verilator from checking the design."""
    out = []
    for e in parse_step_log(text):
        # "LATCH: ..." is a warning that was made an error; it has its own rule.
        if e.message.split(":")[0] in _VERILATOR_RULES or e.message == "Cannot continue":
            continue
        file, _, line = (e.where or "").rpartition(":")
        out.append(LintWarning("error", RULE_NOT_CHECKED, file or None,
                               int(line) if line.isdigit() else None, None, e.message))
    return out


def parse_log(text: str) -> list[LintWarning]:
    """Findings from the saved output of Yosys, Verilator or Icarus.

    A saved log has no exit status, so the log itself must show that the tool ran: an
    empty log, an unknown one, or a Yosys log that stops early is not checked.
    """
    out = parse_verilator_log(text) + parse_iverilog_log(text) + parse_yosys_log(text)
    out += _errors(text)
    if any(w.rule == RULE_NOT_CHECKED for w in out):
        return out
    if not text.strip():
        out.append(_not_checked("the log is empty, so it does not show that a tool ran"))
    elif re.search(r"Yosys Open SYnthesis Suite|^Yosys \d", text, re.M):
        # LibreLane's synthesis script ends with the JSON backend and no closing line.
        passes = re.findall(r"^[\d.]+ Executing (.+)$", text, re.M)
        if "End of script." not in text and passes[-1:] != ["JSON backend."]:
            out.append(_not_checked("the log does not show that Yosys reached the end of "
                                    "its script"))
    elif re.search(r"^%Error: (?:Verilator aborted|Command Failed)", text, re.M) and (
            "%Error: Exiting due to" not in text):  # its own words after ordinary findings
        out.append(_not_checked("Verilator stopped before it finished"))
    elif not out and not re.search(r"^%Warning|Verilat|: warning: ", text, re.M):
        out.append(_not_checked("this is not a Yosys, Verilator or Icarus log"))
    return out


def parse_log_file(path: Union[str, Path]) -> list[LintWarning]:
    return parse_log(Path(path).read_text(encoding="utf-8", errors="replace"))


# --- verdict ------------------------------------------------------------------


def escalating_warnings(warnings: list[LintWarning]) -> list[LintWarning]:
    """The findings that should stop a flow (:data:`ESCALATING_RULES`)."""
    return [w for w in warnings if w.rule in ESCALATING_RULES]


def has_blocking_lint(warnings: list[LintWarning]) -> bool:
    """True if the RTL has a likely bug, or if it was not checked."""
    return bool(escalating_warnings(warnings))


def summarize(warnings: list[LintWarning]) -> str:
    failed = [w for w in warnings if w.rule == RULE_NOT_CHECKED]
    if failed:
        where = f"{failed[0].location}: " if failed[0].file else ""
        more = f" ({len(failed) - 1} more)" if len(failed) > 1 else ""
        return f"Not checked. {where}{failed[0].message}{more}"
    if not warnings:
        return ("No latch, undriven net, multiply driven net, implicit net or width "
                "truncation was reported.")
    by_rule: dict[str, int] = {}
    for w in warnings:
        by_rule[w.rule] = by_rule.get(w.rule, 0) + 1
    return f"{len(warnings)} finding{'s' if len(warnings) != 1 else ''}: " + ", ".join(
        f"{n} {r.replace('_', ' ')}" for r, n in sorted(by_rule.items()))


# --- live runs ----------------------------------------------------------------


def run_yosys_lint(verilog, *, top: Optional[str] = None, yosys: str = "yosys"
                   ) -> list[LintWarning]:
    """Elaborate one or several Verilog files with Yosys and read its warnings.

    Raises ``FileNotFoundError`` if Yosys or a file is missing.
    """
    files = _yosys.as_paths(verilog)
    try:
        log = _yosys.run([
            "read_verilog -sv -nodpi " + " ".join(_yosys.quote(f) for f in files),
            "hierarchy -check" + (f" -top {_yosys.module_name(top)}" if top else ""),
            "proc; opt; check"], yosys)
    except _yosys.YosysError as e:
        return parse_yosys_log(e.log) + (_errors(e.log) or [_not_checked(str(e))])
    if "Checking module " not in log:
        return [_not_checked("Yosys found no module with contents in these files")]
    return parse_yosys_log(log)


def run_verilator_lint(verilog, *, top: Optional[str] = None,
                       verilator: str = "verilator") -> list[LintWarning]:
    """Lint one or several Verilog files with Verilator and read its warnings.

    Raises ``FileNotFoundError`` if Verilator or a file is missing.
    """
    files = _yosys.as_paths(verilog)
    if shutil.which(verilator) is None:
        raise FileNotFoundError(f"{verilator} not found on PATH")
    # A name that starts with "-" or "+" would be taken for an option.
    names = [f"./{f}" if str(f)[0] in "-+" else str(f) for f in files]
    proc = subprocess.run(
        [verilator, "--lint-only", "-Wall", "-Wno-fatal", "--relative-includes",
         *(["--top-module", top] if top else []), *names],
        capture_output=True, text=True, errors="replace")
    log = proc.stdout + "\n" + proc.stderr
    out = parse_verilator_log(log)
    if proc.returncode != 0:
        out += _errors(log) or [
            _not_checked(f"{verilator} exited with status {proc.returncode}")]
    return out
