"""MandalaThread MCP server (spec §5).

Exposes orchestration + introspection verbs as MCP tools that return **structured
objects**, not prose. The server is built lazily so importing this module does not
require the optional ``mcp`` dependency; ``main()`` raises a helpful error if it is
missing (``pip install 'mandalathread[mcp]'``).

Tool surface (house style mirrors SilkRoute/DriftPin):
  introspection — ``get_metrics``, ``get_violations``, ``classify_run``,
                  ``parse_verification``, ``parse_failures``, ``parse_coverage``,
                  ``mutate_config``, ``report``, ``compare_runs``,
                  ``propose_judgment``, ``pdk_profiles``, ``version``
  orchestration — ``harden``, ``iterate_flow``, ``optimize_flow``
  TT gate       — ``tt_gate_status``, ``tt_gate_trigger`` (best-effort, via ``gh``)
  resources     — ``mandalathread://report/{path}`` (report card),
                  ``mandalathread://gds-preview/{path}`` (layout PNG),
                  ``mandalathread://gds-overlay/{path}`` (hotspot/DRC overlay JSON)
  prompts       — ``explain_violation``, ``explain_failure``
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote

from . import __version__, ingest
from .config import mutate_config as _mutate_config
from .patterns import classify, match_recipes, pdk_recipe_warnings
from .verify import parse_coverage, parse_failures, parse_junit


def _resolve(run_dir: str, latest: bool) -> Path:
    return ingest.find_latest_run(run_dir) if latest else Path(run_dir)


# --- testable helpers (no MCP SDK needed) ----------------------------------
# Resource URIs carry a run-dir path; slashes are percent-encoded so they fit a
# single URI-template segment (``mandalathread://report/designs%2Fd%2Fruns%2FRUN_x``).
def _resource_path(encoded: str) -> Path:
    path = Path(unquote(encoded))
    check_inside_workspace({"path": str(path)}, {"path"})
    return path


# --- workspace confinement and the gate allowlist (release-safety review) ----
# The served tools take paths and repo names from whoever drives the server.
# When the server runs (main()), every path argument must resolve inside one
# workspace root, MANDALATHREAD_ROOT or the directory the server started in
# (MANDALATHREAD_ROOT=* turns this off), and tt_gate_trigger only dispatches to
# repos listed in MANDALATHREAD_GATE_REPOS. These are guard rails against a
# confused or steered agent, not a sandbox: harden and iterate_flow run the
# toolchain on the config you name, and verify_cmd is a shell command.

#: argument names that are paths into the user's work (toolchain locations
#: such as librelane_repo and pdk_root are deliberately not checked)
PATH_ARGS = frozenset({
    "run_dir", "run_a", "run_b", "results_xml", "coverage_json", "coverage",
    "vcd", "out_dir", "config", "verify_dir",
})

#: set by configure(); None means unconfined (library and test callers)
WORKSPACE_ROOT: Optional[Path] = None
#: set by configure(); repos tt_gate_trigger may dispatch to, lower-cased
GATE_REPOS: Optional[frozenset[str]] = None


class OutsideWorkspace(ValueError):
    """A served call named a path outside the workspace root."""


def configure(env: Optional[dict] = None) -> None:
    """Set the confinement from the environment, as main() does."""
    import os

    global WORKSPACE_ROOT, GATE_REPOS
    env = os.environ if env is None else env
    root = env.get("MANDALATHREAD_ROOT", "")
    WORKSPACE_ROOT = (None if root == "*"
                      else Path(root or os.getcwd()).expanduser().resolve())
    GATE_REPOS = frozenset(
        r.strip().lower() for r in env.get("MANDALATHREAD_GATE_REPOS", "").split(",")
        if r.strip())


def check_inside_workspace(kwargs: dict, names=PATH_ARGS) -> None:
    """Raise OutsideWorkspace if a confined call names a path outside the root."""
    import os

    root = WORKSPACE_ROOT
    if root is None:
        return
    for name in sorted(set(names) & kwargs.keys()):
        value = kwargs[name]
        if not isinstance(value, str) or not value:
            continue
        p = Path(os.path.expanduser(value))
        if not p.is_absolute():
            p = Path.cwd() / p
        try:
            p.resolve().relative_to(root)
        except ValueError:
            raise OutsideWorkspace(
                f"{name}={value!r} is outside the workspace {root}; use a path "
                f"under it, or restart mandalathread-mcp with MANDALATHREAD_ROOT set "
                f"to the directory to work in") from None


_REPO = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_REF = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")


def gate_trigger_refusal(repo: str, workflow: str, ref: str) -> Optional[dict[str, Any]]:
    """Why tt_gate_trigger must not dispatch, or None when it may."""
    if not _REPO.match(repo or ""):
        return {"ok": False, "error": f"not an owner/name repo: {repo!r}"}
    if not _REF.match(workflow or "") or workflow.startswith("-"):
        return {"ok": False, "error": f"not a workflow file or name: {workflow!r}"}
    if not _REF.match(ref or "") or ref.startswith("-"):
        return {"ok": False, "error": f"not a branch or tag: {ref!r}"}
    if GATE_REPOS is not None and repo.lower() not in GATE_REPOS:
        allowed = ", ".join(sorted(GATE_REPOS)) or "none"
        return {"ok": False, "error": (
            f"tt_gate_trigger only dispatches to repos in MANDALATHREAD_GATE_REPOS "
            f"(allowed: {allowed}); {repo!r} is not one of them")}
    return None


def _confined(decorator):
    """Wrap a FastMCP registration decorator so the registered function checks
    its path arguments before it runs. The signature is kept for the schema."""
    import functools

    def register(fn):
        @functools.wraps(fn)
        def checked(*args, **kwargs):
            check_inside_workspace(kwargs)
            return fn(*args, **kwargs)

        return decorator(checked)

    return register


def build_violation_explanation(
    run_dir: str, latest: bool = False, kind: Optional[str] = None
) -> str:
    """Assemble the ``explain_violation`` prompt text for a run (roadmap P4c).

    A structured brief — outcome, the offending metrics/violations, and what the
    pattern layer already proposes — that asks the model to explain the *root
    cause* and suggest a single bounded fix. Pure (no MCP types) so it is unit
    testable; the MCP ``@prompt`` is a thin wrapper.
    """
    rm = ingest.ingest_run(_resolve(run_dir, latest))
    viols = [v for v in rm.signoff.violations if kind is None or v.kind == kind]
    recipes = match_recipes(rm)
    lines = [
        "You are MandalaThread's judgment layer reviewing a LibreLane signoff result.",
        f"Run: {rm.provenance.run_dir or run_dir}",
        f"PDK: {rm.provenance.pdk or '—'} · outcome: {classify(rm).value}",
        "",
        "Key metrics:",
        f"- WNS: {rm.timing.wns_ns} ns (setup {'met' if rm.timing.setup_met else 'VIOLATED'})",
        f"- DRC: {rm.signoff.drc_violation_count} · LVS pass: {rm.signoff.lvs_pass} "
        f"· antenna: {rm.routing.antenna_violations}",
        f"- utilisation: {rm.area.utilization_pct}% · instances: {rm.area.instance_count}",
        "",
    ]
    # Failing timing paths (arc O-4): localize WNS to real endpoints so the model
    # reasons about *which* path, not just the scalar slack.
    failing = getattr(rm.timing, "failing_paths", None) or []
    if failing and (kind is None or kind == "timing"):
        lines.append("Failing timing paths (worst-first):")
        for p in failing[:5]:
            cells = ", ".join(p.stages) if p.stages else "—"
            lines.append(
                f"- {p.startpoint} → {p.endpoint}: {p.slack_ns:+.3f} ns "
                f"[{p.path_type}] · cells: {cells}"
            )
        lines.append("")
    if viols:
        lines.append("Violations:")
        for v in viols:
            loc = f" @ {v.location}" if v.location else ""
            src = f" [{v.source}]" if v.source else ""
            lines.append(f"- {v.kind}{src}: {v.rule or '—'} ×{v.count}{loc}")
    else:
        kind_note = f" of kind '{kind}'" if kind else ""
        lines.append(f"No signoff violations{kind_note} were recorded for this run.")
    lines.append("")

    # Spatial localization (arc O-5): cluster DRC violations by (rule, region)
    # and surface ranked congestion hotspots, so the judgment layer sees *where*
    # and *what* — not just a flat count.
    from .spatial import cluster_violations

    clusters = cluster_violations(rm.signoff.violations, kind="drc")
    if clusters:
        lines.append("DRC clusters (rule × region, ranked):")
        for c in clusters:
            src = f" [{c.source}]" if c.source else ""
            lines.append(f"- {c.rule}{src} in region {c.region}: ×{c.count}")
        lines.append("")
    hotspots = getattr(rm.routing, "hotspots", None) or []
    if hotspots:
        lines.append("Routing-congestion hotspots (layer, overflow, ranked):")
        for h in hotspots:
            usage = "—" if h.usage_pct is None else f"{h.usage_pct:.1f}%"
            lines.append(f"- {h.region}: overflow {h.overflow} (usage {usage})")
        lines.append("")
    if recipes:
        lines.append("The pattern layer already matches these recipes:")
        for r in recipes:
            tag = "auto" if r.auto else "escalate"
            lines.append(f"- {r.name} ({tag}): {r.rationale}")
    else:
        lines.append("No fix-recipe matched — this needs judgment.")
    lines += [
        "",
        "Explain the most likely root cause, then propose ONE bounded config change "
        "(a single LibreLane variable + value) to try next, with a one-sentence "
        "rationale. If no config change is appropriate (e.g. an RTL/design bug), say so.",
    ]
    return "\n".join(lines)


def build_gds_overlay(run_dir: str, latest: bool = False) -> dict[str, Any]:
    """Hotspot-overlay metadata for the ``gds-preview`` layout (arc O-5).

    A structured companion to the layout PNG: the ranked congestion hotspots and
    the clustered DRC violations a viewer can overlay on the render. PNG bytes
    can't carry this, so it is its own JSON resource (``mandalathread://gds-overlay``)
    keyed to the same run. Pure (no MCP types) so it is unit-testable.
    """
    from .spatial import cluster_violations

    rm = ingest.ingest_run(_resolve(run_dir, latest))
    hotspots = getattr(rm.routing, "hotspots", None) or []
    clusters = cluster_violations(rm.signoff.violations, kind="drc")
    return {
        "run_dir": rm.provenance.run_dir or run_dir,
        "congestion_hotspots": [
            {
                "region": h.region,
                "overflow": h.overflow,
                "usage_pct": h.usage_pct,
                "max_h": h.max_h,
                "max_v": h.max_v,
            }
            for h in hotspots
        ],
        "drc_clusters": [
            {
                "rule": c.rule,
                "region": c.region,
                "count": c.count,
                "source": c.source,
            }
            for c in clusters
        ],
    }


def build_failure_explanation(
    results_xml: str,
    vcd: Optional[str] = None,
    signals: Optional[list[str]] = None,
    clock_period: Optional[int] = None,
    coverage: Optional[str] = None,
) -> str:
    """Assemble an ``explain_violation``-style prompt for a *functional* failure
    (observability arc O-2) — the testbench analogue of the signoff brief.

    Parses the cocotb JUnit into localized :class:`~mandalathread.verify.TestFailure`
    records, slices the VCD around the first failure (when ``vcd`` is given), and
    folds in a coverage summary if present, then asks the model for the root
    cause and one bounded RTL/testbench fix. Pure (no MCP types) so it is unit
    testable; the MCP ``@prompt`` is a thin wrapper.
    """
    from .verify import (
        format_coverage,
        format_test_failure,
        parse_coverage,
        parse_failures,
        vcd_window,
    )

    failures = parse_failures(results_xml)
    lines = [
        "You are MandalaThread's judgment layer reviewing a functional (cocotb) "
        "verification result.",
        f"Results: {results_xml}",
        "",
    ]
    if not failures:
        lines.append("All testcases passed — no functional failure was recorded.")
    else:
        lines.append("Localized failures:")
        for f in failures:
            lines.append(f"- {format_test_failure(f)}")
        lines.append("")
        first = failures[0]
        if vcd and (first.cycle is not None or first.time is not None):
            sigs = signals or ([first.signal] if first.signal else [])
            if sigs:
                win = vcd_window(
                    vcd, sigs,
                    cycle=first.cycle,
                    clock_period=clock_period,
                    center_time=int(first.time) if first.time is not None else None,
                )
                if win.times:
                    lines += [
                        "Waveform around the first failure:",
                        "```",
                        win.to_text(),
                        "```",
                        "",
                    ]
    if coverage:
        cov = parse_coverage(coverage)
        lines += [f"Functional coverage: {format_coverage(cov)}", ""]
    lines += [
        "Explain the most likely root cause of the failure at the reported "
        "cycle/signal (an off-by-one, a reset/enable mistiming, a width "
        "truncation, …), then propose ONE bounded fix (an RTL edit or a "
        "testbench correction) with a one-sentence rationale. If coverage is "
        "incomplete, note which bin to exercise next.",
    ]
    return "\n".join(lines)


def gh_run_list_argv(repo: str, workflow: Optional[str] = None, limit: int = 5) -> list[str]:
    """``gh`` argv to list recent CI runs for a repo (read-only). Pure/testable."""
    argv = [
        "gh", "run", "list", "--repo", repo, "--limit", str(limit),
        "--json", "databaseId,workflowName,headBranch,status,conclusion,createdAt,url",
    ]
    if workflow:
        argv += ["--workflow", workflow]
    return argv


def gh_dispatch_argv(repo: str, workflow: str, ref: str = "main") -> list[str]:
    """``gh`` argv to trigger a ``workflow_dispatch`` run. Pure/testable."""
    return ["gh", "workflow", "run", workflow, "--repo", repo, "--ref", ref]


def _run_gh(argv: list[str], parse_json: bool = False) -> dict[str, Any]:
    """Run a ``gh`` command best-effort; return a structured result (never raises)."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return {"ok": False, "error": "the GitHub CLI ('gh') is not installed/on PATH"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "gh timed out"}
    out: dict[str, Any] = {"ok": proc.returncode == 0, "returncode": proc.returncode}
    if proc.returncode != 0:
        out["error"] = (proc.stderr or proc.stdout or "").strip()[:500]
        return out
    if parse_json:
        try:
            out["runs"] = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            out["stdout"] = (proc.stdout or "").strip()
    else:
        out["stdout"] = (proc.stdout or "").strip()
    return out


def _brief(rm) -> dict[str, Any]:
    return {
        "pdk": rm.provenance.pdk,
        "librelane_version": rm.provenance.librelane_version,
        "run_dir": rm.provenance.run_dir,
        "wns_ns": rm.timing.wns_ns,
        "setup_violations": rm.timing.setup_violations,
        "instances": rm.area.instance_count,
        "die_area_um2": rm.area.die_area_um2,
        "utilization_pct": rm.area.utilization_pct,
        "wirelength_um": rm.routing.wirelength_um,
        "drc": rm.signoff.drc_violation_count,
        "lvs_pass": rm.signoff.lvs_pass,
        "antenna": rm.routing.antenna_violations,
        "signoff_clean": rm.signoff.clean,
        "power_w": rm.power.total_w,
    }


def build_server():
    """Construct the FastMCP server with all tools registered."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            "The MCP SDK is required: pip install 'mandalathread[mcp]'"
        ) from exc

    server = FastMCP("mandalathread")

    @_confined(server.tool())
    def version() -> str:
        """MandalaThread version."""
        return __version__

    @_confined(server.tool())
    def pdk_profiles(pdk: Optional[str] = None) -> Any:
        """Known PDK profiles (multi-PDK support). With ``pdk`` set, detail one
        family/PDK value (e.g. ``gf180mcuD``); otherwise list all."""
        from dataclasses import asdict

        from . import pdk as pdk_mod

        if pdk:
            profile = pdk_mod.profile_for(pdk)
            if profile is None:
                return {"error": f"unknown PDK '{pdk}'", "known": sorted(pdk_mod.KNOWN_PDKS)}
            return asdict(profile)
        return [asdict(p) for p in pdk_mod.KNOWN_PDKS.values()]

    @_confined(server.tool())
    def get_metrics(run_dir: str, latest: bool = False, full: bool = False) -> dict:
        """Typed metrics for a run directory (or newest RUN_* with latest=True)."""
        rm = ingest.ingest_run(_resolve(run_dir, latest))
        return rm.to_dict() if full else _brief(rm)

    @_confined(server.tool())
    def get_violations(
        run_dir: str, kind: Optional[str] = None, latest: bool = False
    ) -> list[dict]:
        """Signoff violation records, optionally filtered by kind (drc/lvs/antenna)."""
        rm = ingest.ingest_run(_resolve(run_dir, latest))
        return [vars(v) for v in rm.signoff.violations if kind is None or v.kind == kind]

    @_confined(server.tool())
    def classify_run(run_dir: str, latest: bool = False) -> dict:
        """Classify a run and list matching fix-recipes with proposed config changes."""
        rm = ingest.ingest_run(_resolve(run_dir, latest))
        return {
            "outcome": classify(rm).value,
            "summary": _brief(rm),
            "recipes": [
                {"name": r.name, "auto": r.auto, "proposes": r.propose(rm),
                 "rationale": r.rationale, "config_vars": r.config_vars}
                for r in match_recipes(rm)
            ],
            "pdk_warnings": pdk_recipe_warnings(rm),
        }

    @_confined(server.tool())
    def mutate_config(config: dict, changes: dict) -> dict:
        """Pure config mutation: return a new config with changes applied."""
        return _mutate_config(config, changes)

    @_confined(server.tool())
    def parse_verification(results_xml: str) -> dict:
        """Parse a cocotb JUnit results.xml into structured pass/fail."""
        return parse_junit(results_xml).to_dict()

    @_confined(server.tool())
    def parse_failures_tool(results_xml: str) -> list[dict]:
        """Localized functional failures (arc O-2): cycle/time + signal +
        expected/got recovered from a cocotb JUnit results.xml."""
        return [f.to_dict() for f in parse_failures(results_xml)]

    @_confined(server.tool())
    def parse_coverage_tool(coverage_json: str) -> dict:
        """Functional-coverage summary (arc O-2): points hit/total, by-bin, and
        the names of the unhit bins."""
        return parse_coverage(coverage_json).to_dict()

    @_confined(server.tool())
    def report(
        run_dir: str,
        out_dir: Optional[str] = None,
        latest: bool = False,
        title: Optional[str] = None,
    ) -> str:
        """Render a run into a self-contained Markdown report card; return its path."""
        from .report import write_report

        return str(write_report(run_dir, out_dir=out_dir, latest=latest, title=title))

    @_confined(server.tool())
    def harden(
        config: str,
        librelane_repo: Optional[str] = None,
        pdk_root: Optional[str] = None,
        use_nix: bool = True,
    ) -> dict:
        """Run the full LibreLane flow once; return the structured run summary."""
        from .flow import LibreLaneRunner

        runner = LibreLaneRunner(
            base_config_path=config, librelane_repo=librelane_repo,
            pdk_root=pdk_root, use_nix=use_nix,
        )
        return runner.harden().summary()

    @_confined(server.tool())
    def iterate_flow(
        config: str,
        librelane_repo: Optional[str] = None,
        pdk_root: Optional[str] = None,
        budget: int = 5,
        use_nix: bool = True,
        judge: Optional[str] = None,
        verify_cmd: Optional[str] = None,
        verify_dir: Optional[str] = None,
    ) -> dict:
        """Run the closed iterate loop; return history + final outcome.

        ``judge='heuristic'`` enables the headless judgment fallback for
        escalations; the default surfaces escalations for the agent to judge.
        ``verify_cmd`` (e.g. ``'make SIM=icarus'``) gates hardening on a cocotb
        run in ``verify_dir`` (default ``<design>/test``).
        """
        import shlex

        from .flow import LibreLaneRunner
        from .iterate import iterate
        from .judgment import heuristic_judge
        from .config import load_config

        runner = LibreLaneRunner(
            base_config_path=config, librelane_repo=librelane_repo,
            pdk_root=pdk_root, use_nix=use_nix,
        )
        j = heuristic_judge if judge == "heuristic" else None
        verify_fn = None
        if verify_cmd:
            from .verify import run_cocotb

            cmd = shlex.split(verify_cmd)
            vdir = verify_dir or (runner.design_dir / "test")
            verify_fn = lambda: run_cocotb(cmd, vdir)  # noqa: E731
        result = iterate(
            runner.run, load_config(config), budget=budget, judge=j, verify_fn=verify_fn
        )
        from .report import write_trajectory

        card = write_trajectory(
            result, runner.design_dir / "trajectory.md", title=runner.design_dir.name
        )
        return result.to_dict() | {"trajectory_card": str(card)}

    @_confined(server.tool())
    def propose_judgment(run_dir: str, latest: bool = False) -> dict:
        """Structured judgment context for a run — its metrics, the candidate
        non-auto recipes (with proposed config changes), and the config — for an
        LLM (the judge) to reason over and propose a bounded change to re-run.
        """
        from .judgment import build_context

        rm = ingest.ingest_run(_resolve(run_dir, latest))
        ctx = build_context(
            reason=f"classify={classify(rm).value}",
            metrics=rm, summary=_brief(rm),
            config=rm.provenance.config_snapshot, history=[],
        )
        return ctx.to_dict()

    @_confined(server.tool())
    def optimize_flow(
        config: str,
        sweeps: dict,
        librelane_repo: Optional[str] = None,
        pdk_root: Optional[str] = None,
        use_nix: bool = True,
    ) -> dict:
        """Sweep params for PPA; return the Pareto frontier of clean configs.

        ``sweeps`` maps a config knob to a list of values, e.g.
        ``{"FP_CORE_UTIL": [50, 60, 70]}``.
        """
        from .flow import LibreLaneRunner
        from .optimize import optimize
        from .config import load_config

        runner = LibreLaneRunner(
            base_config_path=config, librelane_repo=librelane_repo,
            pdk_root=pdk_root, use_nix=use_nix,
        )
        return optimize(runner.run, load_config(config), sweeps).to_dict()

    # --- run artifacts as resources (roadmap P4c) --------------------------
    # The run-dir path is percent-encoded into a single URI segment, e.g.
    #   mandalathread://report/designs%2Fd%2Fruns%2FRUN_x
    @server.resource(
        "mandalathread://report/{path}",
        name="report-card",
        description="A run's Markdown report card (percent-encode the run-dir path).",
        mime_type="text/markdown",
    )
    def report_resource(path: str) -> str:
        from .report import report_card_markdown

        return report_card_markdown(_resource_path(path))

    @server.resource(
        "mandalathread://gds-preview/{path}",
        name="gds-preview",
        description="A run's layout PNG (the KLayout render); percent-encode the path.",
        mime_type="image/png",
    )
    def gds_preview_resource(path: str) -> bytes:
        from .report import find_render

        render = find_render(_resource_path(path))
        if render is None:
            raise ValueError(f"no layout render found under {_resource_path(path)}")
        return render.read_bytes()

    @server.resource(
        "mandalathread://gds-overlay/{path}",
        name="gds-overlay",
        description="Hotspot-overlay metadata (congestion + DRC clusters) for the "
        "gds-preview layout; percent-encode the run-dir path (arc O-5).",
        mime_type="application/json",
    )
    def gds_overlay_resource(path: str) -> str:
        return json.dumps(build_gds_overlay(str(_resource_path(path))), indent=2)

    @_confined(server.tool())
    def compare_runs(run_a: str, run_b: str) -> dict:
        """Typed metric delta between two run dirs (run_a → run_b): WNS, DRC,
        utilisation, area, power, … with a 'better' direction per metric."""
        from .history import diff_runs

        return diff_runs(run_a, run_b)

    @_confined(server.tool())
    def tt_gate_status(repo: str, workflow: Optional[str] = None, limit: int = 5) -> dict:
        """Recent CI runs for a Tiny Tapeout gate repo (read-only, via ``gh``),
        e.g. repo='gchen19/my-tt-pwm'. Returns a structured error if gh is absent."""
        return _run_gh(gh_run_list_argv(repo, workflow, limit), parse_json=True)

    @_confined(server.tool())
    def tt_gate_trigger(repo: str, workflow: str = "gds.yaml", ref: str = "main") -> dict:
        """Trigger a workflow_dispatch run of the TT gate (via ``gh``). Outward-
        facing: starts CI on ``repo``, which must be listed in the server's
        MANDALATHREAD_GATE_REPOS. Returns a structured error if gh is absent."""
        refused = gate_trigger_refusal(repo, workflow, ref)
        if refused is not None:
            return refused
        return _run_gh(gh_dispatch_argv(repo, workflow, ref))

    @_confined(server.prompt())
    def explain_violation(run_dir: str, latest: bool = False, kind: Optional[str] = None) -> str:
        """A structured brief asking the model to explain a run's signoff
        violation(s) and propose one bounded fix. ``kind`` filters drc/lvs/antenna."""
        return build_violation_explanation(run_dir, latest=latest, kind=kind)

    @_confined(server.prompt())
    def explain_failure(
        results_xml: str,
        vcd: Optional[str] = None,
        signals: Optional[list[str]] = None,
        clock_period: Optional[int] = None,
        coverage: Optional[str] = None,
    ) -> str:
        """A structured brief (arc O-2) asking the model to explain a *functional*
        cocotb failure at its localized cycle/signal — with the waveform slice and
        coverage folded in — and propose one bounded RTL/testbench fix."""
        return build_failure_explanation(
            results_xml, vcd=vcd, signals=signals,
            clock_period=clock_period, coverage=coverage,
        )

    return server


def main() -> None:
    configure()
    build_server().run()


if __name__ == "__main__":  # pragma: no cover
    main()
