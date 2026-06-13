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
from typing import Optional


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
