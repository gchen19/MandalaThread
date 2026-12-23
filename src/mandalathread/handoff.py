"""Open a LibreLane run in OpenROAD-MCP, for questions that need a live tool.

MandalaThread reads the files a run left behind. To ask OpenROAD itself (another
timing path, a what-if, a picture of the layout) use OpenROAD-MCP
(https://github.com/The-OpenROAD-Project/OpenROAD-MCP). It knows nothing about
LibreLane run directories, so this module writes the Tcl script that loads one and
lists the tool calls to make.

* Failed runs work too: the design comes from the state the last finished step handed
  on, not from ``final/``, which a run that stopped early does not have.
* State files hold the absolute paths of the machine that ran the flow. For a
  downloaded CI artifact they are mapped to the local run directory and a local PDK.
* If a file is missing, no script is written: the result lists what is missing.
* The script names no corner. ``read_liberty -corner`` and ``read_spef -corner`` are
  gone from newer OpenSTA, and a session that loads one corner does not need them.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import sys
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any, Iterator, Optional

from . import gates
from . import runstate as rs
from .jobs import cache_dir

#: the version the calls were tested with
OPENROAD_MCP = "openroad-mcp@1.1.0"
LOADED = "MANDALATHREAD_LOADED"

_CIEL = re.compile(r"^(.*)/ciel/([^/]+)/versions/([^/]+)/?$")


def tcl_quote(s: str) -> str:
    """``s`` as one literal Tcl word: no substitution, whatever it contains."""
    if re.fullmatch(r"[\w./:@%+=,-]+", s, re.ASCII):
        return s
    if s and not re.search(r"[{}\\\x00-\x1f\x7f]", s):
        return "{" + s + "}"
    return '"' + "".join(
        f"\\u{ord(c):04x}" if ord(c) < 0x20 or ord(c) == 0x7f or c in '{}\\"$[]' else c
        for c in s) + '"'


def _by_corner(views: Any, corner: str) -> list[str]:
    """The files for ``corner`` from a list or a {corner wildcard: file(s)} mapping,
    selected as LibreLane's ``Toolbox.filter_views`` does."""
    if isinstance(views, dict):
        views = [v for pattern, v in views.items() if fnmatch(corner, pattern)]
    return list(_strings(views))


def _strings(x: Any) -> Iterator[str]:
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for v in (x.values() if isinstance(x, dict) else x):
            yield from _strings(v)


def _under(path: str, base: Optional[str]) -> Optional[str]:
    """``path`` relative to ``base``, or None if it is not below it."""
    if not base:
        return None
    try:
        return str(PurePosixPath(path).relative_to(base))
    except ValueError:
        return None


class _Paths:
    """Maps the paths a run recorded to paths on this machine."""

    def __init__(self, state: rs.RunState, views: dict[str, Any],
                 pdk_root: Optional[str | Path]) -> None:
        self.run_dir = state.run_dir
        self.recorded_run = self._recorded_run(state, views)
        self.recorded_root = self.root = None
        if self.recorded_run and self.run_dir.parent.name == "runs" \
                and PurePosixPath(self.recorded_run).parent.name == "runs":
            self.recorded_root = str(PurePosixPath(self.recorded_run).parent.parent)
            self.root = self.run_dir.parent.parent
        self.pdk = state.pdk if isinstance(state.pdk, str) else ""
        self.recorded_pdk_root = self._recorded_pdk_root(state.resolved, self.pdk)
        m = _CIEL.match(self.recorded_pdk_root or "")
        self.pdk_family, self.pdk_version = m.group(2, 3) if m else (None, None)
        self.pdk_root = self._local_pdk(pdk_root)

    @property
    def moved(self) -> bool:
        """The run directory is not where the flow ran, as far as its files tell."""
        return self.recorded_run is None \
            or os.path.realpath(self.recorded_run) != os.path.realpath(self.run_dir)

    @staticmethod
    def _recorded_run(state: rs.RunState, views: dict[str, Any]) -> Optional[str]:
        names = {s.name for s in state.steps}
        for s in _strings(views):
            parts = PurePosixPath(s).parts
            for i, part in enumerate(parts):
                if part in names and PurePosixPath(s).is_absolute():
                    return str(PurePosixPath(*parts[:i]))
        return None

    @staticmethod
    def _recorded_pdk_root(resolved: dict[str, Any], pdk: str) -> Optional[str]:
        if resolved.get("PDK_ROOT"):
            return str(resolved["PDK_ROOT"])
        for lib in _strings(resolved.get("LIB") or resolved.get("CELL_LIBS")):
            root, sep, _ = lib.partition(f"/{pdk}/libs.")
            if sep and pdk:
                return root
        return None

    def _local_pdk(self, given: Optional[str | Path]) -> Optional[Path]:
        bases = [given] if given else [
            self.recorded_pdk_root, os.environ.get("PDK_ROOT"), "~/.ciel"]
        for base in bases:
            if not base:
                continue
            root = Path(base).expanduser().absolute()
            exact = root / "ciel" / (self.pdk_family or "-") / "versions" \
                / (self.pdk_version or "-")
            for cand in (exact, root):
                if self.pdk and (cand / self.pdk).is_dir():
                    return cand
        return None

    @property
    def other_pdk_version(self) -> bool:
        """A PDK was found, but not the version the run used (or nobody can tell)."""
        if self.pdk_root is None or self.pdk_version is None:
            return False
        return (self.pdk_root / self.pdk).resolve().parent.name != self.pdk_version

    def local(self, recorded: str) -> Path:
        rel = _under(recorded, self.recorded_run)
        if rel is not None:
            return self.run_dir / rel
        rel = _under(recorded, self.recorded_pdk_root)
        if rel is not None and self.pdk_root is not None:
            return self.pdk_root / rel
        rel = _under(recorded, self.recorded_root)
        if rel is None and not PurePosixPath(recorded).is_absolute():
            rel = recorded  # relative to where LibreLane was started
        if rel is not None and self.root is not None:
            return self.root / rel
        return self.run_dir / recorded  # which is `recorded` itself if it is absolute

    def is_pdk_file(self, recorded: str) -> bool:
        return _under(recorded, self.recorded_pdk_root) is not None


def _find_step(state: rs.RunState, step: str) -> Optional[rs.StepDir]:
    """A step by directory name, number or LibreLane id; the last one if several match."""
    want = str(step).strip().lower()
    for s in reversed(state.steps):
        if want == s.name.lower() or (want.isdecimal() and int(want) == s.ordinal) \
                or want == (s.step_id or "").lower():
            return s
    return None


def _state_at(state: rs.RunState, step: Optional[str]
              ) -> tuple[Optional[rs.StepDir], dict[str, Any], Optional[str]]:
    """(step, design views, note). For a step that failed: what it was given."""
    if step is None or step == "":
        return state.last_finished_step, state.views(), None
    s = _find_step(state, str(step))
    if s is None:
        raise ValueError(f"there is no step {step!r} in this run; use a step directory "
                         "name, its number, or a step id such as OpenROAD.CTS")
    name = "state_out.json" if s.finished else "state_in.json"
    views = {k: v for k, v in rs.load_json(s.path / name).items() if k != "metrics" and v}
    note = None if s.finished else (
        f"{s.name} did not finish, so this is the design as that step received it.")
    return s, views, note


def _timing_libs(resolved: dict[str, Any], corner: str) -> tuple[list[str], list[str]]:
    """(liberty files, macros without one) for ``corner``."""
    # LibreLane 3.1 renamed LIB to CELL_LIBS and moved the pad cells to PAD_LIBS.
    libs = _by_corner(resolved.get("LIB") or resolved.get("CELL_LIBS"), corner)
    if not libs:
        return [], []
    libs += _by_corner(resolved.get("PAD_LIBS"), corner)
    libs += _by_corner(resolved.get("EXTRA_LIBS"), corner)
    black_boxes = []
    macros = resolved.get("MACROS")
    for name, macro in (macros if isinstance(macros, dict) else {}).items():
        found = _by_corner(macro.get("lib") if isinstance(macro, dict) else None, corner)
        libs += found
        if not found:
            black_boxes.append(name)
    return list(dict.fromkeys(libs)), black_boxes


def _pdk_missing(paths: _Paths) -> str:
    text = f"the {paths.pdk or 'PDK'} PDK"
    if paths.pdk_version:
        text += (f", version {paths.pdk_version}. Install it with "
                 f"`ciel enable --pdk-family {shlex.quote(paths.pdk_family or '')} "
                 f"{shlex.quote(paths.pdk_version)}`, or pass pdk_root")
    else:
        text += f" (the run used {paths.recorded_pdk_root}). Pass pdk_root"
    return text


def _script(run: Path, step: str, corner: str, libs: list[Path], odb: Path,
            sdc: Optional[Path], spef: Optional[Path], propagate: bool) -> str:
    def one_line(s: str) -> str:
        return re.sub(r"[\x00-\x1f\x7f\\]", "?", s)

    q = tcl_quote
    lines = [f"# {one_line(str(run))}", f"# after {one_line(step)}, corner {one_line(corner)}"]
    lines += [f"read_liberty {q(str(p))}" for p in libs]
    lines.append(f"read_db {q(str(odb))}")
    if sdc is not None:
        lines.append(f"read_sdc {q(str(sdc))}")
        if propagate:
            lines.append("# the SDC does not say; LibreLane then propagates the clocks")
            lines.append("set_propagated_clock [all_clocks]")
    if spef is not None:
        lines.append(f"read_spef {q(str(spef))}")
    lines.append(f"puts {q(f'{LOADED} {step} {corner}')}")
    return "\n".join(lines) + "\n"


def _calls(session: str, script: Path) -> list[dict[str, Any]]:
    def call(tool: str, why: str, **arguments: Any) -> dict[str, Any]:
        return {"tool": tool, "arguments": {"session_id": session, **arguments}, "why": why}

    return [
        call("create_interactive_session", "Start OpenROAD.", cwd=str(script.parent),
             env={"QT_QPA_PLATFORM": "offscreen"}),
        call("interactive_openroad_exec",
             f"Load the run. The output must end with {LOADED}.",
             command=f"source {tcl_quote(str(script))}", timeout_ms=300_000),
        call("interactive_openroad_query", "Worst setup slack.",
             command="report_worst_slack -max"),
        call("interactive_openroad_query", "The worst setup path. Ask your own "
             "questions after this one, in the same session.",
             command="report_checks -path_delay max -format full_clock_expanded"),
        call("terminate_interactive_session", "Close OpenROAD when you are done."),
    ]


def _server_setup() -> dict[str, Any]:
    repo = os.environ.get("LIBRELANE_REPO") or "/path/to/librelane"
    return {
        "note": "OpenROAD-MCP is a separate install (Node 22 or newer). Its openroad must "
                "be at least as new as the one that wrote the run, so start it inside "
                "LibreLane's Nix environment.",
        "command": "nix",
        "args": ["shell", f"{repo}#openroad", "--command", "npx", "-y", OPENROAD_MCP],
    }


def _librelane(state: rs.RunState, paths: _Paths) -> dict[str, Any]:
    """The same look without MCP, in a GUI, with LibreLane's own flows."""
    if paths.moved:
        return {"commands": [], "note":
                "LibreLane itself cannot open this copy: its state files point "
                f"{'at ' + paths.recorded_run if paths.recorded_run else 'elsewhere'}."}
    r, run = state.resolved, state.run_dir
    design = Path(str(r.get("DESIGN_DIR") or run.parent.parent))
    names = ("config_merged.json", "config.json", "config.yaml", "config.yml", "config.tcl")
    config = next((design / n for n in names if (design / n).is_file()), None)
    args = ["librelane", "--run-tag", run.name]
    if (design / "runs" / run.name).resolve() != run.resolve():
        args += ["--force-run-dir", str(run)]  # as Tiny Tapeout does
    if paths.pdk:
        args += ["--pdk", paths.pdk]
    if r.get("STD_CELL_LIBRARY"):
        args += ["--scl", str(r["STD_CELL_LIBRARY"])]
    m = _CIEL.match(paths.recorded_pdk_root or "")
    if m:
        args += ["--pdk-root", m.group(1)]
    elif paths.recorded_pdk_root:
        args += ["--manual-pdk", "--pdk-root", paths.recorded_pdk_root]
    last = shlex.quote(str(config)) if config else "<your config file>"
    return {
        "commands": [f"{shlex.join([*args, '--flow', flow])} {last}"
                     for flow in ("OpenInOpenROAD", "OpenInKLayout")],
        "note": "Run these in LibreLane's environment, on a screen. They write into the run "
                "directory (a new step, resolved.json, final/), and after that a diagnosis "
                "of this run is no longer reliable. Diagnose it first.",
    }


def corner_slack(metrics: dict[str, Any], corner: str) -> dict[str, float]:
    """Worst setup and hold slack that a run's metrics report for one corner."""
    out = {}
    for kind in ("setup", "hold"):
        v = metrics.get(f"timing__{kind}__ws__corner:{corner}")
        if isinstance(v, (int, float)) and abs(v) < 1e30:
            out[f"worst_{kind}_slack_ns"] = round(v, 3)
    return out


def _corner_to_open(state: rs.RunState) -> tuple[str, str]:
    """The corner to load and, if that is not the default one, why. A run that misses
    timing is opened where it misses it."""
    default = str(state.resolved.get("DEFAULT_CORNER") or "")
    metrics = state.metrics()
    worst: tuple[float, str, str] = (0.0, default, "")
    for kind in ("setup", "hold"):
        var = f"{kind.upper()}_VIOLATION_CORNERS"
        for corner, slack in gates.by_corner(metrics, f"timing__{kind}__ws").items():
            if slack < worst[0] and gates.counts_for_signoff(corner, var, state.resolved):
                worst = (slack, corner, kind)
    slack, corner, kind = worst
    if corner == default:
        return default, ""
    return corner, (f"This opens corner {corner}, where {kind} misses by {-slack:.3f} ns, and "
                    f"not the default corner {default or '(not set)'}.")


def openroad_handoff(run_dir: str | Path, pdk_root: Optional[str | Path] = None,
                     step: Optional[str] = None,
                     out: Optional[str | Path] = None) -> dict[str, Any]:
    """Prepare a run for OpenROAD-MCP.

    ``run_dir`` is a run directory, or a design or project directory (then its newest
    run is used). ``step`` picks an earlier state by step directory name, number or id.
    ``out`` is the script to write; by default it goes to the cache directory, never
    into the run.

    The result always has ``ready``, ``missing`` (what to get first) and ``notes``.
    ``script``, ``calls`` and ``server`` are there when ``ready`` is true, and
    ``expected`` holds the run's own slack to check the session against. Raises
    ValueError if there is no run or no such step.
    """
    runs = rs.find_runs(run_dir)
    if not runs:
        raise ValueError(f"{run_dir} is not a LibreLane run directory and holds no runs")
    run = runs[-1].absolute()
    state = rs.inspect_run(run)
    at, views, step_note = _state_at(state, step)
    paths = _Paths(state, views, pdk_root)
    corner, why = _corner_to_open(state)
    corner = corner.encode("utf-8", "replace").decode()  # it goes into the script
    notes = [n for n in (step_note, why) if n]
    result: dict[str, Any] = {
        "ready": False, "run_dir": str(run), "design": state.resolved.get("DESIGN_NAME"),
        "pdk": state.pdk, "step": at.name if at else None, "corner": corner or None,
        "missing": [], "notes": notes}
    missing: list[str] = result["missing"]

    if not isinstance(views.get("odb"), str):
        missing.append("a layout database: the run "
                       + (f"has none at {at.name}" if at else "finished no step")
                       + ". LibreLane writes the first one at the floorplan step")
        return result

    def need(what: str, recorded: Any) -> Optional[Path]:
        if not isinstance(recorded, str) or not recorded:
            return None
        p = paths.local(recorded)
        if not p.is_file():
            missing.append(f"{what}: {p}")
        return p

    odb = need("the layout database", views["odb"])
    sdc = need("the timing constraints", views.get("sdc"))
    spefs = _by_corner(views.get("spef"), corner)
    spef = need("the extracted wires (SPEF)", spefs[0]) if spefs else None

    recorded_libs, black_boxes = _timing_libs(state.resolved, corner)
    if not recorded_libs:
        missing.append("the list of timing libraries: resolved.json has none for corner "
                       f"{corner or '(not set)'}")
    libs = []
    if paths.pdk_root is None and any(paths.is_pdk_file(x) for x in recorded_libs):
        missing.append(_pdk_missing(paths))
    else:
        libs = [p for p in (need("a timing library", x) for x in recorded_libs) if p]
        if paths.other_pdk_version:
            notes.append(f"The run used {paths.pdk} version {paths.pdk_version}; this uses "
                         f"the one in {paths.pdk_root}. Timing can differ slightly.")
    if missing:
        return result

    if sdc is None:
        notes.append("The run recorded no timing constraints, so OpenROAD has no clock.")
    if spef is None:
        notes.append("The wires are not extracted at this step, so delays leave them out "
                     "and slack looks better than it is.")
    if black_boxes:
        notes.append("No timing library for " + ", ".join(black_boxes[:5])
                     + ": paths through these macros are not timed.")
    if paths.moved:
        notes.append("This run was made elsewhere. OpenROAD executes the SDC file as a "
                     "script, so load it only if you trust where it came from.")
    propagate = False
    if sdc is not None:
        propagate = "propagated_clock" not in sdc.read_text(encoding="utf-8", errors="replace")

    assert odb is not None and at is not None
    if out:
        script = Path(out).expanduser().absolute()
    else:
        key = hashlib.sha256(f"{os.path.realpath(run)}\0{at.name}".encode()).hexdigest()[:10]
        name = re.sub(r"[^\w.-]", "_", run.name, flags=re.ASCII)
        script = cache_dir("handoff") / f"{name}-{key}" / "open_run.tcl"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(_script(run, at.name, corner, libs, odb, sdc, spef, propagate),
                      encoding="utf-8")
    session = "run-" + hashlib.sha256(str(script).encode()).hexdigest()[:8]
    result |= {"ready": True, "script": str(script), "calls": _calls(session, script),
               "server": _server_setup(), "librelane": _librelane(state, paths)}
    if spef is not None and state.has_final and at.name == getattr(state.last_finished_step, "name", None):
        expected = corner_slack(rs.load_json(run / "final" / "metrics.json"), corner)
        if expected:
            result["expected"] = expected
    return result


# --------------------------------------------------------------- command line

def to_text(r: dict[str, Any]) -> str:
    where = f"{r['run_dir']} ({r['step']})" if r["step"] else r["run_dir"]
    if not r["ready"]:
        out = [f"Cannot open {where} in OpenROAD yet. Missing:"]
        out += [f"  {m}" for m in r["missing"]]
        return "\n".join(out + [""] + r["notes"]).rstrip() + "\n"
    out = [f"Wrote {r['script']}", f"It loads {where}, corner {r['corner']}."]
    out += r["notes"]
    out += ["", "With OpenROAD-MCP, make these calls in order:"]
    for i, c in enumerate(r["calls"], 1):
        out += [f"  {i}. {c['tool']}  # {c['why']}", f"     {json.dumps(c['arguments'])}"]
    for k, v in r.get("expected", {}).items():
        out.append(f"  The run itself reported {k.replace('_', ' ')[:-3]} {v} ns.")
    s = r["server"]
    out += ["", s["note"], f"  {shlex.join([s['command'], *s['args']])}"]
    ll = r["librelane"]
    if ll["commands"]:
        out += ["", "Or open it in a GUI with LibreLane:"] + [f"  {c}" for c in ll["commands"]]
    out.append(ll["note"])
    return "\n".join(out) + "\n"


def _printable(text: str) -> str:
    """Names in a run come from whoever made it and must not drive the terminal."""
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff]", "?", text)


def cmd_handoff(args: argparse.Namespace) -> int:
    """Exit status: 0 script written, 1 something is missing, 2 no such run or step."""
    try:
        r = openroad_handoff(args.run_dir, pdk_root=args.pdk_root, step=args.step,
                             out=args.out)
    except (ValueError, OSError) as e:
        print(_printable(f"mandalathread: {e}"), file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2) + "\n" if args.format == "json"
          else _printable(to_text(r)), end="")
    return 0 if r["ready"] else 1


def register_cli(subparsers: Any) -> None:
    p = subparsers.add_parser(
        "handoff", help="write the script that opens a run in OpenROAD-MCP")
    p.add_argument("run_dir", help="a run directory, or a design or project directory "
                   "(then its newest run is used)")
    p.add_argument("--step", help="open an earlier state: a step directory name, number "
                   "or id (default: the last finished step)")
    p.add_argument("--pdk-root", help="where the PDK is on this machine (default: where the "
                   "run found it, then $PDK_ROOT, then ~/.ciel)")
    p.add_argument("--out", help="script to write (default: in the cache directory)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.set_defaults(func=cmd_handoff)
