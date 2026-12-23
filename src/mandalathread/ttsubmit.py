"""Build a Tiny Tapeout submission from a design and the official template.

The shuttle tag, workflows, test Makefile and LibreLane settings come from a checkout of
Tiny Tapeout's own template, so they are as current as that checkout. The design brings
``info.yaml``, ``docs/``, ``src/`` and ``test/``.

``info.yaml``, the docs, the sources and the ports of the top module are checked against
the rules of tt-support-tools (read at a329b99, 2026-12-10). If one is broken, nothing is
written. A bundle that passes can still fail in the real flow: hardening, the precheck
and the gate-level test run on Tiny Tapeout's side.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from . import _yosys
from .evidence import clip
from .pdk import KNOWN_PDKS, PdkProfile, profile_for
from .targets import TILE_SIZES_UM

_PORTS = {
    "clk": ("input", 1), "ena": ("input", 1), "rst_n": ("input", 1),
    "ui_in": ("input", 8), "uio_in": ("input", 8),
    "uo_out": ("output", 8), "uio_out": ("output", 8), "uio_oe": ("output", 8),
}
_PINS = [f"{group}[{i}]" for group in ("ui", "uo", "uio") for i in range(8)]
_UA_PINS = [f"ua[{i}]" for i in range(6)]
#: what a test run leaves behind, and the Makefile, which comes from the template
_NOT_COPIED = ("__pycache__", "sim_build", "runs", "Makefile", "results.xml", "*.vcd",
               "*.fst", "gate_level_netlist.v")
_ACTION_TAG = re.compile(r"(TinyTapeout/tt-gds-action(?:/[\w./-]+)?@)([\w.-]+)")
_ACTION_PDK = re.compile(r"^(\s*pdk:\s*)([\w-]+).*$", re.MULTILINE)


class _TemplateError(Exception):
    """The template is missing, or does not look the way this module expects."""


@dataclass
class ScaffoldResult:
    out_dir: Path
    files: list[str] = field(default_factory=list)
    #: rules that the design breaks; if there are any, nothing was written
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pdk: Optional[str] = None
    shuttle: Optional[str] = None
    template: Optional[str] = None  # where the template came from, with its commit

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "out_dir": str(self.out_dir),
            "files": self.files,
            "errors": self.errors,
            "warnings": self.warnings,
            "pdk": self.pdk,
            "shuttle": self.shuttle,
            "template": self.template,
        }


# --- the rules ----------------------------------------------------------------


def validate_info(info: Any, pdk: str = "sky130A") -> list[str]:
    """What tt-support-tools would reject in the content of ``info.yaml``."""
    if not isinstance(info, dict) or not isinstance(info.get("project"), dict):
        return ["info.yaml: there is no project section"]
    project, errors = info["project"], []
    if info.get("yaml_version") != 6:
        errors.append("yaml_version must be 6")
    for key in ("title", "author", "description", "language"):
        if project.get(key) in (None, ""):
            errors.append(f"project.{key} is empty")
    if project.get("language") == "Wokwi":
        errors.append("a Wokwi project needs Tiny Tapeout's Wokwi template")
    if project.get("analog_pins"):
        errors.append("an analog project needs Tiny Tapeout's analog template")
    elif project.get("uses_vapwr", project.get("uses_3v3")):
        errors.append("project.uses_vapwr needs an analog project")

    profile = profile_for(pdk)
    family = profile.family if profile else ""
    sizes = [*TILE_SIZES_UM.get(family, {}),
             *(["micro"] if family != "ihp-sg13g2" else [])]
    if project.get("tiles") not in sizes:
        errors.append(f"project.tiles is {project.get('tiles')!r}; {pdk} has "
                      f"{', '.join(sizes)}")
    top = project.get("top_module")
    if not isinstance(top, str) or not re.fullmatch(r"tt_um_\w+", top):
        errors.append("project.top_module must be a name that starts with tt_um_")
    elif top.startswith("tt_um_microtile_group_"):
        errors.append("project.top_module must not start with tt_um_microtile_group_")
    sources = project.get("source_files")
    if not isinstance(sources, list) or not sources:
        errors.append("project.source_files must list the source files")
    else:
        for s in sources:
            if not isinstance(s, str) or not re.fullmatch(r"[\w./+-]+", s) \
                    or s.startswith("/") or ".." in s.split("/"):
                errors.append(f"project.source_files: {s!r} is not a plain path in src/")
    clock = project.get("clock_hz")
    if not isinstance(clock, int) or isinstance(clock, bool):
        errors.append("project.clock_hz must be an integer (0 if there is no clock)")

    pinout = info.get("pinout")
    if not isinstance(pinout, dict):
        errors.append("the pinout section is missing")
    else:
        # The analog pins may be listed, but only all of them.
        pins = _PINS + (_UA_PINS if pinout.get("ua[0]") is not None else [])
        missing = [p for p in pins if pinout.get(p) is None]
        extra = [str(p) for p in pinout if p not in pins]
        if missing:
            errors.append(f"pinout: missing {', '.join(missing)}")
        if extra:
            errors.append(f"pinout: remove {', '.join(extra)}")
        if not missing and all(pinout[p] == "" for p in _PINS):
            errors.append("pinout: every pin is empty; name the pins you use")
    return [f"info.yaml: {e}" for e in errors]


def _check_docs(info_md: Path) -> list[str]:
    if not info_md.is_file():
        return ["docs/info.md is missing"]
    text = info_md.read_text(encoding="utf-8", errors="replace")
    return [f"docs/info.md: the section '{title}' still has the template's text"
            for title, stub in (("How it works", "Explain how your project works"),
                                ("How to test", "Explain how to use your project"))
            if f"# {title}\n\n{stub}" in text]


def _check_sources(src: Path, project: dict[str, Any]
                   ) -> tuple[list[str], list[str]]:
    """(errors, warnings) for the listed files and the ports of the top module."""
    top, names = project["top_module"], project["source_files"]
    missing = [n for n in names if not (src / n).is_file()]
    if missing:
        return [f"src/{n} is listed in info.yaml but does not exist" for n in missing], []
    defines = re.compile(rf"(?:^|\s)module\s+{top}\b", re.MULTILINE)
    count = sum(len(defines.findall((src / n).read_text(errors="replace")))
                for n in names)
    if count != 1:
        return [f"{top} is defined {count} times in the source files, not once"], []
    if project.get("tiles") == "micro" or any(n.endswith(".vhdl") for n in names):
        return [], [f"The ports of {top} were not checked: that needs Verilog and a "
                    f"normal tile."]
    try:
        with tempfile.TemporaryDirectory(prefix="mandalathread-tt-") as d:
            out = Path(d) / "ports.json"
            _yosys.run(["read_verilog -lib -sv -nodpi "
                        + " ".join(_yosys.quote(src / n) for n in names),
                        f"hierarchy -top {top}", "proc",
                        f"write_json {_yosys.quote(out)}"], timeout=120)
            ports = json.loads(out.read_text())["modules"][top]["ports"]
    except FileNotFoundError:
        return [], [f"The ports of {top} were not checked: Yosys is not installed."]
    except _yosys.YosysError as e:
        return [f"Yosys cannot read the sources: {e}"], []
    found = {k: (p["direction"], len(p["bits"])) for k, p in ports.items()}
    errors = []
    for name in sorted(_PORTS.keys() | found.keys()):
        want, got = _PORTS.get(name), found.get(name)
        if want is None:
            errors.append(f"{top} has a port {name}, which Tiny Tapeout does not allow")
        elif got != want:
            errors.append(f"{top} needs the port {name} as {want[0]} with {want[1]} "
                          f"bit(s)" + (f", not {got[0]} with {got[1]}" if got else ""))
    return errors, []


# --- the template -------------------------------------------------------------


def _fetch(url: str, into: Path) -> Path:
    try:
        proc = subprocess.run(
            ["git", "clone", "--quiet", "--depth", "1", url, str(into)],
            capture_output=True, text=True, timeout=300,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise _TemplateError(f"git cannot fetch {url}: {e}") from None
    if proc.returncode != 0:
        raise _TemplateError(f"git cannot fetch {url}: {clip(proc.stderr.strip())}")
    return into


def _commit(template: Path) -> str:
    """The commit of a checkout, as ``@<hash>``; empty if it is not one."""
    if not (template / ".git").exists():
        return ""
    try:
        proc = subprocess.run(["git", "-C", str(template), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True)
    except OSError:
        return ""
    return f"@{proc.stdout.strip()}" if proc.returncode == 0 else ""


def _edit(path: Path, pattern: re.Pattern, new: str) -> None:
    """Replace every match of ``pattern``; the template must have at least one."""
    text, n = pattern.subn(lambda m: new, path.read_text(encoding="utf-8"))
    if not n:
        raise _TemplateError(f"{path.name} in the template has no line that matches "
                             f"{pattern.pattern!r}")
    path.write_text(text, encoding="utf-8")


def _set_target(work: Path, profile: PdkProfile, shuttle: Optional[str]
                ) -> tuple[str, Optional[str]]:
    """Point the workflows at the PDK and the shuttle. Returns the tag that is used, and
    the template's own tag if that is another one."""
    flows = sorted((work / ".github" / "workflows").glob("*.y*ml"))
    text = (work / ".github" / "workflows" / "gds.yaml").read_text(encoding="utf-8")
    tag, pdk = _ACTION_TAG.search(text), _ACTION_PDK.search(text)
    if not tag or not pdk:
        raise _TemplateError("gds.yaml in the template names no shuttle or no PDK")
    have, want = pdk.group(2), profile.default_pdk
    if have != want and not (have.startswith("ihp-") and want.startswith("ihp-")):
        raise _TemplateError(f"the template is for {have}, not for {want}")
    for f in flows:
        old = f.read_text(encoding="utf-8")
        new = _ACTION_TAG.sub(lambda m: m.group(1) + (shuttle or m.group(2)), old)
        if have != want:
            new = _ACTION_PDK.sub(lambda m: m.group(1) + want, new)
        if new != old:
            f.write_text(new, encoding="utf-8")
    if have != want:
        _edit(work / "test" / "Makefile", re.compile(r"^PDK \?= .*$", re.MULTILINE),
              f"PDK ?= {want}")
    used = shuttle or tag.group(2)
    return used, (tag.group(2) if used != tag.group(2) else None)


def _add_design(design: Path, work: Path, project: dict[str, Any]) -> list[str]:
    """Put the design into the template. Returns warnings."""
    try:
        example = yaml.safe_load((work / "info.yaml").read_text(encoding="utf-8"))["project"]
        names, example_top = list(example["source_files"]), str(example["top_module"])
    except (yaml.YAMLError, KeyError, TypeError):
        raise _TemplateError("info.yaml in the template has no project") from None
    for path in (work / "src").iterdir():
        if path.name in names:
            path.unlink()
    shutil.copy(design / "info.yaml", work / "info.yaml")
    junk = shutil.ignore_patterns("__pycache__", "sim_build", "runs")
    shutil.copytree(design / "src", work / "src", dirs_exist_ok=True, ignore=junk)
    shutil.copytree(design / "docs", work / "docs", dirs_exist_ok=True, ignore=junk)

    top, test, makefile = project["top_module"], work / "test", work / "test" / "Makefile"
    _edit(makefile, re.compile(r"^PROJECT_SOURCES\s*=.*$", re.MULTILINE),
          "PROJECT_SOURCES = " + " ".join(project["source_files"]))
    warnings = []
    own_tb = design / "test" / "tb.v"
    if not own_tb.is_file():
        _edit(test / "tb.v", re.compile(rf"\b{re.escape(example_top)}\b"), top)

    modules = sorted(p.stem for p in (design / "test").glob("*.py")
                     if p.stem == "test" or p.stem.startswith("test_"))
    if modules:
        (test / "test.py").unlink(missing_ok=True)
    if (design / "test").is_dir():
        shutil.copytree(design / "test", test, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(*_NOT_COPIED))
    if (design / "test" / "Makefile").is_file():
        warnings.append("test/Makefile is the template's. If your own one has more "
                        "settings, add them to it.")
    if modules:
        _edit(makefile, re.compile(r"^COCOTB_TEST_MODULES\s*=.*$", re.MULTILINE),
              "COCOTB_TEST_MODULES = " + ",".join(modules))
        if not own_tb.is_file():
            warnings.append("Your tests now run through test/tb.v, so `dut` is the "
                            "testbench and not your module. Run `make -B` in test/ "
                            "before you submit.")
    else:
        warnings.append("The design has no cocotb test. test/test.py is still the "
                        "template's example and will fail; write a test for your design.")
    if not (design / "src" / "config.json").is_file():
        warnings.append("src/config.json has the template's LibreLane settings. Copy "
                        "your own settings, such as CLOCK_PERIOD, into it.")
    return warnings


def scaffold(
    design_dir: str | Path,
    out_dir: str | Path,
    *,
    template: str | Path | None = None,
    pdk: str = "sky130A",
    shuttle: Optional[str] = None,
) -> ScaffoldResult:
    """Write a submission repository for ``design_dir`` into ``out_dir``.

    ``template`` is a checkout of the Tiny Tapeout Verilog template for the PDK; without
    it, ``git`` fetches the current one from GitHub. ``shuttle`` replaces the shuttle tag
    of the template. Look at ``errors`` in the result: if it is not empty, nothing was
    written.
    """
    design, out = Path(design_dir), Path(out_dir)
    if not (design / "info.yaml").is_file():
        raise FileNotFoundError(f"{design / 'info.yaml'} not found; need a TT info.yaml")
    result = ScaffoldResult(out_dir=out)
    profile = profile_for(pdk)
    if profile is None:
        result.errors.append(f"unknown PDK {pdk!r}; use one of "
                             f"{', '.join(p.default_pdk for p in KNOWN_PDKS.values())}")
        return result
    result.pdk = profile.default_pdk
    if shuttle is not None and not re.fullmatch(r"[\w.-]+", shuttle):
        result.errors.append(f"{shuttle!r} is not a shuttle tag")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        result.errors.append(f"{out} is not an empty directory")

    try:
        info = yaml.safe_load((design / "info.yaml").read_text(encoding="utf-8"))
        bad_info = validate_info(info, profile.default_pdk)
    except yaml.YAMLError as e:
        bad_info = [f"info.yaml is not valid YAML: {clip(str(e))}"]
    result.errors += bad_info + _check_docs(design / "docs" / "info.md")
    if not bad_info:
        errors, warnings = _check_sources(design / "src", info["project"])
        result.errors += errors
        result.warnings += warnings
    if result.errors:
        return result

    if not profile.validated:
        result.warnings.append(f"We have not hardened a design on {result.pdk}.")
    with tempfile.TemporaryDirectory(prefix="mandalathread-tt-") as d:
        try:
            source = Path(template) if template is not None else \
                _fetch(profile.tt_template, Path(d) / "template")
            for name in ("info.yaml", "src", "test/Makefile", "test/tb.v",
                         ".github/workflows/gds.yaml"):
                if not (source / name).exists():
                    raise _TemplateError(f"{source} is not a Tiny Tapeout Verilog "
                                         f"template: it has no {name}")
            work = Path(d) / "bundle"
            shutil.copytree(source, work, symlinks=True,
                            ignore=shutil.ignore_patterns(".git"))
            result.shuttle, other = _set_target(work, profile, shuttle)
            result.warnings += _add_design(design, work, info["project"])
        except _TemplateError as e:
            result.errors.append(str(e))
            return result
        if other:
            result.warnings.append(f"The template is for {other}, and you asked for "
                                   f"{shuttle}. Check that this shuttle exists.")
        result.template = f"{template or profile.tt_template}{_commit(source)}"
        shutil.copytree(work, out, symlinks=True, dirs_exist_ok=True)
        result.files = sorted(str(p.relative_to(work)) for p in work.rglob("*")
                              if p.is_file())
    return result
