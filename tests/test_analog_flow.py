import subprocess
from types import SimpleNamespace

from mandalathread.analog.flow import SpiceRunner
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec

NGSPICE_OUT = """\
gain_db = 45.0
power_w = 5.0e-04
"""


def test_command_wraps_ngspice_in_nix_by_default(tmp_path):
    nl = tmp_path / "ota.spice"
    nl.write_text("* netlist\n.end\n")
    r = SpiceRunner(netlist_path=nl)
    cmd = r._command()
    assert cmd[:4] == ["nix", "shell", "nixpkgs#ngspice", "--command"]
    assert cmd[4] == "ngspice" and "-b" in cmd
    assert str(nl) in cmd


def test_command_direct_without_nix(tmp_path):
    nl = tmp_path / "ota.spice"
    nl.write_text("* netlist\n.end\n")
    cmd = SpiceRunner(netlist_path=nl, use_nix=False)._command()
    assert cmd[0] == "ngspice"
    assert cmd[1] == "-b"


def test_run_ingests_stubbed_simulator(tmp_path, monkeypatch):
    nl = tmp_path / "ota.spice"
    nl.write_text("* netlist\n.end\n")
    spec = AnalogSpec(
        name="ota",
        metrics={
            "gain_db": MetricSpec("gain_db", Direction.MIN, limit=40.0, unit="dB"),
            "power_w": MetricSpec("power_w", Direction.MAX, limit=1e-3, unit="W"),
        },
    )

    def fake_run(cmd, capture_output, text, cwd=None):
        return SimpleNamespace(returncode=0, stdout=NGSPICE_OUT, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    r = SpiceRunner(netlist_path=nl, spec=spec, pdk="ihp-sg13g2", analysis="ac")
    result = r.run(corner="tt")
    assert result.clean is True
    assert result.provenance.corner == "tt"
    assert result.provenance.pdk == "ihp-sg13g2"
    assert result.provenance.analysis == "ac"
    assert result.measurements["gain_db"].value == 45.0
