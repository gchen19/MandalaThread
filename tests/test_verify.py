from mandalathread.verify import parse_junit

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
