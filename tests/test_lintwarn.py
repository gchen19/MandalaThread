"""Lint findings: committed logs with one injected fault each and a clean twin, tools
that fail, and live runs where the tools exist."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mandalathread import lintwarn
from mandalathread.lintwarn import (
    RULE_IMPLICIT_NET,
    RULE_INFERRED_LATCH,
    RULE_MULTI_DRIVEN,
    RULE_UNDRIVEN_NET,
    RULE_WIDTH_TRUNCATION,
    LintWarning,
    escalating_warnings,
    has_blocking_lint,
    parse_log_file,
)

FIX = Path(__file__).parent / "fixtures" / "lintwarn"

# (rule, mutant log fixture, clean log fixture, expected signal, expected line).
# line is None where the source surface doesn't report one for that class.
CASES = [
    (RULE_INFERRED_LATCH, "latch_mutant.yosys.log", "latch_clean.yosys.log", "q", 8),
    (RULE_WIDTH_TRUNCATION, "truncate_mutant.verilator.log",
     "truncate_clean.verilator.log", "y", 8),
    (RULE_UNDRIVEN_NET, "undriven_mutant.yosys.log", "undriven_clean.yosys.log",
     "scratch", None),
    (RULE_MULTI_DRIVEN, "multidriven_mutant.yosys.log",
     "multidriven_clean.yosys.log", "q", None),
    (RULE_IMPLICIT_NET, "implicit_mutant.verilator.log",
     "implicit_clean.verilator.log", "tmp", 8),
]


@pytest.mark.parametrize("rule,mutant,clean,signal,line", CASES,
                         ids=[c[0] for c in CASES])
def test_mutant_trips_exactly_its_rule(rule, mutant, clean, signal, line):
    """Each mutant trips exactly its rule, localized to file:line:signal."""
    warnings = parse_log_file(FIX / mutant)
    # Exactly one rule class is present (no cross-contamination).
    rules = {w.rule for w in warnings}
    assert rules == {rule}, f"{mutant} tripped {rules}, expected just {{{rule}}}"
    # And exactly one warning of it (per-bit yosys spam is collapsed to one).
    of_rule = [w for w in warnings if w.rule == rule]
    assert len(of_rule) == 1, f"{mutant}: expected one {rule}, got {of_rule}"
    w = of_rule[0]
    # Localization is part of the oracle.
    assert w.signal == signal, f"{mutant}: signal {w.signal!r} != {signal!r}"
    if line is not None:
        assert w.line == line, f"{mutant}: line {w.line} != {line}"
        assert w.file == mutant.split(".")[0] + ".v", f"{mutant}: file {w.file!r}"


@pytest.mark.parametrize("rule,mutant,clean,signal,line", CASES,
                         ids=[c[0] for c in CASES])
def test_clean_twin_is_silent(rule, mutant, clean, signal, line):
    """Every clean twin produces zero warnings — no false positive."""
    warnings = parse_log_file(FIX / clean)
    assert warnings == [], f"{clean} must be silent, got {warnings}"


def test_latch_mutant_trips_pre_harden_gate():
    """The latch mutant trips the pre-harden gate (an escalating class)."""
    warnings = parse_log_file(FIX / "latch_mutant.yosys.log")
    assert has_blocking_lint(warnings) is True
    blocking = escalating_warnings(warnings)
    assert len(blocking) == 1 and blocking[0].rule == RULE_INFERRED_LATCH


def test_lower_signal_rules_do_not_block():
    """Truncation / implicit net inform but don't trip the pre-harden gate."""
    for fx in ("truncate_mutant.verilator.log", "implicit_mutant.verilator.log"):
        warnings = parse_log_file(FIX / fx)
        assert warnings, f"{fx} should still produce a (non-blocking) warning"
        assert has_blocking_lint(warnings) is False, f"{fx} must not block"


def test_undriven_and_multidriven_block():
    """Undriven and multiply-driven nets are escalating (real functional bugs)."""
    assert has_blocking_lint(parse_log_file(FIX / "undriven_mutant.yosys.log"))
    assert has_blocking_lint(parse_log_file(FIX / "multidriven_mutant.yosys.log"))


def test_no_latch_inferred_negative_form_is_not_matched():
    """The clean twin's 'No latch inferred ...' line must not be parsed as a latch."""
    text = (FIX / "latch_clean.yosys.log").read_text()
    assert "No latch inferred" in text  # guard the fixture itself
    assert lintwarn.parse_yosys_log(text) == []


def test_location_string_is_file_line_signal():
    w = LintWarning(rule=RULE_INFERRED_LATCH, file="latch_mutant.v", line=8, signal="q")
    assert w.location == "latch_mutant.v:8:q"


# --- the outcome classifier ---------------------------------------------------
def test_escalating_lint_blocks_clean_classification():
    """A signoff-clean + timing-met run with an inferred latch is NOT CLEAN."""
    from mandalathread.models import RunMetrics, Signoff, Timing
    from mandalathread.patterns import classify, OutcomeClass

    clean_run = RunMetrics(
        timing=Timing(wns_ns=0.0, hold_violations=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
    )
    assert classify(clean_run) is OutcomeClass.CLEAN  # baseline: would be clean

    clean_run.lint = parse_log_file(FIX / "latch_mutant.yosys.log")
    assert classify(clean_run) is OutcomeClass.NEEDS_JUDGMENT


def test_nonescalating_lint_does_not_block_clean():
    """A width truncation does not by itself downgrade an otherwise-clean run."""
    from mandalathread.models import RunMetrics, Signoff, Timing
    from mandalathread.patterns import classify, OutcomeClass

    rm = RunMetrics(
        timing=Timing(wns_ns=0.0, hold_violations=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        lint=parse_log_file(FIX / "truncate_mutant.verilator.log"),
    )
    assert classify(rm) is OutcomeClass.CLEAN


# --- iterate pre-harden gate -------------------------------------------------
def test_iterate_lint_gate_blocks_harden_on_latch():
    """iterate refuses to harden when the lint gate finds an escalating warning."""
    from mandalathread.iterate import iterate
    from mandalathread.models import OutcomeClass

    calls = {"n": 0}

    def run_fn(config):  # pragma: no cover - must NOT be called
        calls["n"] += 1
        raise AssertionError("harden must not run when lint gate blocks")

    result = iterate(
        run_fn, {}, budget=3,
        lint_fn=lambda: parse_log_file(FIX / "latch_mutant.yosys.log"),
    )
    assert calls["n"] == 0
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    assert not result.converged
    assert result.iterations[-1].decision == "lint_failed"
    assert "inferred_latch" in result.iterations[-1].rationale


def test_iterate_lint_gate_passes_clean_rtl():
    """A lint-clean design proceeds to harden (gate doesn't block)."""
    from mandalathread.flow import RunResult
    from mandalathread.iterate import iterate
    from mandalathread.models import RunMetrics, Signoff, Timing

    clean_metrics = RunMetrics(
        timing=Timing(wns_ns=0.0, hold_violations=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
    )
    ran = {"n": 0}

    def run_fn(config):
        ran["n"] += 1
        return RunResult(success=True, returncode=0, metrics=clean_metrics)

    result = iterate(
        run_fn, {}, budget=2,
        lint_fn=lambda: parse_log_file(FIX / "latch_clean.yosys.log"),
    )
    assert ran["n"] == 1
    assert result.converged


# --- report card render ------------------------------------------------------
def test_lint_section_renders_escalating_flag():
    from mandalathread.models import RunMetrics
    from mandalathread.report import _lint_section

    rm = RunMetrics(lint=parse_log_file(FIX / "latch_mutant.yosys.log"))
    section = _lint_section(rm)
    assert "Synth / lint warnings" in section
    assert "inferred_latch" in section
    assert "latch_mutant.v:8:q" in section
    assert "⚠" in section  # escalating class is flagged


def test_lint_section_silent_when_clean():
    from mandalathread.models import RunMetrics
    from mandalathread.report import _lint_section

    assert _lint_section(RunMetrics()) == ""


# --- a tool that did not finish -----------------------------------------------
NOT_CHECKED_LOGS = {
    "": "empty",
    "make: *** No rule to make target 'lint'.\n": "not a Yosys",
    " |  yosys -- Yosys Open SYnthesis Suite  |\n1. Executing Verilog frontend\n":
        "reached the end",
    "a.v:3: ERROR: syntax error, unexpected TOK_ENDMODULE\n": "a.v:3: syntax error",
    "%Error: a.v:3:1: syntax error, unexpected endmodule\n%Error: Cannot continue\n":
        "a.v:3: syntax error",
    "%Error-MODMISSING: a.v:9:2: Cannot find file containing module: 'ram'\n":
        "a.v:9: MODMISSING",
    "a.v:3: syntax error\nI give up.\n": "a.v:3: syntax error",
}


@pytest.mark.parametrize("log,why", NOT_CHECKED_LOGS.items())
def test_a_tool_that_did_not_finish_blocks(log, why):
    warnings = lintwarn.parse_log(log)
    assert [w.rule for w in warnings] == [lintwarn.RULE_NOT_CHECKED]
    assert has_blocking_lint(warnings)
    summary = lintwarn.summarize(warnings)
    assert summary.startswith("Not checked") and why in summary


def test_verilator_reports_the_bug_classes_too():
    warnings = lintwarn.parse_log(
        "%Warning-UNDRIVEN: m.v:2:7: Signal is not driven: 'nd'\n"
        "%Error-LATCH: m.v:4:2: Latch inferred for signal 'm.q' (not all control paths)\n"
        "%Warning-MULTIDRIVEN: m.v:1:3: Bits [0:0] of signal 'y' have multiple drivers\n"
        "%Error: Exiting due to 1 error(s)\n")
    assert [(w.rule, w.signal) for w in warnings] == [
        (RULE_UNDRIVEN_NET, "nd"), (RULE_INFERRED_LATCH, "m.q"), (RULE_MULTI_DRIVEN, "y")]


def test_one_bit_undriven_net_in_a_yosys_log():
    (w,) = lintwarn.parse_yosys_log("Warning: Wire m.\\nd is used but has no driver.")
    assert (w.rule, w.signal) == (RULE_UNDRIVEN_NET, "nd")


def test_nothing_found_is_not_called_clean():
    assert "clean" not in lintwarn.summarize([]).lower()


# --- live tools ---------------------------------------------------------------
LIVE = [pytest.param(run, marks=pytest.mark.skipif(shutil.which(tool) is None,
                                                   reason=f"{tool} not on PATH"), id=tool)
        for tool, run in (("yosys", lintwarn.run_yosys_lint),
                          ("verilator", lintwarn.run_verilator_lint))]


@pytest.mark.parametrize("run", LIVE)
def test_live_latch(run):
    assert (RULE_INFERRED_LATCH, 8) in {(w.rule, w.line) for w in run(FIX / "latch_mutant.v")}
    assert not has_blocking_lint(run(FIX / "latch_clean.v"))


@pytest.mark.parametrize("run", LIVE)
def test_live_broken_input_is_not_checked(run, tmp_path):
    bad, top, sub = tmp_path / "bad file;x.v", tmp_path / "top.v", tmp_path / "sub.v"
    bad.write_text("module m(input a, output b);\n assign b = a\nendmodule\n")
    top.write_text("module m(input a, output b);\n sub u(a, b);\nendmodule\n")
    sub.write_text("module sub(input a, output b);\n assign b = a;\nendmodule\n")
    assert "syntax error" in lintwarn.summarize(run(bad))
    assert lintwarn.summarize(run(top)).startswith("Not checked")
    assert not has_blocking_lint(run([top, sub]))
    with pytest.raises(FileNotFoundError):
        run(tmp_path / "none.v")


def test_live_tool_that_crashes_is_not_checked(tmp_path):
    fake = tmp_path / "verilator"
    fake.write_text("#!/bin/sh\nexit 139\n")
    fake.chmod(0o755)
    (w,) = lintwarn.run_verilator_lint(FIX / "latch_clean.v", verilator=str(fake))
    assert w.rule == lintwarn.RULE_NOT_CHECKED and "139" in w.message


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not on PATH")
def test_live_file_without_a_module_is_not_checked(tmp_path):
    f = tmp_path / "x.v"
    for text in ("", "`ifdef FPGA\nmodule t; endmodule\n`endif\n",
                 "module t(input a, output y); endmodule\n"):
        f.write_text(text)
        (w,) = lintwarn.run_yosys_lint(f)
        assert w.rule == lintwarn.RULE_NOT_CHECKED and "no module" in w.message


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not on PATH")
def test_live_plus_directory_is_not_the_yosys_share(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "+").mkdir()
    (tmp_path / "+" / "cells.v").write_text(
        "module t(input a, output y); assign y = a; endmodule\n")
    assert lintwarn.run_yosys_lint("+/cells.v") == []
