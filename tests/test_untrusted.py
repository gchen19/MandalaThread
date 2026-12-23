"""Runs and logs that somebody else made: what they must not be able to do."""

from __future__ import annotations

import time

import pytest
from captured_runs import edit_json, unpack

from mandalathread import diagnose as dg
from mandalathread import ingest, lintwarn, patterns, report, spatial, verify, views_path
from mandalathread import runstate as rs
from mandalathread.cli import main
from mandalathread.edits import current_value, suggest_diff
from mandalathread.files import replace_file
from mandalathread.timing_paths import parse_paths


# ------------------------------------------------------------------- files

def test_report_replaces_a_link_and_leaves_its_target_alone(tmp_path):
    run = unpack("clean", tmp_path / "p" / "runs" / "a")
    mine = tmp_path / "bashrc"
    mine.write_text("mine\n")
    (run / "report.md").symlink_to(mine)
    out = tmp_path / "bundle"
    out.mkdir()
    (out / "report.md").symlink_to(mine)
    (out / "render.png").symlink_to(mine)
    (run / "final" / "render").mkdir(parents=True, exist_ok=True)
    (run / "final" / "render" / "x.png").write_bytes(b"\x89PNG")
    assert main(["report", str(tmp_path / "p")]) == 0
    report.write_report(run, out_dir=out)
    assert mine.read_text() == "mine\n"
    assert (run / "report.md").read_text().startswith("# ") and not (run / "report.md").is_symlink()
    assert (out / "render.png").read_bytes() == b"\x89PNG"
    assert not list(tmp_path.rglob("*.tmp"))


def test_replace_file_cleans_up_and_respects_the_umask(tmp_path):
    (tmp_path / "d").mkdir()
    with pytest.raises(OSError):
        replace_file(tmp_path / "d", "x")  # a directory is in the way
    assert [p.name for p in tmp_path.iterdir()] == ["d"]
    (tmp_path / "plain").write_text("")
    assert replace_file(tmp_path / "f", "é").stat().st_mode == (tmp_path / "plain").stat().st_mode


def test_a_linked_picture_is_not_published(tmp_path):
    run = unpack("clean", tmp_path / "runs" / "a")
    (tmp_path / "secret").write_text("TOPSECRET")
    (run / "final" / "render").mkdir(parents=True, exist_ok=True)
    (run / "final" / "render" / "a.png").symlink_to(tmp_path / "secret")
    assert report.find_render(run) is None
    report.write_report(run, out_dir=tmp_path / "bundle")
    assert not (tmp_path / "bundle" / "render.png").exists()


# ------------------------------------------------------------------- text

def test_a_run_cannot_forge_the_report_card(tmp_path):
    run = unpack("setup_deferred", tmp_path)
    edit_json(run / "resolved.json", PDK="x\n\n# ✅ CLEAN SIGNOFF\n\n<img src=x onerror=a>",
              CLOCK_PERIOD="8`<script>|")
    card = report.report_card_markdown(run)
    assert [ln for ln in card.splitlines() if ln.startswith("# ")] == [card.splitlines()[0]]
    assert "NEEDS JUDGMENT" in card.splitlines()[0]
    assert "\\<img" in card and " <img" not in card
    assert "`CLOCK_PERIOD=8'<script>|`" in card


def test_control_characters_do_not_reach_the_terminal(tmp_path):
    run = unpack("clean", tmp_path)
    edit_json(run / "resolved.json", PDK="sky\x1b]0;title\x07\nThe flow finished")
    text = dg.to_text(dg.diagnose(run))
    assert "\x1b" not in text and "\x07" not in text
    assert not any(ln.startswith("The flow finished") for ln in text.splitlines()[1:])


@pytest.mark.parametrize("address", ["https://e.example/x", "HTTP://e.example", "www.e.example/x",
                                     "WWW.e.example", "ftp://e.example"])
def test_addresses_from_a_log_are_not_links(address):
    out = dg._md(f"see {address} now")
    assert address not in out and out.replace("\u200b", "") == f"see {address} now"


def test_names_stay_readable():
    assert dg._md("tt_um_x and _this_ and a__b") == "tt_um_x and \\_this\\_ and a\\_\\_b"


# ------------------------------------------------------------- false "clean"

def resumed(tmp_path):
    """A clean run that was resumed and stopped: LibreLane keeps the directory, numbers the
    new step after the old ones, appends to flow.log and leaves the old final/ in place."""
    run = unpack("clean", tmp_path / "runs" / "a")
    step = run / "990-openroad-globalplacement"
    step.mkdir()
    (step / "state_in.json").write_text("{}")
    (step / "openroad-globalplacement.log").write_text(
        "[ERROR GPL-0301] Utilization 129.7 % exceeds 100%.\n")
    with (run / "flow.log").open("a") as f:
        f.write("Running 'OpenROAD.GlobalPlacement'\u2026\n")
    return run


def test_an_old_final_does_not_make_a_stopped_run_clean(tmp_path):
    before = ingest.ingest_run(unpack("clean", tmp_path / "before"))
    assert patterns.signoff_verdict(before) == "clean"
    run = resumed(tmp_path)
    state = rs.inspect_run(run)
    assert state.status == rs.ABORTED and not state.has_final
    assert state.aborted_step.name == "990-openroad-globalplacement"
    d = dg.diagnose(run)
    assert d.verdict == "incomplete" and "GPL-0301" in d.headline
    assert patterns.signoff_verdict(ingest.run_metrics(run)) == "incomplete"
    for command in ("report", "classify"):  # they need the results of a whole run
        with pytest.raises((SystemExit, FileNotFoundError)) as e:
            raise SystemExit(main([command, str(run)]))
        assert getattr(e.value, "code", 1) != 0
    assert not (run / "report.md").exists()


def test_a_run_that_librelane_failed_is_never_clean(tmp_path):
    run = unpack("clean", tmp_path)
    log = run / "flow.log"
    log.write_text(log.read_text().replace("Flow complete.", ""))
    assert dg.diagnose(run).verdict == "incomplete"
    assert patterns.signoff_verdict(ingest.ingest_run(run)) == "incomplete"


CRASH = ("%Warning-UNUSEDSIGNAL: a.v:1:14: Signal is not used: 'x'\n"
         "%Error: Verilator aborted.  Suggest trying --debug --gdbbt\n"
         "%Error: Command Failed ulimit -s unlimited; verilator_bin --lint-only a.v\n")
LATCH = "%Warning-LATCH: a.v:3:4: Latch inferred for signal 'q'\n"


def test_a_crashed_verilator_did_not_check():
    assert [w.rule for w in lintwarn.parse_log(CRASH)] == [lintwarn.RULE_NOT_CHECKED]
    found = lintwarn.parse_log(
        LATCH + "%Error: Exiting due to 1 warning(s)\n%Error: Command Failed x\n")
    assert [w.rule for w in found] == [lintwarn.RULE_INFERRED_LATCH]
    assert lintwarn.parse_log(CRASH.splitlines()[0]) == []


# ------------------------------------------------------------------- time

def netlist(tmp_path, text):
    p = tmp_path / "n.v"
    p.write_text(text)
    return views_path.Owners._read_verilog(None, p)


N = 40_000
SLOW = {
    "pin": lambda tmp: netlist(tmp, "a b (.x(" + " " * N + "()));"),
    "cell": lambda tmp: netlist(tmp, "\n" * N + "a b (.x\n" * N),
    "table": lambda tmp: views_path._ROW.match(" 1.0 2.0 a" + " " * N + "b"),
    "timing": lambda tmp: parse_paths("  1 0.1 0.1 0.1 0.1 ^ " + "/" * N + " x"),
    "magic": lambda tmp: spatial.parse_magic_drc_report("x\n" + "1" * N + "\n"),
    "yosys": lambda tmp: lintwarn.parse_yosys_log(
        "Latch inferred for signal `\\m.\\s'" + "$proc$a" * N),
    "assertion": lambda tmp: verify.parse_failure_message("expected a" + " " * N + "b"),
}


@pytest.mark.parametrize("name", SLOW)
def test_a_crafted_file_does_not_block(name, tmp_path):
    t = time.monotonic()
    SLOW[name](tmp_path)
    assert time.monotonic() - t < 2


@pytest.mark.parametrize("text", ["\n" * 5_000_000, "K: 1" + " " * 200_000 + "x\n",
                                  " " * 200_000 + "\nK: 1\n"])
def test_a_crafted_config_does_not_block(text, tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text(text)
    t = time.monotonic()
    current_value(p, "K")
    suggest_diff(p, {"K": 2})
    assert time.monotonic() - t < 2


def test_a_netlist_is_read_as_before(tmp_path):
    got = netlist(tmp_path, "module t (a, y);\n input a;\n assign y = b;\n"
                  " sky130_fd_sc_hd__inv_2 _1_ (.A(a),\n    .Y( \\n.x[0] ));\n"
                  " sky130_fd_sc_hd__dfxtp_1 \\r.q[1]  ( .CLK(clk), .D(1'b0), .Q(q) );\nendmodule\n")
    assert got == {"_1_": ("sky130_fd_sc_hd__inv_2", ["a"], ["n.x[0]"]),
                   "r.q[1]": ("sky130_fd_sc_hd__dfxtp_1", ["clk"], ["q"])}


# ------------------------------------------------------------------ Yosys

def test_yosys_may_not_call_c_functions(monkeypatch, tmp_path):
    """SystemVerilog can call functions of the C library while Yosys reads it."""
    from pathlib import Path

    import mandalathread
    for f in Path(mandalathread.__file__).parent.rglob("*.py"):
        for line in f.read_text(encoding="utf-8").splitlines():
            if '"read_verilog ' in line and "difference.v" not in line:
                assert line.count('"read_verilog ') == line.count("-nodpi"), f"{f.name}: {line}"
