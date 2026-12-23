"""The ``mandalathread`` command: why a LibreLane run failed, what can fix it, and how
the design is built.

``diagnose``, ``preflight``, ``inspect``, ``path`` and the other commands that take a
directory only read files. ``harden``, ``iterate`` and ``optimize`` run LibreLane.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import __version__, ingest
from .config import load_config
from .patterns import classify, match_recipes, pdk_recipe_warnings, summarize


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _emit_failure_diagnostics(result, what: str = "harden") -> None:
    """On a failed run, explain it on stderr, next to the JSON summary on stdout.

    When LibreLane died before creating a run directory (a ``nix-shell`` failure, a
    missing binary), the captured output is the only evidence there is.
    """
    if result.diagnosis is not None and result.diagnosis.is_run:
        from .diagnose import to_text

        print(f"\n[{what}] {to_text(result.diagnosis)}", file=sys.stderr)
        return
    print(f"\n[{what}] {result.failure}", file=sys.stderr)
    if result.log_tail.strip():
        print(f"[{what}] --- captured flow output (tail) ---", file=sys.stderr)
        print(result.log_tail.rstrip(), file=sys.stderr)
        print(f"[{what}] --- end captured output ---", file=sys.stderr)


def cmd_version(args: argparse.Namespace) -> int:
    print(__version__)
    return 0


def cmd_metrics(args: argparse.Namespace) -> int:
    run_dir = ingest.find_latest_run(args.run_dir)
    rm = ingest.run_metrics(run_dir)
    if not (run_dir / "final" / "metrics.json").exists():
        print(f"{run_dir} stopped early: these are the numbers of its last finished step.",
              file=sys.stderr)
    _print(rm.to_dict() if args.full else summarize(rm))
    return 0


def cmd_classify(args: argparse.Namespace) -> int:
    run_dir = ingest.find_latest_run(args.run_dir)
    rm = ingest.ingest_run(run_dir)
    _print(
        {
            "outcome": classify(rm).value,
            "matched_recipes": [
                {"name": r.name, "auto": r.auto, "proposes": r.config_changes,
                 "rationale": r.rationale}
                for r in match_recipes(rm)
            ],
            "pdk_warnings": pdk_recipe_warnings(rm),
            "summary": summarize(rm),
        }
    )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from . import report

    path = report.write_report(
        ingest.find_latest_run(args.run_dir), out_dir=args.out, title=args.title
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
    """Exit status: 0 the tests passed, 1 a test failed, 2 there is no usable result."""
    from .verify import parse_coverage, parse_failures, parse_junit, vcd_window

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
                    center_time=first.time, center_unit=first.time_unit,
                )
                out["waveform"] = win.to_text()
    if args.coverage:
        out["coverage"] = parse_coverage(args.coverage).to_dict()

    _print(out)
    if results.passed:
        return 0
    return 2 if results.status == "not_checked" else 1


def cmd_lint(args: argparse.Namespace) -> int:
    """Read a Yosys, Verilator or Icarus log, or run one of them on ``--verilog``.

    Exit status: 0 nothing that blocks, 1 a latch, an undriven or a multiply driven net,
    2 the design could not be checked.
    """
    from .lintwarn import (
        RULE_NOT_CHECKED,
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
                warnings = run_verilator_lint(args.verilog, top=args.top)
            else:
                warnings = run_yosys_lint(args.verilog, top=args.top)
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    elif args.log:
        warnings = parse_log_file(args.log)
    else:
        print("pass a log file, or --verilog <file> [--tool yosys|verilator]",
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
    if any(w.rule == RULE_NOT_CHECKED for w in warnings):
        return 2
    return 1 if blocking else 0


def cmd_cdc(args: argparse.Namespace) -> int:
    """Exit status: 0 nothing found, 1 findings, 2 not checked."""
    from .cdc import analyze_netlist_file, analyze_verilog

    if args.netlist:
        report = analyze_netlist_file(args.netlist, args.top)
    elif args.verilog and args.top:
        report = analyze_verilog(args.verilog, args.top)
    else:
        print("pass --netlist <json>, or --verilog <file> --top <module>", file=sys.stderr)
        return 2
    _print(report.to_dict())
    return {"no_findings": 0, "findings": 1}.get(report.status, 2)


def cmd_lec(args: argparse.Namespace) -> int:
    """Exit status: 0 equivalent, 1 not equivalent, 2 no verdict."""
    from .lec import run_lec

    try:
        result = run_lec(args.rtl, args.netlist, args.top, yosys=args.yosys,
                         liberty=args.liberty or (), timeout=args.timeout)
    except FileNotFoundError as exc:
        _print({"error": str(exc)})
        return 2
    _print(result.to_dict())
    return {True: 0, False: 1, None: 2}[result.equivalent]


def cmd_harden(args: argparse.Namespace) -> int:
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
    # `mandalathread why` reads these later
    from . import history

    final_run_dir = result.final_run.run_dir if result.final_run else None
    history.append_decisions(
        runner.design_dir, result,
        run_id=Path(final_run_dir).name if final_run_dir else None,
    )
    _print(result.to_dict() | {"trajectory_card": str(card)})
    return 0 if result.converged else 1


def cmd_diagnose(args: argparse.Namespace) -> int:
    """Explain a LibreLane run from its run directory alone.

    Exit status: 0 the run is fine, 1 it failed (and here is why), 2 there is no
    LibreLane run at that path.
    """
    import os

    from . import diagnose, runstate

    runs = runstate.find_runs(args.run_dir)
    run_dir = runs[-1] if runs else Path(args.run_dir)
    d = diagnose.diagnose(run_dir, target=args.target, repo_root=args.repo)
    render = {"json": lambda: json.dumps(d.to_dict(), indent=2) + "\n",
              "markdown": lambda: diagnose.to_markdown(d),
              "text": lambda: diagnose.to_text(d)}
    if args.github:
        # The text quotes logs, and a job log line that starts with "::" is a command to
        # the runner. The runner reads both streams; stdout stays parseable.
        import secrets

        token = secrets.token_hex(16)
        print(f"::stop-commands::{token}", file=sys.stderr, flush=True)
        print(render[args.format](), end="", flush=True)
        print(f"::{token}::\n{diagnose.github_annotation(d)}", file=sys.stderr, flush=True)
    else:
        print(render[args.format](), end="")
    if args.github:
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(diagnose.to_markdown(d))
    if not d.is_run:
        return 2
    return 1 if d.failed else 0


def cmd_why(args: argparse.Namespace) -> int:
    """Print why ``iterate`` did what it did, from ``<design>/.mandalathread/``."""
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

    result = scaffold(args.design, args.out, template=args.template,
                      shuttle=args.shuttle, pdk=args.pdk)
    _print(result.to_dict())
    return 0 if result.ok else 1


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
    from .jobs import find_librelane

    if not Path(args.config).is_file():
        raise FileNotFoundError(f"there is no config file {args.config}")
    load_config(args.config)  # before anything is written
    repo = None if args.no_nix else find_librelane(args.librelane_repo)
    return LibreLaneRunner(base_config_path=args.config, librelane_repo=repo,
                           pdk_root=args.pdk_root, use_nix=repo is not None)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mandalathread", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("version", help="print version").set_defaults(func=cmd_version)

    def _run_dir_args(sp):
        sp.add_argument("run_dir", help="a run directory, or a design or project "
                        "directory (then its newest run is used)")
        sp.add_argument("--latest", action="store_true", help=argparse.SUPPRESS)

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
        help="explain why a LibreLane run failed and what can fix it")
    _run_dir_args(dg)
    dg.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    dg.add_argument("--target", default="auto",
                    choices=("auto", "generic", "tinytapeout", "wafer-space"),
                    help="where the design is going; decides which fixes can work")
    dg.add_argument("--repo", help="project root, when it cannot be told from run_dir")
    dg.add_argument("--github", action="store_true",
                    help="also print a ::error annotation and append the "
                         "Markdown to $GITHUB_STEP_SUMMARY")
    dg.set_defaults(func=cmd_diagnose)

    why = sub.add_parser(
        "why", help="show why iterate changed what it changed"
    )
    why.add_argument("design", help="design dir (holds .mandalathread/decisions.jsonl)")
    why.add_argument("--all", action="store_true",
                     help="show every recorded iterate run (default: the latest)")
    why.set_defaults(func=cmd_why)

    v = sub.add_parser(
        "verify", help="parse a cocotb JUnit results.xml (+ optional waveform/coverage)"
    )
    v.add_argument("results_xml")
    v.add_argument("--vcd", help="VCD to slice around the first failure")
    v.add_argument("--signal", action="append",
                   help="signal to include in the waveform slice (repeatable)")
    v.add_argument("--clock-period", type=int,
                   help="VCD clock period (timescale units) to map a failing cycle to time")
    v.add_argument("--coverage", help="functional-coverage summary JSON to read")
    v.set_defaults(func=cmd_verify)

    lec = sub.add_parser(
        "lec", help="prove that a netlist does the same as its RTL (needs Yosys)")
    lec.add_argument("rtl", nargs="+", help="RTL Verilog file(s)")
    lec.add_argument("--netlist", required=True, action="append",
                     help="synthesised netlist (repeatable)")
    lec.add_argument("--top", required=True, help="top module name (same in both)")
    lec.add_argument("--liberty", action="append",
                     help="the .lib of the netlist's cells (repeatable). Without it a "
                          "netlist of library cells cannot be judged")
    lec.add_argument("--timeout", type=float, default=600,
                     help="seconds for each Yosys run (default 600)")
    lec.add_argument("--yosys", default="yosys", help="yosys binary (default: yosys)")
    lec.set_defaults(func=cmd_lec)

    def _flow_args(sp):
        sp.add_argument("config", help="LibreLane config (.yaml/.json)")
        sp.add_argument("--librelane-repo", help="LibreLane checkout, run through nix-shell "
                        "(default: `librelane` on PATH, then $LIBRELANE_REPO)")
        sp.add_argument("--pdk-root", help="PDK root (e.g. ~/.ciel)")
        sp.add_argument("--no-nix", action="store_true",
                        help="call librelane directly (already inside the env)")

    lint = sub.add_parser(
        "lint", help="find latches, undriven and multiply driven nets")
    lint.add_argument("log", nargs="?", help="a Yosys, Verilator or Icarus log")
    lint.add_argument("--verilog", nargs="+", help="run the tool on these files instead")
    lint.add_argument("--top", help="top module (with --verilog)")
    lint.add_argument("--tool", choices=["yosys", "verilator"], default="verilator",
                      help="tool to run with --verilog (default: verilator)")
    lint.set_defaults(func=cmd_lint)

    cdc = sub.add_parser(
        "cdc", help="screen for clock-domain crossings without a synchroniser")
    cdc.add_argument("--netlist", help="flattened Yosys JSON netlist")
    cdc.add_argument("--verilog", nargs="+", help="Verilog files (needs Yosys)")
    cdc.add_argument("--top", help="top module")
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
                    help="synthesis or lint log to check before hardening; "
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
    ts.add_argument("--template", help="checkout of the official template to start from "
                                       "(default: clone it from GitHub)")
    ts.add_argument("--shuttle", help="tt-gds-action tag (default: the template's own)")
    ts.add_argument("--pdk", default="sky130A", help="PDK (default sky130A)")
    ts.set_defaults(func=cmd_tt_submit)

    from . import handoff, preflight, views

    for module in (preflight, views, handoff):
        module.register_cli(sub)

    pk = sub.add_parser("pdk", help="show known PDK profiles (multi-PDK support)")
    pk.add_argument("pdk", nargs="?",
                    help="a PDK/family to detail (e.g. gf180mcuD); omit to list all")
    pk.set_defaults(func=cmd_pdk)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, ET.ParseError) as e:
        print(f"mandalathread: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
