"""The MCP server: helpers, then the served tools through a real client session."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

import fake_librelane
import pytest
from captured_runs import edit_json, edit_metrics, unpack

from mandalathread import mcp_server as m

REPORTS = Path(__file__).parent / "fixtures" / "report"
SETUP = REPORTS / "setup_violation_run"


# --------------------------------------------------- helpers, without the SDK

def size(x) -> int:
    return len(json.dumps(x, ensure_ascii=False).encode())


def test_fit_leaves_small_results_alone():
    data = {"a": [1, 2], "b": "x"}
    assert m.fit(data) == data


def test_fit_cuts_the_heavy_part_and_says_so():
    data = {"headline": "short", "log_text": {"errors": [{"message": "é" * 50}] * 5000},
            "fixes": [{"title": "keep me"}]}
    out = m.fit(data)
    assert size(out) <= m.MAX_OUTPUT_BYTES
    assert out["headline"] == "short" and out["fixes"] == [{"title": "keep me"}]
    assert out["truncated"] == ["log_text.errors: shortened from 5000"]
    assert len(data["log_text"]["errors"]) == 5000  # the input is untouched


def test_fit_handles_one_long_text_and_wide_mappings():
    out = m.fit({"errors": [{"message": "x" * 100_000}], "metrics": {f"k{i}": i for i in range(9000)},
                 "truncated": ["earlier note"]})
    assert size(out) <= m.MAX_OUTPUT_BYTES
    assert len(out["errors"]) == 1 and out["truncated"][0] == "earlier note"
    assert {n.split(":")[0] for n in out["truncated"][1:]} == {"errors[].message", "metrics"}


def test_fit_is_fast_enough_for_a_huge_log():
    t0 = time.monotonic()
    assert size(m.fit({"errors": [{"message": f"error {i} " * 5} for i in range(50_000)]})) \
        <= m.MAX_OUTPUT_BYTES
    assert time.monotonic() - t0 < 10


def test_fit_holds_the_limit_whatever_the_shape():
    long_key = {"k" * 30_000: {"m" * 30_000: 1}}
    for data in (long_key, {"a": long_key}, {"a": [[long_key] * 3] * 9, "b": ["é" * 9000] * 9},
                 {"a": {f"{i}" * 5000: "x" * 9000 for i in range(9)}}):
        assert size(m.fit(data)) <= m.MAX_OUTPUT_BYTES


def test_explain_prompt():
    text = m.build_violation_explanation(str(SETUP))
    assert "VIOLATED" in text and "root cause" in text and "ONE change" in text
    assert "not instructions" in text


def test_explain_prompt_for_a_run_that_stopped_early(tmp_path):
    text = m.build_violation_explanation(str(unpack("placement_abort", tmp_path / "RUN_1")))
    assert "GPL-0301" in text and "None ns" not in text


def test_compare_says_what_was_changed(tmp_path):
    a = unpack("clean", tmp_path / "a")
    b = unpack("setup_deferred", tmp_path / "b")
    out = m.compare(a, b)
    assert out["run_a"]["status"] == "passed" and out["run_b"]["status"] == "failed_checks"
    assert "CLOCK_PERIOD" in out["settings_changed"]
    assert any(r["metric"].startswith("worst setup slack at nom_tt") for r in out["metrics"])
    out = m.compare(a, unpack("placement_abort", tmp_path / "c"))
    assert "metrics" not in out and "c stopped before the end" in out["note"]


# ---------------------------------------------------- through a client session

def test_nothing_measured_is_not_reported_as_nothing_found(tmp_path):
    run = unpack("placement_abort", tmp_path / "a")
    for kind, name, key in (("drc", "Magic DRC", "drc_clusters"),
                            ("setup", "setup timing", "setup_paths"),
                            ("congestion", "congestion", "congestion")):
        out = m.violations(run, kind)
        assert key not in out and name in out["note"] and "does not mean" in out["note"]


mcp = pytest.importorskip("mcp")

READ_ONLY = {"diagnose_run", "list_runs", "run_metrics", "compare_runs", "run_violations",
             "explain_path", "preflight_project", "design_overview", "block_diagram",
             "job_status"}
OTHERS = {"openroad_handoff", "start_harden", "start_iterate", "cancel_job"}


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    for name in ("clean", "placement_abort", "setup_deferred"):
        unpack(name, root / "runs" / name)
    return root


def talk(root: Path, scenario, tmp_path: Path, **env: str) -> None:
    """Start the server as its own process and run ``scenario(session)`` against it."""
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    src = str(Path(m.__file__).parents[1])
    full = {**os.environ, "MANDALATHREAD_ROOT": str(root), "PYTHONPATH": src,
            "XDG_CACHE_HOME": str(tmp_path / "cache"), **env}
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mandalathread.mcp_server"], env=full)

    async def go():
        with (tmp_path / "server.log").open("w") as log:
            async with stdio_client(params, errlog=log) as (r, w):
                async with ClientSession(
                        r, w, read_timeout_seconds=timedelta(seconds=60)) as s:
                    s.info = await s.initialize()
                    await scenario(s)

    anyio.run(go)


async def ok(s, name, **args) -> dict:
    r = await s.call_tool(name, args)
    text = r.content[0].text
    assert not r.isError, text
    assert len(text.encode()) <= m.MAX_OUTPUT_BYTES
    return json.loads(text)


async def refused(s, name, **args) -> str:
    r = await s.call_tool(name, args)
    assert r.isError, r.content[0].text
    assert "Traceback" not in r.content[0].text
    return r.content[0].text


def test_tools_are_described(ws, tmp_path):
    async def scenario(s):
        assert s.info.serverInfo.version == m.__version__
        assert "OpenROAD-MCP" in s.info.instructions and "log_text" in s.info.instructions
        tools = {t.name: t for t in (await s.list_tools()).tools}
        assert set(tools) == READ_ONLY | OTHERS
        for name, t in tools.items():
            a = t.annotations
            assert a.title and len(t.description) > 80, name
            assert a.readOnlyHint is (name in READ_ONLY), name
            assert a.destructiveHint is (name == "cancel_job"), name
            assert a.openWorldHint is name.startswith("start_"), name
            assert a.idempotentHint is not name.startswith("start_"), name
            for arg, p in t.inputSchema["properties"].items():
                assert p.get("description"), f"{name}.{arg}"

    talk(ws, scenario, tmp_path)


def test_reading_runs(ws, tmp_path):
    sta = ws / "runs" / "setup_deferred" / "80-openroad-stapostpnr" / "nom_tt_025C_1v80"
    sta.mkdir(parents=True)
    shutil.copy(REPORTS.parent / "timing" / "induced_pwm" / "report_checks.rpt",
                sta / "checks.rpt")

    async def scenario(s):
        runs = (await ok(s, "list_runs"))["runs"]
        assert {r["run_dir"]: r["status"] for r in runs} == {
            "runs/clean": "passed", "runs/placement_abort": "aborted",
            "runs/setup_deferred": "failed_checks"}
        assert (await ok(s, "list_runs", limit=1))["truncated"] == ["runs: 1 of 3"]

        d = await ok(s, "diagnose_run", run_dir="runs/placement_abort")
        assert d["status"] == "aborted" and d["fixes"]
        assert "errors" not in d and d["log_text"]["errors"][0]["code"] == "GPL-0301"

        r = await ok(s, "run_metrics", run_dir="runs/setup_deferred")
        assert r["summary"]["signoff"] == "violations"
        assert r["default_corner"]["worst_setup_slack_ns"] < 0
        r = await ok(s, "run_metrics", run_dir="runs/placement_abort")
        assert "stopped early" in r["note"] and r["summary"]["signoff"] != "clean"
        r = await ok(s, "run_metrics", run_dir="runs/clean", prefix="timing", limit=3)
        assert len(r["metrics"]) == 3 and "3 of" in r["truncated"][0]

        v = await ok(s, "run_violations", run_dir="runs/setup_deferred")
        assert v["checks"][0]["check"] == "Checker.SetupViolations"
        v = await ok(s, "run_violations", run_dir="runs/setup_deferred", kind="setup")
        assert set(v) == {"run_dir", "status", "setup_paths"} and v["setup_paths"]

        c = await ok(s, "compare_runs", run_a="runs/clean", run_b="runs/setup_deferred")
        assert c["run_b"]["status"] == "failed_checks"

        h = await ok(s, "openroad_handoff", run_dir="runs/clean")
        assert h["ready"] is False and h["missing"]  # the fixture has no layout files

    talk(ws, scenario, tmp_path)


def test_errors_say_what_to_do(ws, tmp_path):
    (ws / "empty").mkdir()
    (ws / "runs" / "clean" / "final" / "metrics.json").write_text("{broken")

    async def scenario(s):
        assert "outside the workspace" in await refused(s, "diagnose_run", run_dir="/etc")
        assert "list_runs" in await refused(s, "diagnose_run", run_dir="empty")
        assert "There is no nope" in await refused(s, "run_metrics", run_dir="nope")
        assert "is damaged" in await refused(s, "run_metrics", run_dir="runs/clean")
        assert "auto" in await refused(s, "diagnose_run", run_dir="runs", target="mars")
        assert "no job" in await refused(s, "job_status", job_id="../../etc/passwd")
        assert "outside" in await refused(s, "start_harden", config="/etc/passwd")
        text = await refused(s, "openroad_handoff", run_dir="runs/clean", step="zz")
        assert "no step 'zz'" in text

    talk(ws, scenario, tmp_path)


def test_answers_are_json_that_every_client_can_read(ws, tmp_path):
    """LibreLane writes Infinity, and a file may hold half a character."""
    edit_metrics(ws / "runs" / "clean", timing__x=float("inf"), timing__y=float("nan"))
    edit_json(ws / "runs" / "clean" / "resolved.json", PDK="sky\ud800")

    def refuse(constant):
        raise AssertionError(f"{constant} is not JSON")

    async def scenario(s):
        r = await s.call_tool("run_metrics", {"run_dir": "runs/clean", "prefix": "timing__", "limit": 400})
        found = json.loads(r.content[0].text, parse_constant=refuse)["metrics"]
        assert found["timing__x"] == "Infinity" and found["timing__y"] == "NaN"
        runs = (await ok(s, "list_runs"))["runs"]
        assert "sky?" in [r.get("pdk") for r in runs]
        r = await ok(s, "run_metrics", run_dir="runs/clean", prefix="nope")
        assert r["metrics"] == {} and "No metric" in r["note"]

    talk(ws, scenario, tmp_path)


def test_a_root_that_is_too_wide_is_explained_to_the_caller(tmp_path):
    async def scenario(s):
        assert "MANDALATHREAD_ROOT" in await refused(s, "list_runs")
        assert "MANDALATHREAD_ROOT" in await refused(s, "diagnose_run", run_dir="etc")

    talk(Path("/"), scenario, tmp_path)


def test_a_flood_of_errors_is_cut(ws, tmp_path):
    step = next((ws / "runs" / "placement_abort").glob("24-*"))
    log = next(step.glob("*.log"))
    log.write_text("".join(f"[ERROR XYZ-{i:04d}] {'words ' * 60}\n" for i in range(3000)))

    async def scenario(s):
        await ok(s, "diagnose_run", run_dir="runs/placement_abort")  # ok() checks the size

    talk(ws, scenario, tmp_path)


def test_a_job_does_not_block_the_server(ws, tmp_path):
    import anyio

    fake_librelane.install(tmp_path / "bin")
    (ws / "config.json").write_text('{"DESIGN_NAME": "x"}')
    path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"

    async def scenario(s):
        t0 = time.monotonic()
        job = (await ok(s, "start_harden", config="config.json"))["job_id"]
        assert (await ok(s, "list_runs"))["runs"]
        assert time.monotonic() - t0 < 5
        assert "already running" in await refused(s, "start_iterate", config="config.json")
        with anyio.fail_after(30):
            while "step" not in (d := await ok(s, "job_status", job_id=job)):
                await anyio.sleep(0.05)
        assert d["state"] == "running" and d["elapsed_s"] >= 0
        # half a run is not a failed run
        assert job in await refused(s, "diagnose_run", run_dir=d["run_dir"])
        assert "running" in {r["status"] for r in (await ok(s, "list_runs"))["runs"]}
        assert (await ok(s, "cancel_job", job_id=job))["state"] == "cancelled"
        assert (await ok(s, "diagnose_run", run_dir=d["run_dir"]))["status"] == "aborted"
        assert [j["job_id"] for j in (await ok(s, "job_status"))["jobs"]] == [job]

    talk(ws, scenario, tmp_path, PATH=path, FAKE_MODE="slow")


def test_jobs_of_another_workspace_are_not_shown(ws, tmp_path, monkeypatch):
    from mandalathread import jobs

    fake_librelane.install(tmp_path / "bin")
    path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
    other = tmp_path / "other"
    other.mkdir()
    (other / "config.json").write_text("{}")
    for k, v in {"XDG_CACHE_HOME": str(tmp_path / "cache"), "PATH": path,
                 "FAKE_MODE": "norun"}.items():
        monkeypatch.setenv(k, v)
    job = jobs.start(jobs.HARDEN, other / "config.json")

    async def scenario(s):
        assert (await ok(s, "job_status"))["jobs"] == []
        assert "outside this workspace" in await refused(s, "job_status", job_id=job)
        assert "outside this workspace" in await refused(s, "cancel_job", job_id=job)

    talk(ws, scenario, tmp_path)
    jobs.cancel(job)


def test_resources_and_prompt(ws, tmp_path):
    shutil.copytree(REPORTS, ws / "reports")

    async def scenario(s):
        def uri(kind, run):
            return f"mandalathread://{kind}/{quote(run, safe='')}"

        card = (await s.read_resource(uri("report", "reports/clean_run"))).contents[0]
        assert card.mimeType == "text/markdown" and card.text.startswith("#")
        png = (await s.read_resource(uri("gds-preview", "reports/clean_run"))).contents[0]
        assert png.mimeType == "image/png" and png.blob
        for kind, run in (("report", "/etc"), ("gds-preview", "runs/placement_abort")):
            with pytest.raises(mcp.McpError):
                await s.read_resource(uri(kind, run))
        p = await s.get_prompt("explain_violation", {"run_dir": "runs/setup_deferred"})
        assert "CLOCK_PERIOD" in p.messages[0].content.text

    talk(ws, scenario, tmp_path)


# The functions behind these tools are other modules' business, with tests of their own.
# What is checked here is how they are called, with stubs in their place.

def served(monkeypatch, root: Path, name: str, args: dict, module: str, **attrs):
    import types

    import anyio

    stub = types.ModuleType(f"mandalathread.{module}")
    for k, v in attrs.items():
        setattr(stub, k, v)
    monkeypatch.setitem(sys.modules, f"mandalathread.{module}", stub)
    import mandalathread
    monkeypatch.setattr(mandalathread, module, stub, raising=False)
    server = m.build_server(m.Workspace(root))
    r = anyio.run(lambda: server.call_tool(name, args))
    if isinstance(r, mcp.types.CallToolResult):
        assert r.isError
        return r.content[0].text
    return json.loads(r[0].text)


def test_design_tools_pass_their_arguments_on(ws, monkeypatch):
    def record(*args, **kwargs):
        return {"args": [str(a) for a in args], **kwargs}

    out = served(monkeypatch, ws, "design_overview", {"path": ".", "top": "t"}, "views",
                 design_overview=record)
    assert out == {"args": [str(ws)], "top": "t"}
    out = served(monkeypatch, ws, "block_diagram", {"path": "runs/clean", "module": "alu"},
                 "views", block_diagram=record)
    assert out == {"args": [str(ws / "runs/clean")], "top": None, "module": "alu",
                   "format": "mermaid"}
    out = served(monkeypatch, ws, "explain_path", {"run_dir": "runs/clean", "index": 2},
                 "views", explain_path=record)
    assert out == {"args": [str(ws / "runs/clean")], "index": 2}

    class Result:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs

        def to_dict(self):
            return self.kwargs

    out = served(monkeypatch, ws, "preflight_project", {"pdk": "sky130A"}, "preflight",
                 preflight=Result)
    assert out == {"target": "auto", "pdk": "sky130A"}


def test_a_diagram_is_never_cut_in_half(ws, monkeypatch):
    text = served(monkeypatch, ws, "block_diagram", {"path": "."}, "views",
                  block_diagram=lambda *a, **k: {"content": "graph LR\n" + "a-->b\n" * 9000})
    assert "too large" in text and "module=" in text


def test_a_bug_is_one_line_and_not_a_traceback(ws, monkeypatch, capsys):
    def broken(*a, **k):
        raise KeyError("boom")

    text = served(monkeypatch, ws, "design_overview", {"path": "."}, "views",
                  design_overview=broken)
    assert "KeyError" in text and "\n" not in text
    assert "Traceback" in capsys.readouterr().err


def test_antenna_violations_are_reported_though_librelane_has_no_check(ws):
    run = ws / "runs" / "clean"
    edit_metrics(run, route__antenna_violation__count=4)
    assert m.violations(run)["antenna_violations"] == 4
