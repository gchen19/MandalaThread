"""The MCP tools work inside one directory tree and nowhere else."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from captured_runs import unpack

from mandalathread.mcp_server import Problem, Workspace


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    return Workspace(root)


def test_root_comes_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("MANDALATHREAD_ROOT", str(tmp_path))
    assert Workspace.from_env().root == tmp_path.resolve()
    monkeypatch.delenv("MANDALATHREAD_ROOT")
    monkeypatch.chdir(tmp_path)
    assert Workspace.from_env().root == tmp_path.resolve()


def test_relative_paths_start_at_the_root_not_at_the_cwd(ws, tmp_path, monkeypatch):
    (ws.root / "design").mkdir()
    monkeypatch.chdir(tmp_path)
    assert ws.path("design") == ws.root / "design"
    assert ws.path(ws.root / "design") == ws.root / "design"


@pytest.mark.parametrize("value", ["/etc", "..", "design/../../x", "~"])
def test_outside_is_refused(ws, value):
    with pytest.raises(Problem, match="outside the workspace"):
        ws.path(value)


def test_symlinks_do_not_lead_out(ws, tmp_path):
    outside = unpack("clean", tmp_path / "elsewhere" / "RUN_1")
    (ws.root / "link").symlink_to(outside)
    with pytest.raises(Problem, match="outside the workspace"):
        ws.path("link")
    # nor through a run that is found by looking around
    (ws.root / "runs").mkdir()
    (ws.root / "runs" / "RUN_1").symlink_to(outside)
    with pytest.raises(Problem, match="outside the workspace"):
        ws.run(".")


@pytest.mark.parametrize("root", ["/", "HOME", "PARENT"])
def test_a_root_that_is_too_wide_answers_nothing(root, tmp_path, monkeypatch):
    home = tmp_path / "home" / "me"
    home.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    ws = Workspace({"HOME": home, "PARENT": home.parent}.get(root, root))
    with pytest.raises(Problem, match="MANDALATHREAD_ROOT"):
        ws.path(home / "design")
    (home / "design").mkdir()
    assert Workspace(home / "design").path(".") == home / "design"


def test_missing_things_are_named(ws):
    with pytest.raises(Problem, match="There is no nope"):
        ws.path("nope")
    with pytest.raises(Problem, match="no LibreLane run"):
        ws.run(".")


def test_reading_a_run_writes_nothing(ws, tmp_path, monkeypatch):
    """Not even an empty cache directory: the home directory may be read-only."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    run = unpack("clean", ws.root / "runs" / "R")
    assert ws.run("runs/R") == run
    assert not (tmp_path / "cache").exists()


def test_runs_are_found_in_a_project_with_many_designs(ws):
    for i, name in enumerate(("a", "b")):
        run = unpack("placement_abort", ws.root / "designs" / name / "runs" / "RUN_1")
        os.utime(run / "flow.log", (i, i))
    unpack("placement_abort", ws.root / ".hidden" / "runs" / "RUN_1")

    def found():
        return [str(p.relative_to(ws.root)) for p in ws.all_runs(ws.root)]

    assert found() == ["designs/b/runs/RUN_1", "designs/a/runs/RUN_1"]
    # a run at the top does not hide those further down
    os.utime(unpack("placement_abort", ws.root / "runs" / "R") / "flow.log", (9, 9))
    assert found() == ["runs/R", "designs/b/runs/RUN_1", "designs/a/runs/RUN_1"]
    # and one link that leads out does not hide the rest
    (ws.root / "runs" / "out").symlink_to(
        unpack("clean", ws.root.parent / "elsewhere"))
    assert len(found()) == 3
