"""Tests for mixed-signal Netgen LVS ingest (A-track A3) — CI-safe, no Netgen.

Feeds captured Netgen `-batch lvs` output to the parser (the same raw-text→typed-model
contract the rest of MandalaThread uses), and exercises the runner with a stubbed Netgen.
"""

import subprocess
from types import SimpleNamespace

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

    def fake_run(cmd, cwd, capture_output, text):
        # Netgen writes the report to the logfile (the last command arg); emulate it.
        logfile = cmd[-1]
        with open(logfile, "w") as fh:
            fh.write(MATCH)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = NetgenLvsRunner(a, "mixed", b, "mixed", use_nix=False).run()
    assert result.clean is True
    assert result.device_counts == (2, 2)
