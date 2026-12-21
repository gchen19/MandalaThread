"""``mandalathread`` command-line entrypoint.

Thin CLI over the library. Introspection verbs (``metrics``, ``classify``,
``verify``) work anywhere from artifacts. Orchestration verbs (``harden``,
``iterate``) shell out to LibreLane and so need ``--librelane-repo`` (and usually
``--pdk-root``) unless MandalaThread itself runs inside the LibreLane Nix env
(``--no-nix``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, ingest
from .config import load_config
from .patterns import classify, match_recipes, pdk_recipe_warnings
from .verify import parse_junit


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _emit_failure_diagnostics(result, what: str = "harden") -> None:
    """On a failed run, write the classification and captured flow output to
    stderr so logs show *why* it failed, not just the JSON summary.

    The summary's ``flow_error`` is often ``unknown`` when the flow dies before
    a run dir exists (e.g. a ``nix-shell`` build failure) — in that case the only
    evidence is the captured stderr tail, which the summary omits.
    """
    fe = result.flow_error
    if fe is not None:
        loc = f" at {fe.step}" if fe.step else ""
        print(f"\n[{what}] flow failed ({fe.kind.value}{loc}): {fe.detail}",
              file=sys.stderr)
    if result.log_tail.strip():
        print(f"[{what}] --- captured flow output (tail) ---", file=sys.stderr)
        print(result.log_tail.rstrip(), file=sys.stderr)
        print(f"[{what}] --- end captured output ---", file=sys.stderr)


def cmd_version(args: argparse.Namespace) -> int:
    print(__version__)
    return 0


def cmd_metrics(args: argparse.Namespace) -> int:
    run_dir = ingest.find_latest_run(args.run_dir) if args.latest else Path(args.run_dir)
    rm = ingest.ingest_run(run_dir)
    _print(rm.to_dict() if args.full else _brief(rm))
    return 0


def cmd_classify(args: argparse.Namespace) -> int:
    run_dir = ingest.find_latest_run(args.run_dir) if args.latest else Path(args.run_dir)
    rm = ingest.ingest_run(run_dir)
    _print(
        {
            "outcome": classify(rm).value,
            "matched_recipes": [
                {"name": r.name, "auto": r.auto, "proposes": r.propose(rm),
                 "rationale": r.rationale}
                for r in match_recipes(rm)
            ],
            "pdk_warnings": pdk_recipe_warnings(rm),
            "cdc_findings": [vars(f) for f in rm.cdc],  # arc O-6 lint surface
            "summary": _brief(rm),
        }
    )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from . import report

    path = report.write_report(
        args.run_dir, out_dir=args.out, latest=args.latest, title=args.title
    )
    print(str(path))
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    from . import history

    _print(history.diff_runs(args.run_a, args.run_b))
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    from . import history

    _print(history.load_history(args.design))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Parse a cocotb JUnit results.xml; with --vcd/--coverage, also recover the
    localized failures, a waveform slice, and the functional-coverage summary
    (observability arc O-2)."""
    from .verify import parse_coverage, parse_failures, vcd_window

    results = parse_junit(args.results_xml)
    out: dict = {"results": results.to_dict()}

    failures = parse_failures(args.results_xml)
    if failures:
        out["failures"] = [f.to_dict() for f in failures]
        if args.vcd:
            first = failures[0]
            sigs = args.signal or ([first.signal] if first.signal else [])
            if sigs:
                win = vcd_window(
                    args.vcd, sigs, cycle=first.cycle,
                    clock_period=args.clock_period,
                    center_time=int(first.time) if first.time is not None else None,
                )
                out["waveform"] = win.to_text()
    if args.coverage:
        out["coverage"] = parse_coverage(args.coverage).to_dict()

    _print(out)
    return 0 if results.passed else 1


def cmd_lint(args: argparse.Namespace) -> int:
    """Structured synth/lint warning ingestion (observability arc O-1).

    Parses a captured yosys / verilator / iverilog log (``log``, works anywhere —
    no tool on PATH needed) into typed warnings, or, with ``--verilog`` and a tool
    on PATH, runs the tool live first. Exits non-zero iff an *escalating* class
    (inferred latch / undriven / multiply-driven net) is present, so it is usable
    as a pre-harden gate from a shell.
    """
    from .lintwarn import (
        has_blocking_lint,
        parse_log_file,
        run_verilator_lint,
        run_yosys_lint,
        summarize,
    )

    if args.verilog:
        tool = args.tool
        try:
            if tool == "verilator":
                warnings = run_verilator_lint(args.verilog)
            else:
                warnings = run_yosys_lint(args.verilog)
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    elif args.log:
        warnings = parse_log_file(args.log)
    else:
        print("pass a <log> file, or --verilog <v> [--tool yosys|verilator]",
              file=sys.stderr)
        return 2

    blocking = has_blocking_lint(warnings)
    _print(
        {
            "summary": summarize(warnings),
            "blocking": blocking,
            "warnings": [w.to_dict() for w in warnings],
            "count": len(warnings),
        }
    )
    return 1 if blocking else 0


def cmd_cdc(args: argparse.Namespace) -> int:
    """CDC / reset-domain / X-prop lint (observability arc O-6).

    Parses a captured yosys-JSON netlist (``--netlist``, works anywhere) or, when
    yosys is on PATH, synthesizes from Verilog (``--verilog --top``).
    """
    from .cdc import analyze_netlist_file, analyze_verilog

    if args.netlist:
        findings = analyze_netlist_file(args.netlist)
    elif args.verilog:
        if not args.top:
            print("--verilog requires --top", file=sys.stderr)
            return 2
        findings = analyze_verilog(args.verilog, args.top)
    else:
        print("pass --netlist <json> or --verilog <v> --top <module>", file=sys.stderr)
        return 2
    _print({"findings": [vars(f) for f in findings], "count": len(findings)})
    return 1 if findings else 0


def cmd_lec(args: argparse.Namespace) -> int:
    from .lec import run_lec

    try:
        result = run_lec(args.rtl, args.netlist, args.top, yosys=args.yosys)
    except FileNotFoundError as exc:
        _print({"error": str(exc)})
        return 2
    _print(result.to_dict())
    # Exit 0 only on a definitive equivalent verdict; non-equivalent and
    # inconclusive both fail so this is usable as a gate from a shell.
    return 0 if result.equivalent is True else 1


def cmd_harden(args: argparse.Namespace) -> int:
    from .flow import LibreLaneRunner

    runner = _runner(args)
    result = runner.harden()
    _print(result.summary())
    if not result.success:
        _emit_failure_diagnostics(result, "harden")
    return 0 if result.success else 1


def cmd_iterate(args: argparse.Namespace) -> int:
    import shlex

    from . import report
    from .iterate import iterate
    from .judgment import heuristic_judge

    runner = _runner(args)
    judge = heuristic_judge if getattr(args, "judge", "none") == "heuristic" else None
    verify_fn = None
    if getattr(args, "verify_cmd", None):
        from .verify import run_cocotb

        cmd = shlex.split(args.verify_cmd)
        vdir = args.verify_dir or (runner.design_dir / "test")
        verify_fn = lambda: run_cocotb(cmd, vdir)  # noqa: E731
    lint_fn = None
    if getattr(args, "lint_log", None):
        from .lintwarn import parse_log_file

        lint_fn = lambda: parse_log_file(args.lint_log)  # noqa: E731
    result = iterate(
        runner.run, load_config(args.config), budget=args.budget,
        judge=judge, verify_fn=verify_fn, lint_fn=lint_fn,
    )
    card = report.write_trajectory(
        result, runner.design_dir / "trajectory.md", title=runner.design_dir.name
    )
    # Persist the per-iteration decision trail (arc O-8) so `mandalathread why`
    # can reproduce it without re-running the loop.
    from . import history

    final_run_dir = result.final_run.run_dir if result.final_run else None
    history.append_decisions(
        runner.design_dir, result,
        run_id=Path(final_run_dir).name if final_run_dir else None,
    )
    _print(result.to_dict() | {"trajectory_card": str(card)})
    return 0 if result.converged else 1


def cmd_diagnose(args: argparse.Namespace) -> int:
    """Explain a (failed) LibreLane run from its run directory alone.

    Exit status is the CI contract: 0 when the run is clean, 1 when it failed
    and the failure was diagnosed, 2 when the path is not a run directory.
    """
    import os

    from . import diagnose

    run_dir = ingest.find_latest_run(args.run_dir) if args.latest else Path(args.run_dir)
    d = diagnose.diagnose(run_dir)
    md = diagnose.to_markdown(d)
    if args.format == "markdown":
        print(md, end="")
    else:
        _print(d.to_dict())
    if args.github:
        print(diagnose.github_annotation(d))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(md)
    if d.state == "not_a_run":
        return 2
    return 1 if d.failed else 0


def cmd_why(args: argparse.Namespace) -> int:
    """Print the loop's decision trail for a design (observability arc O-8).

    Reproduces the per-iteration decision log (recipe, rationale, confidence,
    regression-guard outcome) persisted by ``mandalathread iterate`` under
    ``<design>/.mandalathread/decisions.jsonl`` — the auditable "why" behind each
    action, including any guard revert and the metric it named. By default the
    most recent iterate run is shown; ``--all`` dumps every recorded run.
    """
    from . import history

    records = history.load_decisions(args.design)
    if not records:
        print(f"no decision log found under {args.design}/.mandalathread/decisions.jsonl",
              file=sys.stderr)
        return 1
    _print(records if args.all else records[-1])
    return 0


def _num(s: str):
    for cast in (int, float):
        try:
            return cast(s)
        except ValueError:
            continue
    return s


def _parse_sweeps(items) -> dict:
    sweeps: dict = {}
    for item in items or []:
        key, _, vals = item.partition("=")
        sweeps[key] = [_num(v) for v in vals.split(",") if v]
    return sweeps


def cmd_optimize(args: argparse.Namespace) -> int:
    from .optimize import optimize

    runner = _runner(args)
    result = optimize(runner.run, load_config(args.config), _parse_sweeps(args.sweep))
    _print(result.to_dict())
    return 0


def cmd_tt_submit(args: argparse.Namespace) -> int:
    from .ttsubmit import scaffold

    result = scaffold(args.design, args.out, shuttle=args.shuttle, pdk=args.pdk)
    _print(result.to_dict())
    return 0


def cmd_pdk(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from . import pdk

    if args.pdk:
        profile = pdk.profile_for(args.pdk)
        if profile is None:
            _print({"error": f"unknown PDK '{args.pdk}'",
                    "known": sorted(pdk.KNOWN_PDKS)})
            return 1
        _print(asdict(profile))
        return 0
    _print([asdict(p) for p in pdk.KNOWN_PDKS.values()])
    return 0


def _runner(args: argparse.Namespace):
    from .flow import LibreLaneRunner

    return LibreLaneRunner(
        base_config_path=args.config,
        librelane_repo=getattr(args, "librelane_repo", None),
        pdk_root=getattr(args, "pdk_root", None),
        use_nix=not getattr(args, "no_nix", False),
    )


def _brief(rm) -> dict:
    return {
        "pdk": rm.provenance.pdk,
        "librelane_version": rm.provenance.librelane_version,
        "wns_ns": rm.timing.wns_ns,
        "setup_violations": rm.timing.setup_violations,
        "instances": rm.area.instance_count,
        "utilization_pct": rm.area.utilization_pct,
        "wirelength_um": rm.routing.wirelength_um,
        "drc": rm.signoff.drc_violation_count,
        "lvs_pass": rm.signoff.lvs_pass,
        "antenna": rm.routing.antenna_violations,
        "signoff_clean": rm.signoff.clean,
        "power_w": rm.power.total_w,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mandalathread", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("version", help="print version").set_defaults(func=cmd_version)

    def _run_dir_args(sp):
        sp.add_argument("run_dir", help="a RUN_* dir, or a design dir with --latest")
        sp.add_argument("--latest", action="store_true",
                        help="resolve newest RUN_* under run_dir")

    m = sub.add_parser("metrics", help="ingest a run's metrics")
    _run_dir_args(m)
    m.add_argument("--full", action="store_true", help="dump the full typed model")
    m.set_defaults(func=cmd_metrics)

    c = sub.add_parser("classify", help="classify a run + suggest fixes")
    _run_dir_args(c)
    c.set_defaults(func=cmd_classify)

    rep = sub.add_parser("report", help="render a run into a Markdown report card")
    _run_dir_args(rep)
    rep.add_argument(
        "--out", help="write a self-contained bundle (report.md + render.png) here"
    )
    rep.add_argument("--title", help="card title (defaults to the run id)")
    rep.set_defaults(func=cmd_report)

    df = sub.add_parser("diff", help="compare metrics between two run directories")
    df.add_argument("run_a", help="baseline RUN_* dir")
    df.add_argument("run_b", help="comparison RUN_* dir")
    df.set_defaults(func=cmd_diff)

    hist = sub.add_parser("history", help="show a design's recorded run history")
    hist.add_argument("design", help="design dir (holds .mandalathread/history.jsonl)")
    hist.set_defaults(func=cmd_history)

    dg = sub.add_parser(
        "diagnose",
        help="explain why a LibreLane run failed, from its run dir (CI-friendly)")
    _run_dir_args(dg)
    dg.add_argument("--format", choices=("json", "markdown"), default="json")
    dg.add_argument("--github", action="store_true",
                    help="also print a ::error annotation and append the "
                         "Markdown to $GITHUB_STEP_SUMMARY")
    dg.set_defaults(func=cmd_diagnose)

    why = sub.add_parser(
        "why", help="print the loop's decision trail for a design (arc O-8)"
    )
    why.add_argument("design", help="design dir (holds .mandalathread/decisions.jsonl)")
    why.add_argument("--all", action="store_true",
                     help="show every recorded iterate run (default: the latest)")
    why.set_defaults(func=cmd_why)

    v = sub.add_parser(
        "verify", help="parse a cocotb JUnit results.xml (+ optional waveform/coverage)"
    )
    v.add_argument("results_xml")
    v.add_argument("--vcd", help="VCD to slice around the first failure (arc O-2)")
    v.add_argument("--signal", action="append",
                   help="signal to include in the waveform slice (repeatable)")
    v.add_argument("--clock-period", type=int,
                   help="VCD clock period (timescale units) to map a failing cycle to time")
    v.add_argument("--coverage", help="functional-coverage summary JSON to ingest (arc O-2)")
    v.set_defaults(func=cmd_verify)

    lec = sub.add_parser(
        "lec", help="logical-equivalence check: RTL vs synthesized netlist (yosys)"
    )
    lec.add_argument("rtl", help="elaborated RTL Verilog file")
    lec.add_argument("netlist", help="post-synthesis netlist Verilog file")
    lec.add_argument("--top", required=True, help="top module name (same in both)")
    lec.add_argument("--yosys", default="yosys", help="yosys binary (default: yosys)")
    lec.set_defaults(func=cmd_lec)

    def _flow_args(sp):
        sp.add_argument("config", help="LibreLane config (.yaml/.json)")
        sp.add_argument("--librelane-repo", help="LibreLane checkout (for nix-shell)")
        sp.add_argument("--pdk-root", help="PDK root (e.g. ~/.ciel)")
        sp.add_argument("--no-nix", action="store_true",
                        help="call librelane directly (already inside the env)")

    lint = sub.add_parser(
        "lint", help="structured synth/lint warning ingestion (arc O-1)"
    )
    lint.add_argument("log", nargs="?",
                      help="captured yosys/verilator/iverilog log (works without tools)")
    lint.add_argument("--verilog", help="Verilog to lint live (needs the tool on PATH)")
    lint.add_argument("--tool", choices=["yosys", "verilator"], default="verilator",
                      help="tool to run with --verilog (default: verilator)")
    lint.set_defaults(func=cmd_lint)

    cdc = sub.add_parser("cdc", help="CDC / reset-domain / X-prop lint (arc O-6)")
    cdc.add_argument("--netlist", help="captured yosys-JSON netlist (works without yosys)")
    cdc.add_argument("--verilog", help="Verilog to synthesize (needs yosys on PATH)")
    cdc.add_argument("--top", help="top module (with --verilog)")
    cdc.set_defaults(func=cmd_cdc)

    h = sub.add_parser("harden", help="run the full flow once")
    _flow_args(h)
    h.set_defaults(func=cmd_harden)

    it = sub.add_parser("iterate", help="run the closed iterate loop")
    _flow_args(it)
    it.add_argument("--budget", type=int, default=5)
    it.add_argument("--judge", choices=["none", "heuristic"], default="none",
                    help="judgment layer for escalations (heuristic = headless fallback)")
    it.add_argument("--verify-cmd",
                    help="cocotb test command to gate hardening, e.g. 'make SIM=icarus'")
    it.add_argument("--verify-dir",
                    help="dir to run --verify-cmd in (default: <design>/test)")
    it.add_argument("--lint-log",
                    help="captured synth/lint log to gate on pre-harden (arc O-1); "
                         "an escalating warning blocks the harden")
    it.set_defaults(func=cmd_iterate)

    opt = sub.add_parser("optimize", help="sweep params for PPA; report the Pareto frontier")
    _flow_args(opt)
    opt.add_argument("--sweep", action="append", metavar="KEY=v1,v2",
                     help="knob to sweep (repeatable), e.g. --sweep FP_CORE_UTIL=50,60,70")
    opt.set_defaults(func=cmd_optimize)

    ts = sub.add_parser("tt-submit",
                        help="scaffold a Tiny Tapeout submission bundle from a design")
    ts.add_argument("design", help="design dir (with src/, info.yaml, docs/)")
    ts.add_argument("--out", required=True, help="output dir for the bundle")
    ts.add_argument("--shuttle", default="ttsky26c", help="tt-gds-action tag (default ttsky26c)")
    ts.add_argument("--pdk", default="sky130A", help="PDK (default sky130A)")
    ts.set_defaults(func=cmd_tt_submit)

    pk = sub.add_parser("pdk", help="show known PDK profiles (multi-PDK support)")
    pk.add_argument("pdk", nargs="?",
                    help="a PDK/family to detail (e.g. gf180mcuD); omit to list all")
    pk.set_defaults(func=cmd_pdk)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
