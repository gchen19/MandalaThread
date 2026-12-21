"""Tests for the MCP surface (:mod:`mandalathread.mcp_server`), roadmap P4c.

The pure helpers (prompt text, ``gh`` argv builders) are tested without the MCP
SDK; the server wiring (resources, prompt, tools) is gated behind
``importorskip("mcp")`` so the suite still runs in a minimal env.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import quote

import pytest

from mandalathread.mcp_server import (
    build_violation_explanation,
    gh_dispatch_argv,
    gh_run_list_argv,
)

FIXTURES = Path(__file__).parent / "fixtures" / "report"
CLEAN = FIXTURES / "clean_run"
SETUP = FIXTURES / "setup_violation_run"


# --- pure helpers (no MCP SDK needed) --------------------------------------

def test_gh_run_list_argv():
    assert gh_run_list_argv("o/r")[:5] == ["gh", "run", "list", "--repo", "o/r"]
    argv = gh_run_list_argv("o/r", workflow="gds.yaml", limit=3)
    assert "--workflow" in argv and "gds.yaml" in argv and "3" in argv
    assert "--json" in argv  # structured output requested


def test_gh_dispatch_argv():
    assert gh_dispatch_argv("o/r", "gds.yaml", "main") == [
        "gh", "workflow", "run", "gds.yaml", "--repo", "o/r", "--ref", "main"
    ]


def test_explain_violation_prompt_for_setup_run():
    text = build_violation_explanation(str(SETUP))
    assert "root cause" in text
    assert "bounded config change" in text
    assert "VIOLATED" in text  # setup is violated in this fixture


def test_explain_violation_prompt_filters_kind_with_none_present():
    # a clean run filtered to antenna -> states there are no such violations
    text = build_violation_explanation(str(CLEAN), kind="antenna")
    assert "No signoff violations" in text


# --- MCP server wiring (needs the SDK) -------------------------------------

pytest.importorskip("mcp")


@pytest.fixture
def server():
    from mandalathread.mcp_server import build_server

    return build_server()


def _run(coro):
    return asyncio.run(coro)


def test_resources_prompt_and_tools_registered(server):
    tmpls = [t.uriTemplate for t in _run(server.list_resource_templates())]
    assert "mandalathread://report/{path}" in tmpls
    assert "mandalathread://gds-preview/{path}" in tmpls
    assert "explain_violation" in [p.name for p in _run(server.list_prompts())]
    tools = {t.name for t in _run(server.list_tools())}
    assert {"compare_runs", "tt_gate_status", "tt_gate_trigger"} <= tools


def test_report_resource_renders_markdown(server):
    uri = "mandalathread://report/" + quote(str(CLEAN), safe="")
    content = list(_run(server.read_resource(uri)))[0].content
    assert content.startswith("#")
    assert "Signoff scorecard" in content


def test_gds_preview_resource_returns_png_bytes(server):
    uri = "mandalathread://gds-preview/" + quote(str(CLEAN), safe="")
    c = list(_run(server.read_resource(uri)))[0]
    assert c.mime_type == "image/png"
    assert c.content[:8] == b"\x89PNG\r\n\x1a\n"  # PNG magic


def test_gds_preview_missing_render_raises(server, tmp_path):
    uri = "mandalathread://gds-preview/" + quote(str(tmp_path), safe="")
    with pytest.raises(Exception):
        _run(server.read_resource(uri))


def test_explain_violation_prompt_via_server(server):
    pr = _run(server.get_prompt("explain_violation", {"run_dir": str(SETUP)}))
    assert "root cause" in pr.messages[0].content.text
