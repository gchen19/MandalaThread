"""TapeWright MCP server (spec §5).

Exposes orchestration + introspection verbs as MCP tools that return **structured
objects**, not prose. The server is built lazily so importing this module does not
require the optional ``mcp`` dependency; ``main()`` raises a helpful error if it is
missing (``pip install 'tapewright[mcp]'``).

Tool surface (house style mirrors SilkRoute/DriftPin):
  introspection — ``get_metrics``, ``get_violations``, ``classify_run``,
                  ``parse_verification``, ``mutate_config``, ``report``,
                  ``propose_judgment``, ``pdk_profiles``, ``version``
  orchestration — ``harden``, ``iterate_flow``, ``optimize_flow``
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from . import __version__, ingest
from .config import mutate_config as _mutate_config
from .patterns import classify, match_recipes, pdk_recipe_warnings
from .verify import parse_junit


def _resolve(run_dir: str, latest: bool) -> Path:
    return ingest.find_latest_run(run_dir) if latest else Path(run_dir)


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
            "The MCP SDK is required: pip install 'tapewright[mcp]'"
        ) from exc

    server = FastMCP("tapewright")

    @server.tool()
    def version() -> str:
        """TapeWright version."""
        return __version__

    @server.tool()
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

    @server.tool()
    def get_metrics(run_dir: str, latest: bool = False, full: bool = False) -> dict:
        """Typed metrics for a run directory (or newest RUN_* with latest=True)."""
        rm = ingest.ingest_run(_resolve(run_dir, latest))
        return rm.to_dict() if full else _brief(rm)

    @server.tool()
    def get_violations(
        run_dir: str, kind: Optional[str] = None, latest: bool = False
    ) -> list[dict]:
        """Signoff violation records, optionally filtered by kind (drc/lvs/antenna)."""
        rm = ingest.ingest_run(_resolve(run_dir, latest))
        return [vars(v) for v in rm.signoff.violations if kind is None or v.kind == kind]

    @server.tool()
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

    @server.tool()
    def mutate_config(config: dict, changes: dict) -> dict:
        """Pure config mutation: return a new config with changes applied."""
        return _mutate_config(config, changes)

    @server.tool()
    def parse_verification(results_xml: str) -> dict:
        """Parse a cocotb JUnit results.xml into structured pass/fail."""
        return parse_junit(results_xml).to_dict()

    @server.tool()
    def report(
        run_dir: str,
        out_dir: Optional[str] = None,
        latest: bool = False,
        title: Optional[str] = None,
    ) -> str:
        """Render a run into a self-contained Markdown report card; return its path."""
        from .report import write_report

        return str(write_report(run_dir, out_dir=out_dir, latest=latest, title=title))

    @server.tool()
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

    @server.tool()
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

    @server.tool()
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

    @server.tool()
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

    return server


def main() -> None:
    build_server().run()


if __name__ == "__main__":  # pragma: no cover
    main()
