"""Workspace confinement and the gate allowlist of mandalathread-mcp.

Only main() turns these on, so each test sets them and monkeypatch restores
them; every other test calls the server unconfined.
"""
from __future__ import annotations

import os

import anyio
import pytest

from mandalathread import mcp_server as m


@pytest.fixture
def confined(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(m, "WORKSPACE_ROOT", root.resolve())
    monkeypatch.setattr(m, "GATE_REPOS", frozenset({"me/my-tt-tile"}))
    return root


class TestConfigure:
    def test_defaults_to_cwd_and_no_repos(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(m, "WORKSPACE_ROOT", None)
        monkeypatch.setattr(m, "GATE_REPOS", None)
        m.configure({})
        assert m.WORKSPACE_ROOT == tmp_path.resolve()
        assert m.GATE_REPOS == frozenset()

    def test_env(self, tmp_path, monkeypatch):
        monkeypatch.setattr(m, "WORKSPACE_ROOT", None)
        monkeypatch.setattr(m, "GATE_REPOS", None)
        m.configure({"MANDALATHREAD_ROOT": str(tmp_path),
                     "MANDALATHREAD_GATE_REPOS": "Me/A, me/b ,"})
        assert m.WORKSPACE_ROOT == tmp_path.resolve()
        assert m.GATE_REPOS == frozenset({"me/a", "me/b"})

    def test_star_disables_paths(self, monkeypatch):
        monkeypatch.setattr(m, "WORKSPACE_ROOT", None)
        m.configure({"MANDALATHREAD_ROOT": "*"})
        assert m.WORKSPACE_ROOT is None


class TestPaths:
    def test_unconfined_by_default(self):
        assert m.WORKSPACE_ROOT is None
        m.check_inside_workspace({"run_dir": "/etc"})

    def test_inside_passes(self, confined):
        m.check_inside_workspace({"run_dir": "runs/x", "out_dir": str(confined / "o")})

    @pytest.mark.parametrize("value", ["/etc", "../up", "~/.ssh"])
    def test_outside_refused(self, confined, value):
        with pytest.raises(m.OutsideWorkspace, match="outside the workspace"):
            m.check_inside_workspace({"run_dir": value})

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
    def test_symlink_escape_refused(self, confined, tmp_path):
        (confined / "link").symlink_to(tmp_path)
        with pytest.raises(m.OutsideWorkspace):
            m.check_inside_workspace({"config": "link/config.json"})

    def test_toolchain_paths_not_checked(self, confined):
        m.check_inside_workspace({"librelane_repo": "/opt/librelane",
                                  "pdk_root": "/opt/pdk"})

    def test_resource_path_checked(self, confined):
        with pytest.raises(m.OutsideWorkspace):
            m._resource_path("%2Fetc%2Fpasswd")
        assert m._resource_path("runs%2Fx").as_posix() == "runs/x"


class TestGate:
    def test_listed_repo_allowed(self, confined):
        assert m.gate_trigger_refusal("Me/My-TT-Tile", "gds.yaml", "main") is None

    def test_unlisted_repo_refused(self, confined):
        r = m.gate_trigger_refusal("someone/else", "gds.yaml", "main")
        assert r["ok"] is False and "MANDALATHREAD_GATE_REPOS" in r["error"]

    def test_served_with_no_list_refuses_all(self, confined, monkeypatch):
        monkeypatch.setattr(m, "GATE_REPOS", frozenset())
        assert "allowed: none" in m.gate_trigger_refusal("me/my-tt-tile", "gds.yaml", "main")["error"]

    @pytest.mark.parametrize("repo,wf,ref", [
        ("--help", "gds.yaml", "main"),
        ("me/my-tt-tile", "--ref=x", "main"),
        ("me/my-tt-tile", "gds.yaml", "-x"),
        ("me/my-tt-tile; rm", "gds.yaml", "main"),
        ("me/my-tt-tile", "gds.yaml", "main branch"),
    ])
    def test_malformed_args_refused(self, confined, repo, wf, ref):
        assert m.gate_trigger_refusal(repo, wf, ref)["ok"] is False


class TestServedTools:
    """The check runs inside the registered tools, not only in the helpers."""

    def test_tool_refuses_outside_path(self, confined):
        pytest.importorskip("mcp")
        server = m.build_server()
        with pytest.raises(Exception, match="outside the workspace"):
            anyio.run(lambda: server.call_tool("get_metrics", {"run_dir": "/etc"}))

    def test_trigger_refuses_unlisted_repo_without_running_gh(self, confined, monkeypatch):
        pytest.importorskip("mcp")
        called = []
        monkeypatch.setattr(m, "_run_gh", lambda argv, **k: called.append(argv) or {"ok": True})
        server = m.build_server()
        out = anyio.run(lambda: server.call_tool(
            "tt_gate_trigger", {"repo": "someone/else"}))
        assert called == []
        assert "MANDALATHREAD_GATE_REPOS" in str(out)

    def test_schema_keeps_parameters(self):
        pytest.importorskip("mcp")
        server = m.build_server()
        tools = {t.name: t for t in anyio.run(server.list_tools)}
        assert "run_dir" in tools["get_metrics"].inputSchema["properties"]
