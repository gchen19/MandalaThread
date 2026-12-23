"""The command line: exit codes and arguments. What the commands say is tested elsewhere."""

import json
import shutil

import pytest
from captured_runs import unpack

from mandalathread import cli, lec
from mandalathread.lec import LecResult

needs_yosys = pytest.mark.skipif(shutil.which("yosys") is None, reason="needs Yosys")

LATCH = "module m(input e, input d, output reg q); always @* if (e) q = d; endmodule\n"
FLOP = "module m(input c, input d, output reg q); always @(posedge c) q <= d; endmodule\n"


def _suite(tmp_path, body, attrs=""):
    p = tmp_path / "results.xml"
    p.write_text(f"<testsuites><testsuite name='t' {attrs}>{body}</testsuite></testsuites>")
    return str(p)


@pytest.mark.parametrize("command", ["preflight", "inspect", "path", "handoff"])
def test_every_part_is_reachable(command, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([command, "--help"])
    assert e.value.code == 0 and "usage:" in capsys.readouterr().out


@pytest.mark.parametrize("fixture,code", [("clean", 0), ("placement_abort", 1)])
def test_diagnose_exit_status(fixture, code, tmp_path, capsys):
    assert cli.main(["diagnose", str(unpack(fixture, tmp_path)), "--format", "json"]) == code
    json.loads(capsys.readouterr().out)


def test_a_path_without_a_run_is_exit_2(tmp_path, capsys):
    assert cli.main(["diagnose", str(tmp_path / "missing")]) == 2
    assert cli.main(["metrics", str(tmp_path)]) == 2


@pytest.mark.parametrize("body,code", [
    ("<testcase name='a'/>", 0),
    ("<testcase name='a'><failure message='x'/></testcase>", 1),
    ("<testcase name='a'><skipped/></testcase>", 2),
    ("", 2),
])
def test_verify_tells_failed_from_not_checked(body, code, tmp_path, capsys):
    assert cli.main(["verify", _suite(tmp_path, body)]) == code


def test_lint_of_an_empty_log_is_not_a_pass(tmp_path, capsys):
    log = tmp_path / "lint.log"
    log.write_text("")
    assert cli.main(["lint", str(log)]) == 2


@needs_yosys
def test_lint_exit_status_and_several_files(tmp_path, capsys):
    (tmp_path / "latch.v").write_text(LATCH)
    (tmp_path / "other.v").write_text("module other(input a, output b); assign b = a; endmodule\n")
    files = [str(tmp_path / "latch.v"), str(tmp_path / "other.v")]
    assert cli.main(["lint", "--tool", "yosys", "--top", "m", "--verilog", *files]) == 1
    assert cli.main(["lint", "--tool", "yosys", "--top", "other", "--verilog", files[1]]) == 0


@needs_yosys
def test_cdc_exit_status(tmp_path, capsys):
    (tmp_path / "f.v").write_text(FLOP)
    f = str(tmp_path / "f.v")
    assert cli.main(["cdc", "--verilog", f, "--top", "m"]) == 0
    assert cli.main(["cdc", "--verilog", f, "--top", "nope"]) == 2
    assert cli.main(["cdc", "--verilog", f]) == 2


@pytest.mark.parametrize("verdict,code", [(True, 0), (False, 1), (None, 2)])
def test_lec_exit_status(verdict, code, monkeypatch, capsys):
    seen = {}

    def fake(rtl, netlist, top, **kw):
        seen.update(rtl=rtl, netlist=netlist, top=top, **kw)
        return LecResult(equivalent=verdict)

    monkeypatch.setattr(lec, "run_lec", fake)
    assert cli.main(["lec", "a.v", "b.v", "--netlist", "n.v", "--top", "m",
                     "--liberty", "x.lib"]) == code
    assert (seen["rtl"], seen["netlist"], seen["liberty"]) == (["a.v", "b.v"], ["n.v"], ["x.lib"])


def test_tt_submit_keeps_the_tag_of_the_template_by_default(monkeypatch, capsys):
    from mandalathread import ttsubmit

    seen = {}

    class Result:
        ok = False

        def to_dict(self):
            return {}

    monkeypatch.setattr(ttsubmit, "scaffold", lambda *a, **kw: seen.update(kw) or Result())
    assert cli.main(["tt-submit", "d", "--out", "o"]) == 1
    assert seen["shuttle"] is None


def test_damaged_input_is_exit_2_and_one_line(tmp_path, capsys):
    (tmp_path / "results.xml").write_text("")
    assert cli.main(["verify", str(tmp_path / "results.xml")]) == 2
    assert cli.main(["lint", str(tmp_path)]) == 2
    run = unpack("clean", tmp_path / "run")
    (run / "final" / "metrics.json").write_text('{"a": 1')
    for command in ("metrics", "classify", "report"):
        capsys.readouterr()
        assert cli.main([command, str(run)]) == 2
        assert "is damaged" in capsys.readouterr().err


def test_commands_on_a_run_that_stopped_early(tmp_path, capsys):
    run = unpack("placement_abort", tmp_path / "runs" / "x")
    assert cli.main(["classify", str(run)]) == 2
    assert "mandalathread diagnose" in capsys.readouterr().err


def test_report_takes_a_project_directory(tmp_path, capsys):
    run = unpack("clean", tmp_path / "runs" / "x")
    assert cli.main(["report", str(tmp_path)]) == 0
    assert (run / "report.md").is_file()


def test_github_output_cannot_issue_commands(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    cli.main(["diagnose", str(unpack("placement_abort", tmp_path)), "--github"])
    err = capsys.readouterr().err.splitlines()
    token = err[0].removeprefix("::stop-commands::")
    assert err[1] == f"::{token}::" and err[2].startswith("::error title=")


def test_harden_without_librelane_says_what_to_do(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("LIBRELANE_REPO", raising=False)
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: x\n")
    assert cli.main(["harden", str(tmp_path / "config.yaml")]) == 2
    assert "LIBRELANE_REPO" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["config.yaml"]
