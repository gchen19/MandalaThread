"""JUnit results and test runs."""

import sys
import tempfile
from pathlib import Path

import pytest

from mandalathread.verify import (
    diff_streams,
    format_cosim_result,
    parse_failures,
    parse_junit,
    run_cocotb,
)

JUNIT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites>
  <testsuite name="cocotb" tests="3">
    <testcase classname="dff" name="test_reset" time="0.01"/>
    <testcase classname="dff" name="test_count" time="0.02">
      <failure message="expected 5 got 4"/>
    </testcase>
    <testcase classname="dff" name="test_skip" time="0.0">
      <skipped/>
    </testcase>
  </testsuite>
</testsuites>
"""


def test_parse_junit_counts(tmp_path):
    p = tmp_path / "results.xml"
    p.write_text(JUNIT)
    r = parse_junit(p)
    assert r.total == 3
    assert r.failures == 1
    assert r.skipped == 1
    assert r.passed_count == 1
    assert r.passed is False  # a failure present


def test_parse_junit_all_pass(tmp_path):
    p = tmp_path / "results.xml"
    p.write_text(
        '<testsuites><testsuite name="s" tests="1">'
        '<testcase classname="c" name="t" time="0.1"/>'
        "</testsuite></testsuites>"
    )
    r = parse_junit(p)
    assert r.passed is True
    assert r.passed_count == 1
    assert r.cases[0].name == "t"


def test_failure_message_captured(tmp_path):
    p = tmp_path / "results.xml"
    p.write_text(JUNIT)
    r = parse_junit(p)
    failed = next(c for c in r.cases if c.status == "failed")
    assert "expected 5 got 4" in failed.message


def parse_junit_text(text):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "results.xml"
        p.write_text(text)
        return parse_junit(p)


@pytest.mark.parametrize("cases,status,word", [
    ("", "not_checked", "No test ran"),
    ('<testcase name="a"><skipped/></testcase>', "not_checked", "skipped"),
    ('<testcase name="a"/><testcase name="b"><skipped/></testcase>', "passed", "1 of 2"),
    ('<testcase name="a"/><testcase name="b"><error/></testcase>', "failed", "1 of 2"),
])
def test_status(cases, status, word):
    r = parse_junit_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")
    assert (r.status, r.passed) == (status, status == "passed")
    assert word in r.summary


def test_nested_suites_are_counted_once():
    r = parse_junit_text('<testsuites><testsuite><testsuite><testcase name="a"/>'
                         "</testsuite></testsuite></testsuites>")
    assert r.total == 1


def test_cocotb_2_failure_attributes(tmp_path):
    p = tmp_path / "results.xml"
    p.write_text('<testsuites><testsuite><testcase name="a"><failure error_type='
                 '"AssertionError" error_msg="signal q expected 5 got 4 at cycle 7"/>'
                 "</testcase></testsuite></testsuites>")
    (f,) = parse_failures(p)
    assert (f.cycle, f.signal, f.expected, f.got) == (7, "q", "5", "4")


PASS = '<testsuites><testsuite><testcase name="a"/></testsuite></testsuites>'
FAIL = PASS.replace('"a"/>', '"a"><failure/></testcase>')


def _run(tmp_path, code):
    return run_cocotb([sys.executable, "-c", code], tmp_path)


def _writes(text, status=0):
    return f"import sys; open('results.xml', 'w').write({text!r}); sys.exit({status})"


def test_run_reads_what_the_run_wrote(tmp_path):
    (tmp_path / "results.xml").write_text(FAIL + "\n")
    assert _run(tmp_path, _writes(PASS)).status == "passed"
    assert _run(tmp_path, _writes(FAIL, 1)).status == "failed"


@pytest.mark.parametrize("code,word", [
    ("pass", "earlier run"),
    ("import sys; sys.exit('no simulator')", "no simulator"),
    (_writes(PASS + " ", 2), "status 2"),
    (_writes("<testsuites>"), "not valid XML"),
])
def test_run_that_did_not_test_is_not_checked(tmp_path, code, word):
    (tmp_path / "results.xml").write_text(PASS)
    r = _run(tmp_path, code)
    assert r.status == "not_checked" and not r.passed
    assert word in r.summary


def test_run_without_results_or_command_is_not_checked(tmp_path):
    assert "no results file" in _run(tmp_path, "pass").error
    assert "did not start" in run_cocotb(["no-such-command-x"], tmp_path).error


def test_no_samples_is_not_a_match():
    r = diff_streams([], [])
    assert r.matched is False
    assert "not checked" in format_cosim_result(r)


def _junit(tmp_path, text):
    p = tmp_path / "r.xml"
    p.write_text(text)
    return parse_junit(p)


def test_a_failure_outside_the_tests_is_not_a_pass(tmp_path):
    r = _junit(tmp_path, '<testsuites><testsuite tests="1" errors="1"><error/>'
                         '<testcase name="a"/></testsuite></testsuites>')
    assert r.status == "not_checked" and "counts 1 failure" in r.summary
    # Totals that agree with the cases, or that are not numbers, change nothing.
    r = _junit(tmp_path, '<testsuite failures="1" errors="x"><testcase name="a"><failure/>'
                         '</testcase></testsuite>')
    assert (r.status, r.error) == ("failed", "")


def test_results_path_that_is_a_directory(tmp_path):
    r = run_cocotb([sys.executable, "-c", "import os; os.mkdir('results.xml')"], tmp_path)
    assert r.status == "not_checked" and "cannot be read" in r.summary
