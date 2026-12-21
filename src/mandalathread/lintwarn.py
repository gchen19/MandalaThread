"""Structured synth/lint warning ingestion (observability arc O-1).

Today "lint clean" is a single binary. But the high-signal *functional*-bug
classes — an inferred latch, a width truncation, an undriven / multiply-driven
net, an implicit (auto-declared) net — hide inside the tools' warning streams,
which are otherwise discarded. This module parses those streams into typed
:class:`LintWarning` records so they can be classified, gated *before* a ~3-min
harden, and rendered on the report card. It is the cheapest, highest-ROI bug
surface in the roadmap: pure parsing of structured tool output, seconds not
minutes, no physical flow.

Two structured surfaces are parsed, each the canonical reporter for its classes:

* **Yosys synthesis log** (:func:`parse_yosys_log`) — ``inferred_latch``,
  ``undriven_net``, ``multi_driven``. These are decisions the synthesizer makes
  about the *netlist* (a held value becomes a latch; a read-but-undriven wire;
  two processes writing one reg), so the synthesizer is the authoritative source.
* **Verilator ``--lint-only`` log** (:func:`parse_verilator_log`) —
  ``width_truncation`` (``WIDTHTRUNC``) and ``implicit_net`` (``IMPLICIT``).
  Verilator is the strict width/elaboration linter; iverilog's
  ``implicit definition of wire`` line is also accepted as an ``implicit_net``
  fallback (:func:`parse_iverilog_log`).

CRITICAL CI CONSTRAINT (same discipline as :mod:`mandalathread.cdc`): CI runs plain
``pytest`` on a runner where **yosys is not on PATH** (nix-only). So the logs are
captured offline once and committed as fixtures; these parsers read the committed
text and never shell out. The live tool wrappers below (:func:`run_yosys_lint`,
:func:`run_verilator_lint`) regenerate a log *when* the tool is present, but the
always-run gate only ever parses committed text.

Localization is part of the contract: every parsed warning carries
``file:line:signal`` where the tool reports it (a warning that flags the wrong
place is a distinct bug from one that's silent — only the coordinate separates
them). A net flagged per-bit (``q [3]``, ``q [2]``, ...) is collapsed to one
warning naming the signal, so the count reflects *distinct faults*, not bit width.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Optional

# --- rule vocabulary -------------------------------------------------------
# The high-signal RTL-bug classes this arc surfaces. Kept as plain string
# constants (not an Enum) so a LintWarning stays trivially serialisable and a
# future rule needs no model change.
RULE_INFERRED_LATCH = "inferred_latch"
RULE_WIDTH_TRUNCATION = "width_truncation"
RULE_UNDRIVEN_NET = "undriven_net"
RULE_MULTI_DRIVEN = "multi_driven"
RULE_IMPLICIT_NET = "implicit_net"

# Rules that escalate a run visibly (don't silently pass) — see
# :func:`escalating_warnings` and the classifier hook in :mod:`mandalathread.patterns`.
# An inferred latch / undriven / multiply-driven net is almost always a real
# functional bug; a width truncation or implicit net is frequently intentional
# (a deliberate narrow capture, a 1-bit temp), so those inform but don't escalate.
ESCALATING_RULES = frozenset(
    {RULE_INFERRED_LATCH, RULE_UNDRIVEN_NET, RULE_MULTI_DRIVEN}
)


@dataclass
class LintWarning:
    """One typed synth/lint warning, localized to ``file:line:signal``.

    ``severity`` is the tool's own classification (``"warning"`` / ``"error"``).
    ``rule`` is one of the ``RULE_*`` constants above. ``file``/``line``/``signal``
    are best-effort localization — populated whenever the source surface reports
    them, ``None`` otherwise (e.g. yosys names the signal but not always a line;
    a width warning names a line but not always a signal). ``message`` keeps the
    raw tool text for audit.
    """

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
        """A compact ``file:line:signal`` coordinate for the report/log."""
        parts = [self.file or "?", "?" if self.line is None else str(self.line)]
        if self.signal:
            parts.append(self.signal)
        return ":".join(parts)


# ---------------------------------------------------------------------------
# Yosys synthesis-log parser.
#
# Three patterns, verified against Yosys 0.62 output for the committed fixtures:
#   * "Latch inferred for signal `\<mod>.\<sig>' from process `\...<file>:<ln>$..'"
#       -> inferred_latch. Note the *negative* form "No latch inferred ..." must
#         NOT match (the clean twin emits it) — the regex anchors on "Latch
#         inferred", and we additionally reject a preceding "No ".
#   * "Warning: Wire <mod>.\<sig> [<bit>] is used but has no driver."
#       -> undriven_net (collapsed across bits to one warning per signal).
#   * "Warning: multiple conflicting drivers for <mod>.\<sig> [<bit>]:"
#       -> multi_driven (collapsed across bits to one warning per signal).
# ---------------------------------------------------------------------------
_RE_LATCH = re.compile(
    r"Latch inferred for signal `\\(?P<mod>[^.]+)\.\\(?P<sig>[^']+)'"
    r".*?\$proc\$(?P<file>[^:]+):(?P<line>\d+)"
)
_RE_UNDRIVEN = re.compile(
    r"Warning:\s*Wire\s+(?P<mod>[^.\s]+)\.\\(?P<sig>\S+?)\s*\[\d+\]\s*"
    r"is used but has no driver"
)
_RE_MULTIDRIVEN = re.compile(
    r"Warning:\s*multiple conflicting drivers for\s+"
    r"(?P<mod>[^.\s]+)\.\\(?P<sig>\S+?)\s*\[\d+\]"
)


def parse_yosys_log(text: str) -> list[LintWarning]:
    """Parse a captured yosys synthesis log into typed :class:`LintWarning`s.

    Per-bit duplicates of the same net (yosys reports ``\\q [3]``, ``\\q [2]``,
    ...) are collapsed to a single warning naming the signal, so the count
    reflects distinct faults rather than bit width.
    """
    warnings: list[LintWarning] = []
    seen: set[tuple[str, str]] = set()  # (rule, signal) dedup for per-bit spam

    for line in text.splitlines():
        # Inferred latch — guard against the negative "No latch inferred ...".
        m = _RE_LATCH.search(line)
        if m and "No latch inferred" not in line:
            sig = m.group("sig")
            key = (RULE_INFERRED_LATCH, sig)
            if key not in seen:
                seen.add(key)
                warnings.append(
                    LintWarning(
                        severity="warning",
                        rule=RULE_INFERRED_LATCH,
                        file=m.group("file"),
                        line=int(m.group("line")),
                        signal=sig,
                        message=line.strip(),
                    )
                )
            continue

        m = _RE_UNDRIVEN.search(line)
        if m:
            sig = m.group("sig")
            key = (RULE_UNDRIVEN_NET, sig)
            if key not in seen:
                seen.add(key)
                warnings.append(
                    LintWarning(
                        severity="warning",
                        rule=RULE_UNDRIVEN_NET,
                        signal=sig,
                        message=f"wire '{sig}' is used but has no driver",
                    )
                )
            continue

        m = _RE_MULTIDRIVEN.search(line)
        if m:
            sig = m.group("sig")
            key = (RULE_MULTI_DRIVEN, sig)
            if key not in seen:
                seen.add(key)
                warnings.append(
                    LintWarning(
                        severity="warning",
                        rule=RULE_MULTI_DRIVEN,
                        signal=sig,
                        message=f"signal '{sig}' has multiple conflicting drivers",
                    )
                )
            continue

    return warnings


# ---------------------------------------------------------------------------
# Verilator --lint-only parser.
#
# Verilator emits "%Warning-<CODE>: <file>:<line>:<col>: <message>". We map the
# two functional-bug codes; an echoed source line ("    8 |     assign y = ...")
# lets us recover the LHS signal for a WIDTHTRUNC, which the warning line itself
# doesn't name. IMPLICIT names the signal directly ("creating implicitly: 'x'").
# ---------------------------------------------------------------------------
_RE_VERILATOR = re.compile(
    r"%(?P<sev>Warning|Error)-(?P<code>[A-Z0-9_]+):\s*"
    r"(?P<file>[^:]+):(?P<line>\d+):(?P<col>\d+):\s*(?P<msg>.*)"
)
_RE_IMPLICIT_SIG = re.compile(r"creating implicitly:\s*'(?P<sig>[^']+)'")
_RE_SOURCE_ECHO = re.compile(r"^\s*\d+\s*\|\s*assign\s+(?P<sig>\w+)")

_VERILATOR_CODE_RULES = {
    "WIDTHTRUNC": RULE_WIDTH_TRUNCATION,
    "IMPLICIT": RULE_IMPLICIT_NET,
}


def parse_verilator_log(text: str) -> list[LintWarning]:
    """Parse a captured ``verilator --lint-only`` log into typed warnings.

    Only the functional-bug codes we model (``WIDTHTRUNC`` -> width_truncation,
    ``IMPLICIT`` -> implicit_net) are surfaced; style/lint codes like
    ``DECLFILENAME`` are intentionally ignored. The LHS signal of a width
    truncation is recovered from the echoed source line that follows the warning.
    """
    lines = text.splitlines()
    warnings: list[LintWarning] = []
    for i, line in enumerate(lines):
        m = _RE_VERILATOR.search(line)
        if not m:
            continue
        rule = _VERILATOR_CODE_RULES.get(m.group("code"))
        if rule is None:
            continue
        msg = m.group("msg").strip()
        signal: Optional[str] = None
        if rule == RULE_IMPLICIT_NET:
            sm = _RE_IMPLICIT_SIG.search(msg)
            if sm:
                signal = sm.group("sig")
        elif rule == RULE_WIDTH_TRUNCATION:
            # Verilator echoes the offending source a few lines below the warning;
            # the LHS of an `assign` is the truncated signal.
            for follow in lines[i + 1 : i + 5]:
                em = _RE_SOURCE_ECHO.search(follow)
                if em:
                    signal = em.group("sig")
                    break
        warnings.append(
            LintWarning(
                severity=m.group("sev").lower(),
                rule=rule,
                file=m.group("file"),
                line=int(m.group("line")),
                signal=signal,
                message=msg,
            )
        )
    return warnings


# ---------------------------------------------------------------------------
# iverilog fallback for implicit nets ("implicit definition of wire 'x'.").
# iverilog is on PATH in the sandbox; this lets a live (non-fixture) lint pick
# up implicit nets even where verilator is absent.
# ---------------------------------------------------------------------------
_RE_IVERILOG_IMPLICIT = re.compile(
    r"(?P<file>[^:\s]+):(?P<line>\d+):\s*warning:\s*implicit definition of wire"
    r"\s*'(?P<sig>[^']+)'"
)


def parse_iverilog_log(text: str) -> list[LintWarning]:
    """Parse an iverilog ``-Wall`` log for implicit-net warnings."""
    warnings: list[LintWarning] = []
    for line in text.splitlines():
        m = _RE_IVERILOG_IMPLICIT.search(line)
        if m:
            warnings.append(
                LintWarning(
                    severity="warning",
                    rule=RULE_IMPLICIT_NET,
                    file=m.group("file"),
                    line=int(m.group("line")),
                    signal=m.group("sig"),
                    message=line.strip(),
                )
            )
    return warnings


def parse_log_file(path: str | Path) -> list[LintWarning]:
    """Parse a committed log fixture, auto-detecting yosys vs verilator/iverilog.

    The always-run entry point: reads structured text, never shells out, so it
    works on a runner with no synthesis tool on PATH. Detection is by content
    (a verilator ``%Warning-`` marker, an iverilog ``implicit definition`` line,
    else yosys), and both surfaces are tried so a combined log still parses.
    """
    text = Path(path).read_text()
    warnings: list[LintWarning] = []
    if "%Warning-" in text or "%Error-" in text:
        warnings += parse_verilator_log(text)
    if "implicit definition of wire" in text:
        warnings += parse_iverilog_log(text)
    # Yosys patterns are distinctive enough to run unconditionally; they won't
    # match verilator/iverilog text.
    warnings += parse_yosys_log(text)
    return warnings


# --- classification helpers ------------------------------------------------

def escalating_warnings(warnings: list[LintWarning]) -> list[LintWarning]:
    """The subset whose rule is in :data:`ESCALATING_RULES` (real-bug classes)."""
    return [w for w in warnings if w.rule in ESCALATING_RULES]


def has_blocking_lint(warnings: list[LintWarning]) -> bool:
    """True iff any warning is an escalating class — the pre-harden gate predicate.

    Used by ``verify``/``iterate`` to refuse a ~3-min harden on RTL with a latch /
    undriven / multiply-driven net, the same way the cocotb gate refuses to harden
    failing logic.
    """
    return bool(escalating_warnings(warnings))


def summarize(warnings: list[LintWarning]) -> str:
    """One-line, report-friendly summary (clean, or counts by rule)."""
    if not warnings:
        return "lint clean — no structured synth/lint warnings"
    by_rule: dict[str, int] = {}
    for w in warnings:
        by_rule[w.rule] = by_rule.get(w.rule, 0) + 1
    parts = ", ".join(f"{n}× {r}" for r, n in sorted(by_rule.items()))
    return f"{len(warnings)} warning(s): {parts}"


# ---------------------------------------------------------------------------
# Live tool wrappers — only usable where the tool is on PATH (LibreLane nix env
# / sandbox iverilog). The committed fixtures were produced exactly this way.
# The pytest gate must NOT call these; it parses committed logs instead.
# ---------------------------------------------------------------------------
def run_yosys_lint(
    verilog: str | Path, *, yosys: str = "yosys"
) -> list[LintWarning]:
    """Synthesize ``verilog`` with yosys (``proc; opt; check``) and parse warnings.

    Raises ``FileNotFoundError`` if yosys is not on PATH.
    """
    if shutil.which(yosys) is None:
        raise FileNotFoundError(f"{yosys} not on PATH")
    verilog = Path(verilog)
    script = f"read_verilog {verilog.name}; proc; opt; check"
    proc = subprocess.run(
        [yosys, "-p", script],
        cwd=str(verilog.parent),
        capture_output=True,
        text=True,
    )
    return parse_yosys_log(proc.stdout + "\n" + proc.stderr)


def run_verilator_lint(
    verilog: str | Path, *, verilator: str = "verilator"
) -> list[LintWarning]:
    """Lint ``verilog`` with ``verilator --lint-only -Wall`` and parse warnings.

    Raises ``FileNotFoundError`` if verilator is not on PATH.
    """
    if shutil.which(verilator) is None:
        raise FileNotFoundError(f"{verilator} not on PATH")
    verilog = Path(verilog)
    proc = subprocess.run(
        [verilator, "--lint-only", "-Wall", verilog.name],
        cwd=str(verilog.parent),
        capture_output=True,
        text=True,
    )
    return parse_verilator_log(proc.stdout + "\n" + proc.stderr)
