"""Netgen LVS: reports with every kind of final result, a stubbed run, and live runs
where Netgen is installed."""

import shutil
import subprocess
from types import SimpleNamespace

import pytest

from mandalathread.analog.lvs import NetgenLvsRunner, parse_netgen

# Trimmed but representative Netgen 1.5 `-batch lvs` reports.
MATCH = """\
Circuit 1: mixed                           |Circuit 2: mixed
-------------------------------------------|-------------------------------------------
inv (1)                                    |inv (1)
r (1)                                      |r (1)
Number of devices: 2                       |Number of devices: 2
Number of nets: 5                          |Number of nets: 5
---------------------------------------------------------------------------------------
Netlists match uniquely.
Cell pin lists are equivalent.
Final result: Circuits match uniquely.
"""

MISMATCH = """\
Number of devices: 2                       |Number of devices: 2
Number of nets: 5                          |Number of nets: 5
Net: n1                                    |Net: n1
  r/end_a = 1                              |  c/top = 1
Net: out                                   |Net: out
  r/end_b = 1                              |  c/bottom = 1
DEVICE mismatches: Class fragments follow (with node fanout counts):
Instance: r:load                           |Instance: c:load
Netlists do not match.
Final result: Netlists do not match.
"""


def test_parse_match_is_clean():
    r = parse_netgen(MATCH, cells=("mixed", "mixed"))
    assert r.matched is True and r.clean is True
    assert r.device_counts == (2, 2)
    assert r.net_counts == (5, 5)
    assert r.net_mismatches == 0 and r.device_mismatches is False
    assert "match uniquely" in r.verdict


def test_parse_mismatch_is_flagged():
    r = parse_netgen(MISMATCH, cells=("mixed", "mixed"))
    assert r.matched is False and r.clean is False
    assert r.net_mismatches == 2  # two "Net:" mismatch blocks
    assert r.device_mismatches is True
    assert r.verdict == "Final result: Netlists do not match."


def test_command_wraps_netgen_in_nix(tmp_path):
    a, b = tmp_path / "a.spice", tmp_path / "b.spice"
    a.write_text("* a\n")
    b.write_text("* b\n")
    r = NetgenLvsRunner(a, "mixed", b, "mixed", librelane_repo=tmp_path, use_nix=True)
    cmd = r._command("/tmp/x.log")
    assert cmd[0] == "nix-shell" and "--run" in cmd
    assert "netgen -batch lvs" in cmd[-1]


def test_command_direct_without_nix(tmp_path):
    a, b = tmp_path / "a.spice", tmp_path / "b.spice"
    a.write_text("* a\n")
    b.write_text("* b\n")
    cmd = NetgenLvsRunner(a, "mixed", b, "mixed", use_nix=False)._command("/tmp/x.log")
    assert cmd[0] == "netgen" and cmd[1] == "-batch" and cmd[2] == "lvs"


def test_run_reads_netgen_logfile(tmp_path, monkeypatch):
    a, b = tmp_path / "a.spice", tmp_path / "b.spice"
    a.write_text("* a\n")
    b.write_text("* b\n")

    def fake_run(cmd, cwd, **kw):
        # Netgen writes the report to the logfile (the last command arg); emulate it.
        logfile = cmd[-1]
        with open(logfile, "w") as fh:
            fh.write(MATCH)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = NetgenLvsRunner(a, "mixed", b, "mixed", use_nix=False).run()
    assert result.clean is True
    assert result.device_counts == (2, 2)


# What Netgen 1.5.316 writes after "Final result: ", captured from small netlists.
FINAL = [
    ("Circuits match uniquely.\n.\n", "clean"),
    ("Circuits match uniquely.\nProperty errors were found.\n\nThe following cells had "
     "property errors:\n mixed\n", "mismatch"),
    ("Circuits match uniquely with port errors.\n", "mismatch"),
    ("Circuits match with 2 symmetries.\n", "mismatch"),
    ("Top level cell failed pin matching.\n", "mismatch"),
    ("Subcell(s) failed matching.\n", "mismatch"),
    ("Netlists do not match.\n", "mismatch"),
    ("Verify:  cell empty.spice has no elements and/or nodes.  Not checked.\n",
     "not checked"),
    ("\n", "not checked"),
]


@pytest.mark.parametrize("final,status", FINAL)
def test_final_result(final, status):
    r = parse_netgen("Netlists match uniquely.\nResolving symmetries by property value.\n"
                     "\nFinal result: " + final)
    assert r.status == status
    assert r.clean is {"clean": True, "mismatch": False, "not checked": None}[status]


@pytest.mark.parametrize("report", ["", "Netlists match uniquely.\n"])
def test_a_report_without_final_result_is_not_checked(report):
    r = parse_netgen(report)
    assert r.clean is None and r.error


def test_run_that_writes_no_report_is_not_checked(tmp_path, monkeypatch):
    a = tmp_path / "a.spice"
    a.write_text("* a\n")
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(
        returncode=0, stdout="", stderr="Both cells are in the same netlist:  Cannot compare!"))
    r = NetgenLvsRunner(a, "m", a, "m", use_nix=False).run()
    assert r.clean is None and "Cannot compare" in r.error
    with pytest.raises(FileNotFoundError):
        NetgenLvsRunner(a, "m", tmp_path / "none", "m", use_nix=False).run()


def test_names_are_quoted_for_tcl(tmp_path):
    odd = tmp_path / "a [exit 3] $x;b.spice"
    cmd = NetgenLvsRunner(odd, "m", odd, "m", use_nix=False)._command("log")
    assert cmd[3] == "{%s} m" % odd.resolve()
    with pytest.raises(ValueError):
        NetgenLvsRunner(odd, "m}", odd, "m", use_nix=False)._command("log")


SPICE = """* t
.subckt mixed in out vss
R1 in out 1k
C1 out vss 1p
.ends
"""


@pytest.mark.skipif(shutil.which("netgen") is None, reason="netgen not on PATH")
@pytest.mark.parametrize("old,new,clean", [
    ("", "", True), ("1k", "9k", False), ("C1 out", "C1 in", False),
    ("out vss\nR", "out vss extra\nR", False), ("R1 in out 1k\nC1 out vss 1p\n", "", None),
])
def test_live(tmp_path, old, new, clean):
    a, b = tmp_path / "a [x] b.spice", tmp_path / "b.spice"
    a.write_text(SPICE)
    b.write_text(SPICE.replace(old, new) if old else SPICE)
    r = NetgenLvsRunner(a, "mixed", b, "mixed", use_nix=False).run()
    assert r.clean is clean, (r.verdict, r.error)
