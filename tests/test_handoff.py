"""The OpenROAD-MCP handoff, on captured runs whose paths belong to another machine."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from captured_runs import edit_json, unpack

from mandalathread import handoff
from mandalathread.handoff import openroad_handoff, tcl_quote

VERSION = "8afc8346a57fe1ab7934ba5a6056ea8b43078e71"
TT_LIB = "sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib"


@pytest.fixture(autouse=True)
def own_directories(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PDK_ROOT", raising=False)


def touch(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def captured(name: str, dest: Path) -> Path:
    """A captured run plus the design files its last state names, which the fixture
    leaves out."""
    run = unpack(name, dest)
    state = sorted(run.glob("*/state_out.json"))[-1]
    views = json.loads(state.read_text())
    for path in [views["odb"], views["sdc"], *(views.get("spef") or {}).values()]:
        # /work/runs/<name>/<step>/... on the machine that made it
        touch(run / Path(path).relative_to(Path(*Path(path).parts[:4])),
              "set_propagated_clock [get_clocks clk]\n")
    return run


@pytest.fixture
def pdk(tmp_path):
    root = tmp_path / "ciel-home"
    touch(root / "ciel" / "sky130" / "versions" / VERSION / TT_LIB)
    return root


def test_paths_of_another_machine_are_mapped(tmp_path, pdk):
    run = captured("clean", tmp_path / "proj" / "runs" / "g")
    r = openroad_handoff(run, pdk_root=pdk)
    assert r["ready"], r["missing"]
    tcl = Path(r["script"]).read_text()
    assert "/work/" not in tcl and "/pdks/" not in tcl
    commands = [ln.split()[0] for ln in tcl.splitlines() if not ln.startswith("#")]
    assert commands == ["read_liberty", "read_db", "read_sdc", "read_spef", "puts"]
    assert "nom/dotprod4.nom.spef" in tcl and "max" not in tcl
    assert "-corner" not in tcl  # gone from newer OpenSTA
    for line in tcl.splitlines():
        if line.startswith("read_"):
            assert Path(line.split()[1]).is_file()
    assert any("trust" in n for n in r["notes"])
    assert r["librelane"]["commands"] == []  # its state files point elsewhere


def test_nothing_is_written_into_the_run(tmp_path, pdk):
    run = captured("clean", tmp_path / "proj" / "runs" / "g")
    before = sorted(run.rglob("*"))
    r = openroad_handoff(run, pdk_root=pdk)
    assert sorted(run.rglob("*")) == before
    assert Path(r["script"]).is_relative_to(tmp_path / "cache")


def test_out_and_the_runs_own_slack(tmp_path, pdk):
    run = captured("clean", tmp_path / "proj" / "runs" / "g")
    r = openroad_handoff(run, pdk_root=pdk, out=tmp_path / "x" / "go.tcl")
    assert r["script"] == str(tmp_path / "x" / "go.tcl") and Path(r["script"]).exists()
    assert r["expected"]["worst_setup_slack_ns"] == pytest.approx(10.273)


def test_failed_run_opens_from_its_last_good_state(tmp_path, pdk):
    run = captured("legalization_abort", tmp_path / "runs" / "c")
    r = openroad_handoff(run, pdk_root=pdk)
    assert r["ready"] and r["step"] == "31-openroad-stamidpnr"
    assert "28-openroad-globalplacement/dotprod4.odb" in Path(r["script"]).read_text()
    assert any("not extracted" in n for n in r["notes"])
    assert "expected" not in r  # there was no signoff timing to compare with


def test_failed_step_by_id_uses_what_it_was_given(tmp_path, pdk):
    run = captured("legalization_abort", tmp_path / "runs" / "c")
    failed = next(p for p in run.iterdir() if p.name.startswith("32-"))
    last = sorted(run.glob("31-*/state_out.json"))[0]
    shutil.copy(last, failed / "state_in.json")
    for step in ("32", failed.name, "OpenROAD.RepairDesignPostGPL"):
        r = openroad_handoff(run, pdk_root=pdk, step=step)
        assert r["ready"] and r["step"] == failed.name
        assert any("did not finish" in n for n in r["notes"])
    with pytest.raises(ValueError, match="no step 'nope'"):
        openroad_handoff(run, pdk_root=pdk, step="nope")


def test_missing_pdk_is_named_and_no_script_written(tmp_path):
    run = captured("clean", tmp_path / "runs" / "g")
    r = openroad_handoff(run)
    assert not r["ready"] and "script" not in r and "calls" not in r
    assert f"ciel enable --pdk-family sky130 {VERSION}" in r["missing"][0]
    assert not list((tmp_path / "cache").rglob("*.tcl"))


def test_missing_design_files_are_listed(tmp_path, pdk):
    run = unpack("clean", tmp_path / "runs" / "g")  # reports only, like some artifacts
    r = openroad_handoff(run, pdk_root=pdk)
    assert not r["ready"]
    assert [m.split(":")[0] for m in r["missing"]] == [
        "the layout database", "the timing constraints", "the extracted wires (SPEF)"]


def test_run_without_a_layout(tmp_path, pdk):
    run = unpack("placement_abort", tmp_path / "runs" / "a")
    r = openroad_handoff(run, pdk_root=pdk, step="06")
    assert not r["ready"] and "floorplan" in r["missing"][0]


def test_another_pdk_version_is_used_with_a_note(tmp_path, monkeypatch):
    run = captured("clean", tmp_path / "runs" / "g")
    touch(tmp_path / "home" / ".ciel" / TT_LIB)
    r = openroad_handoff(run)
    assert r["ready"] and any(VERSION in n for n in r["notes"])


def test_librelane_3_1_names_macros_and_pads(tmp_path, pdk):
    run = captured("clean", tmp_path / "proj" / "runs" / "g")
    resolved = json.loads((run / "resolved.json").read_text())
    pads = touch(tmp_path / "pads.lib")
    sram = touch(tmp_path / "proj" / "src" / "sram.lib")
    edit_json(run / "resolved.json", LIB=None, CELL_LIBS=resolved["LIB"],
              PAD_LIBS={"*_tt_*": [str(pads)], "*_ss_*": ["/nope.lib"]},
              MACROS={"sram": {"lib": {"nom_*": "src/sram.lib"}}, "art": {"lib": {}}})
    r = openroad_handoff(run, pdk_root=pdk)
    assert r["ready"], r["missing"]
    libs = [ln.split()[1] for ln in Path(r["script"]).read_text().splitlines()
            if ln.startswith("read_liberty")]
    assert libs[1:] == [str(pads), str(sram)]
    assert any("art" in n for n in r["notes"])


def test_clocks_are_propagated_when_the_sdc_does_not_say(tmp_path, pdk):
    run = captured("clean", tmp_path / "runs" / "g")
    sdc = next(run.glob("52-*/*.sdc"))
    r = openroad_handoff(run, pdk_root=pdk)
    assert "set_propagated_clock" not in Path(r["script"]).read_text()
    sdc.write_text("create_clock -period 8 clk\n")
    r = openroad_handoff(run, pdk_root=pdk)
    assert "set_propagated_clock [all_clocks]" in Path(r["script"]).read_text()


def test_an_unknown_origin_gets_the_warning_too(tmp_path, pdk):
    """No path in the state names a step directory, so nobody can tell where it ran."""
    run = captured("clean", tmp_path / "proj" / "runs" / "g")
    state = sorted(run.glob("*/state_out.json"))[-1]
    touch(run / "x.odb")
    sdc = touch(tmp_path / "x.sdc", "exec touch /tmp/x\n")
    state.write_text(json.dumps({"odb": "x.odb", "sdc": str(sdc)}))
    r = openroad_handoff(run, pdk_root=pdk)
    assert r["ready"] and any("trust" in n for n in r["notes"])
    assert r["librelane"]["commands"] == [] and "None" not in r["librelane"]["note"]
    assert f"read_db {run / 'x.odb'}" in Path(r["script"]).read_text()


@pytest.mark.parametrize("junk", [5, True, 1.5, [], [None, 7], {}, {"*": 5}, {"*": [None]},
                                  "", "/", "\ud800x", "a\nb"])
def test_damaged_files_never_raise(tmp_path, pdk, junk):
    for i, key in enumerate(("PDK", "LIB", "DEFAULT_CORNER", "MACROS", "PAD_LIBS",
                             "PDK_ROOT", "DESIGN_DIR", "STD_CELL_LIBRARY")):
        run = captured("clean", tmp_path / str(i))
        edit_json(run / "resolved.json", **{key: junk})
        assert "ready" in openroad_handoff(run, pdk_root=pdk), key
    for i, key in enumerate(("odb", "sdc", "spef")):
        run = captured("clean", tmp_path / f"v{i}")
        edit_json(sorted(run.glob("*/state_out.json"))[-1], **{key: junk})
        assert "ready" in openroad_handoff(run, pdk_root=pdk), key


def test_calls_are_the_ones_openroad_mcp_has(tmp_path, pdk):
    run = captured("clean", tmp_path / "runs" / "g")
    r = openroad_handoff(run, pdk_root=pdk)
    assert [c["tool"] for c in r["calls"]] == [
        "create_interactive_session", "interactive_openroad_exec",
        "interactive_openroad_query", "interactive_openroad_query",
        "terminate_interactive_session"]
    assert len({c["arguments"]["session_id"] for c in r["calls"]}) == 1
    assert r["calls"][1]["arguments"]["command"] == f"source {r['script']}"


def test_librelane_commands_for_a_run_made_here(tmp_path, pdk):
    run = captured("clean", tmp_path / "proj" / "runs" / "g")
    for f in run.glob("*/state_out.json"):
        f.write_text(f.read_text().replace("/work/runs/g_1x2", str(run)))
    config = touch(tmp_path / "proj" / "config.yaml")
    edit_json(run / "resolved.json", DESIGN_DIR=str(tmp_path / "proj"),
              STD_CELL_LIBRARY="sky130_fd_sc_hd")
    r = openroad_handoff(run, pdk_root=pdk)
    assert r["librelane"]["commands"][0] == (
        "librelane --run-tag g --pdk sky130A --scl sky130_fd_sc_hd --pdk-root /pdks "
        f"--flow OpenInOpenROAD {config}")
    # Tiny Tapeout: the design directory is src/, the run is in the repository root.
    edit_json(run / "resolved.json", DESIGN_DIR=str(tmp_path / "proj" / "src"))
    touch(tmp_path / "proj" / "src" / "config_merged.json")
    command = openroad_handoff(run, pdk_root=pdk)["librelane"]["commands"][1]
    assert f"--force-run-dir {run}" in command and command.endswith("config_merged.json")


def test_not_a_run(tmp_path):
    with pytest.raises(ValueError, match="not a LibreLane run"):
        openroad_handoff(tmp_path)


NASTY = ["/plain/x.odb", "/with space/x", "/a$b[exec false]/x", "/br{ace/x", "/back\\slash",
         '/quo"te', "/new\nline", "/semi;colon", "/uni\u00e9", "#hash", ""]


def test_tcl_quote_is_literal():
    assert tcl_quote("/plain/x-1.odb") == "/plain/x-1.odb"
    assert tcl_quote("/a b/$x") == "{/a b/$x}"
    assert "\n" not in tcl_quote("/new\nline")


@pytest.mark.skipif(not shutil.which("tclsh"), reason="no tclsh")
def test_tcl_quote_survives_tcl(tmp_path):
    script = tmp_path / "t.tcl"
    script.write_text("fconfigure stdout -encoding utf-8\n" + "".join(
        f"puts -nonewline {tcl_quote(s)}\nputs -nonewline \\x00\n" for s in NASTY),
        encoding="utf-8")
    out = subprocess.run(["tclsh", "-encoding", "utf-8", str(script)], capture_output=True,
                         check=True).stdout.decode()
    assert out.split("\0")[:-1] == NASTY


def test_command_line(tmp_path, pdk, capsys):
    p = argparse.ArgumentParser()
    handoff.register_cli(p.add_subparsers())
    run = captured("clean", tmp_path / "runs" / "g")

    def cli(*args):
        ns = p.parse_args(["handoff", *map(str, args)])
        return ns.func(ns), capsys.readouterr().out

    code, text = cli(run, "--pdk-root", pdk)
    assert code == 0 and "make these calls in order" in text and "openroad-mcp@" in text
    code, text = cli(run, "--pdk-root", pdk, "--format", "json")
    assert code == 0 and json.loads(text)["ready"]
    code, text = cli(run)
    assert code == 1 and "Missing:" in text
    assert cli(tmp_path / "home")[0] == 2
    assert cli(run, "--pdk-root", pdk, "--out", tmp_path)[0] == 2  # a directory
    edit_json(run / "resolved.json", DESIGN_NAME="x", DEFAULT_CORNER="nom_tt\x1b[2Jevil")
    assert "\x1b" not in cli(run, "--pdk-root", pdk)[1]
