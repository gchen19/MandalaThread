"""Verification on-ramp (spec M0.5 / decision D-005).

The tightest agent feedback loop in the stack: write RTL + a cocotb testbench,
run it on Verilator/Icarus, and read back **structured** pass/fail. cocotb emits a
JUnit ``results.xml``; this module parses it into a typed
:class:`TestResults` — no log scraping.

``parse_junit`` is pure and testable. ``run_cocotb`` is a thin wrapper that runs a
user-provided command (e.g. ``make SIM=verilator``) and parses the resulting XML;
it does not assume any particular project layout.
"""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .models import CosimResult


@dataclass
class TestCase:
    name: str
    classname: str = ""
    status: str = "passed"  # passed | failed | error | skipped
    message: str = ""
    time_s: Optional[float] = None


@dataclass
class TestResults:
    total: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    cases: list[TestCase] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """True iff at least one test ran and none failed or errored."""
        return self.total > 0 and self.failures == 0 and self.errors == 0

    @property
    def passed_count(self) -> int:
        return self.total - self.failures - self.errors - self.skipped

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "total": self.total,
            "passed_count": self.passed_count,
            "failures": self.failures,
            "errors": self.errors,
            "skipped": self.skipped,
            "cases": [vars(c) for c in self.cases],
        }


def parse_junit(path: str | Path) -> TestResults:
    """Parse a JUnit XML file (cocotb ``results.xml``) into typed results."""
    root = ET.parse(Path(path)).getroot()
    # The root may be <testsuites> or a single <testsuite>.
    suites = root.iter("testsuite")
    results = TestResults()
    for suite in suites:
        for case in suite.iter("testcase"):
            tc = TestCase(
                name=case.get("name", ""),
                classname=case.get("classname", ""),
                time_s=_maybe_float(case.get("time")),
            )
            failure = case.find("failure")
            error = case.find("error")
            skipped = case.find("skipped")
            if failure is not None:
                tc.status = "failed"
                tc.message = failure.get("message", "") or (failure.text or "")
                results.failures += 1
            elif error is not None:
                tc.status = "error"
                tc.message = error.get("message", "") or (error.text or "")
                results.errors += 1
            elif skipped is not None:
                tc.status = "skipped"
                results.skipped += 1
            results.total += 1
            results.cases.append(tc)
    return results


def _maybe_float(value: Optional[str]) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def run_cocotb(
    command: list[str],
    cwd: str | Path,
    results_xml: str | Path = "results.xml",
) -> TestResults:
    """Run a cocotb test command and parse its JUnit output.

    ``command`` is whatever launches the testbench (e.g. ``["make", "SIM=verilator"]``
    or a ``cocotb``/``pytest`` invocation). Raises if the XML is not produced.
    """
    cwd = Path(cwd)
    subprocess.run(command, cwd=str(cwd), capture_output=True, text=True)
    xml_path = Path(results_xml)
    if not xml_path.is_absolute():
        xml_path = cwd / xml_path
    if not xml_path.exists():
        raise FileNotFoundError(
            f"cocotb did not produce {xml_path}; check the test command/SIM setup"
        )
    return parse_junit(xml_path)


# ---------------------------------------------------------------------------
# Golden-model co-simulation (observability Arc O-3)
#
# A DSP design's correctness is *numeric*: a coarse pass/fail can't tell a 1-LSB
# rounding bug from a broken filter. ``diff_streams`` compares the RTL output
# stream against a numpy/Python golden model **sample-by-sample** and reports the
# first divergence + error magnitude — the localization an agent needs to find
# the bug. It takes plain int sequences so the core keeps no numpy dependency;
# the designs supply the golden model (see ``designs/_common``).
# ---------------------------------------------------------------------------


def diff_streams(
    rtl: Sequence[int] | Iterable[int],
    model: Sequence[int] | Iterable[int],
    *,
    tolerance: int = 0,
    label: str = "",
) -> CosimResult:
    """Diff an RTL output stream against a golden-model stream, sample-by-sample.

    Returns a typed :class:`~tapewright.models.CosimResult` recording the first
    sample where ``abs(rtl[i] - model[i]) > tolerance`` (``tolerance=0`` == bit
    exact), the values + error there, and the worst error magnitude. A length
    mismatch (a wrong-decimation bug emits the wrong sample count) is itself
    flagged and, if no earlier value divergence exists, reported as the first
    out-of-range index. ``matched`` is True only when the streams are equal in
    length *and* agree within tolerance everywhere.
    """
    rtl = [int(x) for x in rtl]
    model = [int(x) for x in model]
    n = min(len(rtl), len(model))

    res = CosimResult(n_samples=n, tolerance=tolerance, label=label)
    if len(rtl) != len(model):
        res.length_mismatch = (len(rtl), len(model))

    for i in range(n):
        err = rtl[i] - model[i]
        mag = abs(err)
        if mag > res.max_abs_error:
            res.max_abs_error = mag
        if mag > tolerance and res.first_divergence is None:
            res.first_divergence = i
            res.rtl_value = rtl[i]
            res.model_value = model[i]
            res.error_at_divergence = err

    # No value divergence in the overlap, but the streams are different lengths:
    # localize the divergence at the first index the shorter stream lacks.
    if res.first_divergence is None and res.length_mismatch is not None:
        res.first_divergence = n
        longer = rtl if len(rtl) > len(model) else model
        res.rtl_value = rtl[n] if n < len(rtl) else None
        res.model_value = model[n] if n < len(model) else None
        if res.rtl_value is not None and res.model_value is not None:
            res.error_at_divergence = res.rtl_value - res.model_value

    res.matched = res.first_divergence is None and res.length_mismatch is None
    return res


def load_stream(path: str | Path) -> list[int]:
    """Load a one-integer-per-line output-stream fixture (``# ...`` lines ignored)."""
    out: list[int] = []
    for line in Path(path).read_text().splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(int(s))
    return out


def format_cosim_result(res: CosimResult) -> str:
    """One-line, report-card-friendly summary of a co-sim diff (Arc O-3).

    Kept here next to ``diff_streams`` (rather than bloating ``report.py``) so any
    surface that has a :class:`~tapewright.models.CosimResult` can render it the
    same way: a clean PASS, or the localized first-divergence coordinate.
    """
    tag = f"{res.label}: " if res.label else ""
    if res.matched:
        return f"{tag}co-sim PASS — {res.n_samples} samples match golden model (tol={res.tolerance})"
    parts = [f"{tag}co-sim FAIL"]
    if res.first_divergence is not None:
        parts.append(
            f"first divergence @ sample {res.first_divergence} "
            f"(rtl={res.rtl_value}, model={res.model_value}, err={res.error_at_divergence})"
        )
    if res.length_mismatch is not None:
        parts.append(f"length {res.length_mismatch[0]} vs {res.length_mismatch[1]}")
    parts.append(f"max|err|={res.max_abs_error}")
    return "; ".join(parts)
