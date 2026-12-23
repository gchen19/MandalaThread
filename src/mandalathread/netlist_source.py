"""Find the netlist of a design: from its sources, or from what a run left behind.

A path may be a run directory, a design directory (LibreLane config or Tiny Tapeout
``info.yaml``) or a Yosys JSON netlist. The best input is the RTL itself, elaborated
by Yosys without flattening. When the sources or Yosys are missing, a run still holds
two netlists. Both are flattened, so the block structure has to be recovered from
names:

* ``*-yosys-jsonheader/*.h.json``: word level, keeps every register and net name.
  LibreLane always runs ``flatten`` before it writes this file.
* ``*-yosys-synthesis/*.nl.v.json``: standard cells; only register nets keep names.

File names reach Yosys inside a command string, where ``;`` and newlines start a new
command. A path that is not plainly safe is therefore never written there: Yosys gets
a symbolic link with a name we chose.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml

from .evidence import parse_step_log
from .runstate import find_runs, load_json, looks_like_run, step_dirs
from .targets import detect

RTL = "rtl"  # elaborated from the sources, hierarchy intact
RUN_HEADER = "run-header"  # the run's flattened word-level netlist
POST_SYNTH = "post-synthesis"  # the run's flattened standard-cell netlist
NETLIST = "netlist"  # a JSON file the user gave

#: what LibreLane itself defines for Yosys (scripts/pyosys/json_header.py)
FLOW_DEFINES = ("__librelane__", "__pnr__")
YOSYS_TIMEOUT_S = 180
CONFIG_NAMES = ("config.yaml", "config.yml", "config.json")
_SAFE_PATH = re.compile(r"/[\w./+=@,-]*")
_IDENT = re.compile(r"[A-Za-z_][\w$]*")
_DEFINE = re.compile(r"[A-Za-z_]\w*(=[\w.'+-]*)?")
_PARAM = re.compile(r"([A-Za-z_]\w*)=([\w.'+-]+)")


class InspectError(ValueError):
    """The design cannot be shown. The message says why and what to do."""


class NoYosys(InspectError):
    """Nothing is wrong with the design, but the RTL cannot be read here."""


@dataclass
class Sources:
    """What Yosys needs to elaborate a design."""

    top: str
    files: list[Path]
    include_dirs: list[Path] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)
    params: list[str] = field(default_factory=list)
    models: list[Path] = field(default_factory=list)  # black boxes: ports only
    slang: bool = False
    cwd: Optional[Path] = None


@dataclass
class Loaded:
    data: dict[str, Any]
    kind: str
    top: Optional[str] = None
    notes: list[str] = field(default_factory=list)
    run_dir: Optional[Path] = None
    resolved: dict[str, Any] = field(default_factory=dict)
    root: Optional[Path] = None  # the project directory, if known


def _strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return value.split()
    if isinstance(value, dict):
        return [k if v is None else f"{k}={v}" for k, v in value.items()]
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value)]


def _fault(modules: Any) -> Optional[str]:
    """What is wrong with the shape of a netlist from a file, if anything."""
    if not isinstance(modules, dict) or not modules:
        return "it has no modules"
    for name, m in modules.items():
        if not isinstance(m, dict):
            return f"module {name!r} is not an object"
        for key in ("ports", "cells", "netnames", "attributes", "memories"):
            part = m.get(key, {})
            if not isinstance(part, dict) or key != "attributes" and not all(
                    isinstance(v, dict) for v in part.values()):
                return f"{key!r} of module {name!r} is not a table"
        if not isinstance(m.get("parameter_default_values", {}), dict):
            return f"the parameters of module {name!r} are not a table"
        for c in m.get("cells", {}).values():
            if not isinstance(c.get("type"), str) or not all(
                    isinstance(c.get(k, {}), dict) for k in
                    ("connections", "port_directions", "parameters", "attributes")):
                return f"module {name!r} has a cell without a type or with broken pins"
        for p in m.get("ports", {}).values():
            if p.get("direction") not in ("input", "output", "inout"):
                return f"module {name!r} has a port without a direction"
        for n in m.get("netnames", {}).values():
            if not isinstance(n.get("attributes", {}), dict):
                return f"module {name!r} has a net with broken attributes"
        for x in m.get("memories", {}).values():
            if not all(isinstance(x.get(k, 0), int) for k in ("size", "width")):
                return f"module {name!r} has a memory without a size"
        wires = [x.get("bits") for k in ("ports", "netnames") for x in m.get(k, {}).values()]
        wires += [b for c in m.get("cells", {}).values()
                  for b in c.get("connections", {}).values()]
        if not all(isinstance(bs, list) and all(isinstance(b, (int, str)) for b in bs)
                   for bs in wires):
            return f"module {name!r} has a wire that is not a list of bits"
    return None


def read_netlist(path: Path) -> dict[str, Any]:
    """A Yosys JSON netlist whose shape the rest of the code can rely on."""
    data = load_json(path)
    fault = _fault(data.get("modules"))
    if fault:
        raise InspectError(f"{path} is not a usable Yosys JSON netlist: {fault}")
    return data


# --- Yosys -----------------------------------------------------------------------


def _alias(path: Path, tmp: Path, made: dict[Path, Path]) -> str:
    """A form of ``path`` that is safe inside a Yosys command."""
    path = path.resolve()
    if _SAFE_PATH.fullmatch(str(path)):
        return str(path)
    # Link the directory, so that `include and $readmemh next to the file still work.
    folder = path if path.is_dir() else path.parent
    link = made.get(folder)
    if link is None:
        link = made[folder] = tmp / f"d{len(made)}"
        link.symlink_to(folder, target_is_directory=True)
    if path.is_dir():
        return str(link)
    if _SAFE_PATH.fullmatch("/" + path.name):
        return str(link / path.name)
    link = made.get(path)
    if link is None:
        suffix = path.suffix if re.fullmatch(r"\.\w+", path.suffix) else ".v"
        link = made[path] = tmp / f"f{len(made)}{suffix}"
        link.symlink_to(path)
    return str(link)


def _restore_paths(text: str, made: dict[Path, Path]) -> str:
    for real, link in made.items():
        text = text.replace(str(link), str(real))
    return text


def elaborate(src: Sources, notes: Optional[list[str]] = None) -> dict[str, Any]:
    """Run Yosys and return its JSON. ``InspectError`` carries Yosys's own error.

    The black-box models of a run include the whole cell library, which some Yosys
    versions cannot parse, so they are read only if the design needs them.
    """
    try:
        return _elaborate(replace(src, models=[]), notes)
    except InspectError as e:
        if not src.models or "not part of the design" not in str(e):
            raise
        return _elaborate(src, notes)


def _elaborate(src: Sources, notes: Optional[list[str]]) -> dict[str, Any]:
    notes = notes if notes is not None else []
    missing = [str(f) for f in src.files if not f.is_file()]
    if missing:
        more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        raise InspectError("source files not found: " + ", ".join(missing[:3]) + more)
    if not src.files:
        raise InspectError("the configuration names no Verilog files")
    if not _IDENT.fullmatch(src.top):
        raise InspectError(f"{src.top!r} is not a valid top module name")
    yosys = shutil.which("yosys")
    if yosys is None:
        raise NoYosys(
            "Yosys is not on PATH. Install it, run this inside the LibreLane "
            "environment, or give a run directory or a Yosys JSON netlist instead")

    with tempfile.TemporaryDirectory(prefix="mt-inspect-") as d:
        tmp = Path(d).resolve()
        made: dict[Path, Path] = {}
        opts = []
        for x in [*src.defines, *FLOW_DEFINES]:
            if _DEFINE.fullmatch(x):
                opts.append(f"-D{x}")
            else:
                notes.append(f"Define {x!r} was skipped: its value cannot be passed safely.")
        opts += [f"-I{_alias(p, tmp, made)}" for p in src.include_dirs if p.is_dir()]
        flags = " ".join(opts)
        files = " ".join(_alias(f, tmp, made) for f in src.files)
        values = []
        for x in src.params:
            m = _PARAM.fullmatch(x)
            if m:
                values.append(m.groups())
            else:
                notes.append(f"Parameter {x!r} was skipped: its value cannot be passed safely.")
        cmds = [f"read_verilog -sv -nodpi -lib {flags} {_alias(m, tmp, made)}"
                for m in src.models if m.is_file()]
        if src.slang:
            params = "".join(f" -G {k}={v}" for k, v in values)
            cmds += ["plugin -i slang",
                     f"read_slang --keep-hierarchy --top {src.top}{params} {flags} {files}",
                     f"hierarchy -check -top {src.top}"]
        else:
            params = "".join(f" -chparam {k} {v}" for k, v in values)
            cmds += [f"read_verilog -sv -nodpi {flags} {files}",
                     f"hierarchy -check -top {src.top}{params}"]
        out = tmp / "netlist.json"
        # opt_dff finds a synchronous reset only if unused wires are gone.
        cmds += ["proc", "opt_clean", "opt_expr", "opt_dff", "memory_collect", "opt_clean",
                 f"write_json {out}"]
        try:
            r = subprocess.run(
                [yosys, "-q", "-p", "; ".join(cmds)], capture_output=True, text=True,
                errors="replace", timeout=YOSYS_TIMEOUT_S,
                cwd=src.cwd if src.cwd and src.cwd.is_dir() else tmp)
        except subprocess.TimeoutExpired:
            raise InspectError(f"Yosys did not finish in {YOSYS_TIMEOUT_S} s") from None
        except OSError as e:
            raise InspectError(f"Yosys did not start: {e}") from None
        log = _restore_paths(r.stderr + "\n" + r.stdout, made)
        if r.returncode != 0 or not out.is_file():
            errors = parse_step_log(log)
            lines = [x for x in log.splitlines() if x.strip()]
            text = errors[0].text if errors else (lines[-1] if lines else "no message")
            raise InspectError(f"Yosys could not read the design: {text}")
        text = out.read_text(encoding="utf-8", errors="replace")
        for real, link in made.items():  # a file name may hold a quote
            text = text.replace(str(link), json.dumps(str(real))[1:-1])
        data = json.loads(text)
    if not data.get("modules"):
        raise InspectError("Yosys returned no modules")
    return data


# --- a design directory ------------------------------------------------------------


def _expand(entry: str, base: Path) -> list[Path]:
    """The files a LibreLane path entry (``dir::src/*.v``) names."""
    entry = re.sub(r"^(refg|ref)::\$DESIGN_DIR/?", "dir::", entry)
    if entry.startswith("dir::"):
        rel = entry[len("dir::"):].lstrip("/")
        if any(c in rel for c in "*?["):
            try:
                return sorted(base.glob(rel))
            except (ValueError, NotImplementedError):
                raise InspectError(f"cannot read the file pattern {entry!r}") from None
        return [base / rel]
    if "::" in entry or entry.startswith("$"):
        return []
    return [base / entry]


def _read_config(path: Path) -> dict[str, Any]:
    if path.suffix == ".json":
        return load_json(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, yaml.YAMLError, ValueError, RecursionError) as e:
        reason = (str(e).splitlines() or [type(e).__name__])[0]
        raise InspectError(f"cannot read {path}: {reason}") from None
    return data if isinstance(data, dict) else {}


def _macro_models(macros: Any, base: Path) -> list[Path]:
    out: list[Path] = []
    for m in (macros or {}).values() if isinstance(macros, dict) else ():
        if not isinstance(m, dict):
            continue
        for key in ("vh", "nl", "pnl"):
            files = [p for e in _strings(m.get(key)) for p in _expand(e, base) if p.is_file()]
            if files:
                out += files
                break
    return out


def _from_config(path: Path, top: Optional[str]) -> Optional[Sources]:
    cfg = _read_config(path)
    if not cfg.get("VERILOG_FILES"):
        return None
    base = path.parent.resolve()

    def paths(key: str) -> list[Path]:
        return [p for e in _strings(cfg.get(key)) for p in _expand(e, base)]

    name = top or cfg.get("DESIGN_NAME")
    if not name:
        raise InspectError(f"{path} has no DESIGN_NAME; pass --top")
    files = paths("VERILOG_FILES")
    if not files:
        raise InspectError(f"VERILOG_FILES in {path} matches no file")
    return Sources(
        str(name), files, paths("VERILOG_INCLUDE_DIRS"),
        _strings(cfg.get("VERILOG_DEFINES")), _strings(cfg.get("SYNTH_PARAMETERS")),
        _macro_models(cfg.get("MACROS"), base) + paths("EXTRA_VERILOG_MODELS"),
        bool(cfg.get("USE_SLANG")), base)


def _from_info(path: Path, top: Optional[str]) -> Optional[Sources]:
    """Tiny Tapeout: ``source_files`` are relative to ``src/``."""
    project = _read_config(path).get("project")
    if not isinstance(project, dict) or not project.get("source_files"):
        return None
    base = path.parent.resolve() / "src"
    name = top or project.get("top_module")
    if not name:
        raise InspectError(f"{path} has no top_module; pass --top")
    files = [base / f for f in _strings_list(project["source_files"])]
    # The Tiny Tapeout flow adds src/ to the include path.
    return Sources(str(name), files, include_dirs=[base], cwd=base)


def design_sources(path: Path, top: Optional[str] = None) -> tuple[Sources, Path]:
    """Sources of a design directory (or of a config file), and the project root."""
    if path.is_file():
        candidates = [path]
        root = path.parent
    else:
        root = path
        folders = (path, path / "src", path / "librelane", path / "openlane")
        candidates = [f / n for f in folders for n in CONFIG_NAMES]
        candidates.append(path / "info.yaml")
    for c in candidates:
        if c.is_file():
            src = (_from_info if c.name == "info.yaml" else _from_config)(c, top)
            if src is not None:
                return src, root
    raise InspectError(
        f"{path} has no LibreLane config with VERILOG_FILES and no info.yaml with "
        "source_files. Give a design directory, a run directory or a Yosys JSON netlist")


def read_info(root: Optional[Path]) -> dict[str, Any]:
    """The ``info.yaml`` of a Tiny Tapeout project, or ``{}``."""
    if root is None or not (root / "info.yaml").is_file():
        return {}
    try:
        return _read_config(root / "info.yaml")
    except InspectError:
        return {}


# --- a run directory ---------------------------------------------------------------


def localize(name: str, roots: Iterable[Optional[Path]]) -> Optional[Path]:
    """``name`` as recorded in a run, or the same file below one of ``roots`` when
    the run was made on another machine. The longest matching tail wins."""
    p = Path(name)
    if p.exists():
        return p
    parts = [x for x in p.parts if x != "/"]
    if ".." in parts:
        return None
    for i in range(len(parts)):
        for root in roots:
            if root is not None and (root / Path(*parts[i:])).exists():
                return root / Path(*parts[i:])
    return None


def _run_sources(run: Path, resolved: dict[str, Any], root: Optional[Path],
                 top: Optional[str], notes: list[str]) -> Sources:
    listed = _strings_list(resolved.get("VERILOG_FILES"))
    if not listed:
        raise InspectError("the run's configuration names no Verilog files")
    roots = (root, root / "src" if root else None)
    files = [localize(f, roots) for f in listed]
    missing = [f for f, p in zip(listed, files) if p is None]
    if missing:
        raise InspectError(f"{len(missing)} of {len(listed)} source files are not on this "
                           f"machine (first: {Path(missing[0]).name})")
    if any(str(p) != f for p, f in zip(files, listed)):
        notes.append("The run was made in another directory. Its sources were matched to "
                     f"files under {root} by name.")
    else:
        try:
            ran = (run / "resolved.json").stat().st_mtime
            newer = [p.name for p in files if p and p.stat().st_mtime > ran]
        except OSError:
            newer = []
        if newer:
            notes.append("Changed since the run: " + ", ".join(newer[:5])
                         + ". The diagram shows the current sources.")

    def found(key: str) -> list[Path]:
        hits = (localize(x, roots) for x in _strings_list(resolved.get(key)))
        return [h for h in hits if h is not None]

    extra: dict[str, Any] = {}
    for step in step_dirs(run):
        if "-yosys-" in step.name:
            extra = load_json(step.path / "extra.json") or extra
    models = [localize(str(m), (run,)) for m in extra.get("blackbox_models") or []]
    defines = _strings(resolved.get("VERILOG_DEFINES"))
    pdk, scl = resolved.get("PDK"), resolved.get("STD_CELL_LIBRARY")
    defines += [f"PDK_{str(pdk).replace('-', '_')}"] * bool(pdk) + [f"SCL_{scl}"] * bool(scl)
    return Sources(
        top or str(resolved.get("DESIGN_NAME") or ""), [f for f in files if f],
        found("VERILOG_INCLUDE_DIRS"), defines, _strings(resolved.get("SYNTH_PARAMETERS")),
        [m for m in models if m], bool(resolved.get("USE_SLANG")), root)


def _strings_list(value: Any) -> list[str]:
    """Like ``_strings``, for resolved paths, which may contain spaces."""
    return [value] if isinstance(value, str) else [str(v) for v in value or []]


def run_netlist(run: Path, patterns: tuple[str, ...] = ("-yosys-jsonheader/*.h.json",
                                                       "-yosys-synthesis/*.nl.v.json")
                ) -> Optional[Path]:
    """The newest netlist JSON that a run holds, best kind first."""
    for pattern in patterns:
        hits = sorted(run.glob("*" + pattern))
        if hits:
            return hits[-1]
    return None


def _load_run(run: Path, top: Optional[str]) -> Loaded:
    resolved = load_json(run / "resolved.json")
    root = detect(run, resolved).repo_root
    notes: list[str] = []
    try:
        data = elaborate(_run_sources(run, resolved, root, top, notes), notes)
        return Loaded(data, RTL, top or resolved.get("DESIGN_NAME"), notes, run, resolved, root)
    except InspectError as e:
        reason = str(e)
    fallback = run_netlist(run)
    if fallback is None:
        raise InspectError(
            f"no block structure for {run}: {reason}. The run holds no netlist either")
    data = read_netlist(fallback)
    kind = RUN_HEADER if fallback.name.endswith(".h.json") else POST_SYNTH
    lost = {
        RUN_HEADER: "Blocks are recovered from names. Wires that only pass through a block "
                    "are missing, so an arrow may skip the block in between, and bus widths "
                    "can be too small.",
        POST_SYNTH: "Only registers and named nets can be assigned to a block. The rest is "
                    "shown as unassigned logic, and unused or merged signals are gone.",
    }[kind]
    notes = [f"Drawn from the run's own flattened netlist ({fallback.relative_to(run)}), "
             f"because {reason}. {lost}"]
    return Loaded(data, kind, top or resolved.get("DESIGN_NAME"), notes, run, resolved, root)


def load(path: str | Path, top: Optional[str] = None) -> Loaded:
    """Find and read the netlist for ``path``."""
    path = Path(path)
    if not path.exists():
        raise InspectError(f"{path} does not exist")
    if path.is_file() and path.suffix == ".json":
        if "modules" in load_json(path):
            return Loaded(read_netlist(path), NETLIST, top)
    if path.is_dir() and looks_like_run(path):
        return _load_run(path, top)
    try:
        src, root = design_sources(path, top)
    except InspectError:
        runs = find_runs(path) if path.is_dir() else []
        if not runs:
            raise
        got = _load_run(runs[-1], top)
        got.notes.insert(0, f"Read from the newest run, {runs[-1].name}.")
        return got
    notes: list[str] = []
    try:
        return Loaded(elaborate(src, notes), RTL, src.top, notes, root=root)
    except NoYosys:
        runs = find_runs(path) if path.is_dir() else []
        run = next((r for r in reversed(runs) if run_netlist(r)), None)
        if run is None:
            raise
    got = _load_run(run, top)
    got.notes.insert(0, f"Read from the run {run.name}, because Yosys is not on PATH. Changes "
                        "made to the sources after that run are not shown.")
    return got
