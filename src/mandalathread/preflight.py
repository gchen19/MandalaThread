"""Check a project before hardening it.

Many failed Tiny Tapeout jobs never reach LibreLane: an empty title in
``info.yaml`` or a source file that is not there stops ``tt_tool.py`` first, and no
run directory exists to diagnose. This repeats those checks, in the same words, in
a fraction of a second and all at once (the official tool stops at the first group
that fails).

The rules are those of tt-support-tools ``project_info.py`` and ``project.py``
(a329b99, 2026-12-10). For wafer.space, only what the project template itself shows
is checked: the files its Makefile and config refer to. For any other LibreLane project,
the rules are those of LibreLane 3.0.4 ``config/config.py`` and ``variable.py``: it refuses
a config, and makes no run directory, for a file that is not there, and in YAML also for a
switch that is not true or false and for a key it does not know.

Two promises:

* An **error** is something the official tool rejects. The YAML reader below covers
  the subset ``info.yaml`` uses. When it meets anything else, the result is "not
  checked", not a guess.
* **No errors** is not "will harden". What was not looked at is listed.

Standard library only: this module is on the path of the CI doctor.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from os.path import exists, isdir, isfile  # unlike Path's, these never raise
from pathlib import Path
from typing import Any, Optional

from .diagnose import _code, _md, _plain
from .known_settings import KNOWN_IN, NAMES, SWITCHES
from .targets import GENERIC, TARGETS, TINYTAPEOUT, WAFER_SPACE, Target
from .targets import read_tile_table, tile_family

ERROR = "error"  # the official tool stops here
WARNING = "warning"  # it goes on, but the result is probably not what you want
NOTE = "note"  # harmless, worth knowing

SCHEMA_VERSION = 1
MAX_TEXT_BYTES = 20_000_000

#: Tiny Tapeout writes these over whatever src/config.json says (librelane_utils.py)
TT_FORCED_KEYS = ("DESIGN_NAME", "VERILOG_FILES", "DIE_AREA", "FP_DEF_TEMPLATE",
                  "VDD_PIN", "GND_PIN", "RT_MAX_LAYER")
#: LibreLane stops when one of these names a file that does not exist
FILE_KEYS = ("PNR_SDC_FILE", "SIGNOFF_SDC_FILE", "FALLBACK_SDC", "PDN_CFG")


# ------------------------------------------------- the YAML that info.yaml uses

class YamlError(ValueError):
    """The text is not valid YAML; PyYAML rejects it too."""

    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line, self.message = line, message


class YamlUnsure(Exception):
    """Possibly valid YAML that this reader does not cover."""

    def __init__(self, line: int):
        super().__init__(f"line {line}")
        self.line = line


class _Unknown:
    def __repr__(self) -> str:
        return "UNKNOWN"


UNKNOWN = _Unknown()  # a value that is there but was not understood


@dataclass
class Node:
    value: Any  # str, int, float, bool, None, dict[str, Node], list[Node], UNKNOWN
    line: int


_BOOL = re.compile(r"(?:yes|no|true|false|on|off)", re.I)
_BOOL_CASED = re.compile(r"[a-z]+|[A-Z][a-z]+|[A-Z]+")
_INT = re.compile(r"[-+]?(?:0b[01_]+|0x[0-9a-fA-F_]+|0[0-7_]*|[1-9][0-9_]*)")
_FLOAT = re.compile(r"[-+]?(?:[0-9][0-9_]*\.[0-9_]*(?:[eE][-+][0-9]+)?"
                    r"|\.[0-9][0-9_]*(?:[eE][-+][0-9]+)?)")
_ODD_SCALAR = re.compile(  # dates, base-60 numbers, inf, nan, merge and value keys
    r"[-+]?\d[\d_]*(?::[0-5]?\d)+(?:\.[\d_]*)?|\d{4}-\d\d?-\d\d?.*"
    r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)|<<|=")
_DQ_ESCAPES = '0abt\tnvfre "\\/N_LPxuU'  # what YAML allows after a backslash
_ESCAPES = {"n": "\n", "t": "\t"}  # those read here; the others are UNKNOWN
_NOT_PRINTABLE = re.compile("[^\t\n\r\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _scalar(s: str) -> Any:
    """An unquoted value, typed as YAML 1.1 (PyYAML) does it."""
    if s in ("", "~", "null", "Null", "NULL"):
        return None
    if _BOOL.fullmatch(s) and _BOOL_CASED.fullmatch(s):
        return s.lower() in ("yes", "true", "on")
    if _INT.fullmatch(s):
        try:
            t = s.replace("_", "")
            return int(t, 8 if re.fullmatch(r"[-+]?0[0-7]+", t) else 0)
        except ValueError:
            return UNKNOWN
    if _FLOAT.fullmatch(s):
        try:
            return float(s.replace("_", ""))
        except ValueError:
            return UNKNOWN
    return UNKNOWN if _ODD_SCALAR.fullmatch(s) else s


class _Reader:
    """Block mappings and lists, quoted, plain and block scalars, one-level flow
    lists. Every value keeps its line number."""

    def __init__(self, text: str):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if text.startswith("\ufeff"):
            text = text[1:]
        m = _NOT_PRINTABLE.search(text)
        if m:
            raise YamlError(text.count("\n", 0, m.start()) + 1,
                            f"a control character ({m.group()!r}) is not allowed")
        self.lines = text.split("\n")
        self.i = 0
        for n, line in enumerate(self.lines, 1):
            if re.search("[\x85\u2028\u2029]", line):
                raise YamlUnsure(n)
        #: after a construct we only skipped, an "error" may be our own mistake
        self.unsure = False

    def error(self, line: int, message: str) -> Exception:
        return YamlUnsure(line) if self.unsure else YamlError(line, message)

    def read(self) -> Node:
        if self.lines[0].rstrip(" ") == "---":
            self.i = 1
        node = self.block(-1)
        left = self.peek()
        if left:
            raise self.error(left[2], "this line does not line up with the lines above it")
        return node

    def peek(self) -> Optional[tuple[int, str, int]]:
        """(indent, text, line number) of the next line with content."""
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            text = raw.lstrip(" ")
            if text.startswith("\t"):
                raise self.error(self.i + 1, "a tab is used as indentation; use spaces")
            if text and not text.startswith("#"):
                if raw.startswith(("---", "...", "%")):
                    raise YamlUnsure(self.i + 1)
                return len(raw) - len(text), text, self.i + 1
            self.i += 1
        return None

    def block(self, parent: int) -> Node:
        """The value that starts on the next line, if it is indented enough."""
        nxt = self.peek()
        if nxt is None or nxt[0] <= parent:
            return Node(None, nxt[2] if nxt else len(self.lines))
        indent, text, line = nxt
        if _is_item(text):
            return Node(self.sequence(indent), line)
        if self.split_key(text, line, required=False):
            return Node(self.mapping(indent), line)
        self.i += 1
        return Node(self.inline(text, line, parent), line)

    def mapping(self, indent: int) -> dict[str, Node]:
        out: dict[str, Node] = {}
        while True:
            nxt = self.peek()
            if nxt is None or nxt[0] < indent:
                return out
            at, text, line = nxt
            if at > indent:
                raise self.error(line, "this line is indented further than the line "
                                       "above it")
            if _is_item(text):
                raise self.error(line, "a list item is not expected here")
            split = self.split_key(text, line)
            assert split is not None
            key, rest = split
            self.i += 1
            if rest and not rest.startswith("#"):
                out[key] = Node(self.inline(rest, line, indent), line)
                continue
            nxt = self.peek()
            if nxt and nxt[0] == indent and _is_item(nxt[1]):
                out[key] = Node(self.sequence(indent), line)
            else:
                out[key] = Node(self.block(indent).value, line)

    def sequence(self, indent: int) -> list[Node]:
        out: list[Node] = []
        while True:
            nxt = self.peek()
            if nxt is None or nxt[0] < indent:
                return out
            at, text, line = nxt
            if at > indent:
                raise self.error(line, "this line is indented further than the line "
                                       "above it")
            if not _is_item(text):
                return out
            self.i += 1
            rest = text[1:].lstrip(" ")
            if not rest or rest.startswith("#"):
                out.append(Node(self.block(indent).value, line))
            elif _is_item(rest) or (rest[0] not in "[{|>&*!"
                                    and self.split_key(rest, line, required=False)):
                self.skip(indent)
                out.append(Node(UNKNOWN, line))
            else:
                out.append(Node(self.inline(rest, line, indent), line))

    def skip(self, parent: int) -> None:
        self.unsure = True
        while True:
            nxt = self.peek()
            if nxt is None or nxt[0] <= parent:
                return
            self.i += 1

    def split_key(self, text: str, line: int, required: bool = True
                  ) -> Optional[tuple[str, str]]:
        """``key: rest``, or None (or an error) if this line is not one."""
        c = text[0]
        if (c in "&*![]{},|>" or (c in "?:" and text[1:2] in ("", " "))):
            if required:
                raise YamlUnsure(line)
            return None
        if c in "\"'":
            end = _quote_end(text, 1, c)
            after = text[end + 1:].lstrip(" ") if end >= 0 else ""
            if after[:1] == ":" and after[1:2] in ("", " "):
                if "\\" in text[:end] or "''" in text[1:end]:
                    raise YamlUnsure(line)
                return text[1:end], after[1:].lstrip(" ")
            if required:
                raise self.error(line, "expected `key: value`")
            return None
        m = re.search(r":(?=[ \t]|$)", text)
        hash_at = text.find(" #")
        if m is None or 0 <= hash_at < m.start():
            if required:
                raise self.error(line, "expected `key: value` (with a space after the colon)")
            return None
        key, rest = text[:m.start()], text[m.end():].lstrip(" ")
        if key == "<<":
            raise YamlUnsure(line)
        if "\t" in key or rest.startswith("\t"):
            raise self.error(line, "there is a tab next to the colon; use spaces")
        if key[:1] in ("@", "`", "%"):
            raise self.error(line, f"a name cannot start with {key[0]}")
        return key.rstrip(" "), rest

    def inline(self, text: str, line: int, parent: int) -> Any:
        """The value that starts with ``text``; ``self.i`` is already on the next line."""
        c = text[0]
        if c in "\"'":
            return self.quoted(text, line, parent)
        if c == "[":
            return self.flow_list(text, line, parent)
        if c in "|>":
            return self.block_scalar(text, line, parent)
        if c in "&*!{}],?" and not (c == "?" and text[1:2] not in ("", " ")):
            self.skip(parent)
            return UNKNOWN
        if c in "@`%":
            raise self.error(line, f"a value cannot start with {c} unless it is in quotes")
        if _is_item(text):
            raise self.error(line, "a value cannot start with a dash and a space unless "
                                   "it is in quotes")
        return self.plain(text, line, parent)

    def after_value(self, line: int, rest: str, parent: int) -> None:
        """What may follow a finished value: a comment, then a line that lines up."""
        rest = rest.lstrip(" ")
        if rest.startswith("\t"):
            raise self.error(line, "there is a tab after the value; use spaces")
        if rest and not rest.startswith("#"):
            raise self.error(line, "there is text after the closing quote")
        nxt = self.peek()
        if nxt and nxt[0] > parent:
            raise self.error(nxt[2], "this line is indented further than the line above it")

    def quoted(self, text: str, line: int, parent: int) -> Any:
        q, parts, pos = text[0], [], 1
        while True:
            end = _quote_end(text, pos, q)
            body = text[pos:end] if end >= 0 else text[pos:]
            if q == '"':
                for bad in re.finditer(r"\\(.)", body.replace("\\\\", "")):
                    if bad.group(1) not in _DQ_ESCAPES:
                        raise self.error(line, f"\\{bad.group(1)} is not a valid escape in "
                                               "double quotes; use single quotes")
            parts.append(body.strip(" ") if parts else body)
            if end >= 0:
                break
            if self.i >= len(self.lines):
                raise self.error(line, "the quote that opens here is never closed")
            text, pos = self.lines[self.i], 0
            if text.startswith(("---", "...")):
                raise YamlUnsure(self.i + 1)
            self.i += 1
        rest = text[end + 1:].lstrip(" ")
        if len(parts) > 1 and rest and not rest.startswith("#"):
            raise self.error(line, "the quote that opens here is not closed on this line")
        self.after_value(line, rest, parent)
        value = " ".join(parts)
        if q == "'":
            return value.replace("''", "'")
        if re.search(r'\\[^"\\/nt]', value.replace("\\\\", "")):
            return UNKNOWN
        return re.sub(r'\\(["\\/nt])', lambda m: _ESCAPES.get(m[1], m[1]), value)

    def plain(self, text: str, line: int, parent: int) -> Any:
        parts = []
        while True:
            body, comment = text, False
            m = re.search(r" #", text)
            if m:
                body, comment = text[:m.start()], True
            if "\t" in body:
                raise self.error(line, "there is a tab in an unquoted value; use spaces")
            body = body.rstrip(" ")
            if re.search(r":(?: |$)", body):
                raise self.error(line, (
                    "this line is indented further than the line above it" if parts else
                    "an unquoted value cannot contain a colon followed by a space; put "
                    "the value in quotes"))
            parts.append(body)
            if comment:
                self.after_value(line, "", parent)
                break
            # A plain value may go on, indented, on the next lines.
            j = self.i
            while j < len(self.lines) and not self.lines[j].strip(" "):
                j += 1
            if j >= len(self.lines):
                break
            raw = self.lines[j]
            text = raw.lstrip(" ")
            if len(raw) - len(text) <= parent:
                break
            if text.startswith("#"):
                self.after_value(line, "", parent)
                break
            line, self.i = j + 1, j + 1
        return _scalar(parts[0]) if len(parts) == 1 else " ".join(parts)

    def flow_list(self, text: str, line: int, parent: int) -> Any:
        """``[a, "b"]``, possibly over several lines."""
        start = self.i
        while True:
            m = re.match(r"""\[((?:[^\[\]{}"'#]|"[^"\\]*"|'[^']*')*)\](.*)$""", text)
            if m:
                break
            if self.i >= len(self.lines) or self.i - start > 200 \
                    or re.search(r"[{#\\\t]", text) or text.count("[") > 1:
                raise YamlUnsure(line)
            text += " " + self.lines[self.i].strip(" ")
            self.i += 1
        rest = m.group(2).lstrip(" ")
        if (rest and not rest.startswith("#")) or "\t" in m.group(1):
            raise YamlUnsure(line)
        self.after_value(line, rest, parent)
        parts = [""]
        for token in re.findall(r"""\"[^"]*"|'[^']*'|[^,"']+|,""", m.group(1)):
            if token == ",":
                parts.append("")
            else:
                parts[-1] += token
        parts = [p.strip(" ") for p in parts]
        if not parts[-1]:  # an empty list, or a comma after the last entry
            parts.pop()
        items = []
        for p in parts:
            if re.fullmatch(r"""\"[^"]*"|'[^']*'""", p):
                items.append(Node(p[1:-1], line))
            elif not p or re.search(r"""^[&*!?|>@`%-]|: |:$|["']""", p):
                raise YamlUnsure(line)
            else:
                items.append(Node(_scalar(p), line))
        return items

    def block_scalar(self, text: str, line: int, parent: int) -> str:
        if not re.fullmatch(r"[|>][-+]? *(?: #.*)?", text):
            raise YamlUnsure(line)
        out: list[str] = []
        level = None
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip(" "):
                at = len(raw) - len(raw.lstrip(" "))
                if at <= max(parent, -1):
                    break
                level = at if level is None else level
                if at < level:
                    raise YamlUnsure(self.i + 1)
            out.append(raw.strip(" "))
            self.i += 1
        body = "\n".join(out).strip("\n")
        return body + "\n" if body and "-" not in text[:3] else body


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _quote_end(text: str, pos: int, q: str) -> int:
    """Index of the closing quote, or -1."""
    while pos < len(text):
        if q == '"' and text[pos] == "\\":
            pos += 2
        elif text[pos] == q:
            if q == "'" and text[pos + 1:pos + 2] == "'":
                pos += 2
            else:
                return pos
        else:
            pos += 1
    return -1


def read_yaml(text: str) -> Node:
    """Raises :class:`YamlError` for what is certainly broken and
    :class:`YamlUnsure` for what this reader does not cover."""
    try:
        return _Reader(text).read()
    except RecursionError:
        raise YamlUnsure(1) from None


def unknown_lines(node: Node) -> list[int]:
    """Where :data:`UNKNOWN` values are."""
    if node.value is UNKNOWN:
        return [node.line]
    inner = node.value.values() if isinstance(node.value, dict) else \
        node.value if isinstance(node.value, list) else ()
    return [n for x in inner for n in unknown_lines(x)]


def _show(node: Node) -> str:
    if isinstance(node.value, (dict, list)):
        return "a list" if isinstance(node.value, list) else "a mapping"
    return str(node.value)


# --------------------------------------------------------------- the result

@dataclass
class Problem:
    level: str
    file: str  # relative to the project
    line: Optional[int]
    message: str
    fix: str = ""
    #: a warning that is the likely reason if LibreLane made no run at all
    may_stop: bool = False

    @property
    def where(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file


@dataclass
class Preflight:
    target: str  # targets.*
    config: str = ""  # the LibreLane config of a project that is for no shuttle
    problems: list[Problem] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)

    @property
    def is_project(self) -> bool:
        return self.target != GENERIC or bool(self.config)

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.level == ERROR]

    @property
    def stoppers(self) -> list[Problem]:
        """What can have kept LibreLane from making a run, most certain first."""
        return self.errors + [p for p in self.problems if p.may_stop and p.level != ERROR]

    @property
    def ok(self) -> bool:
        return self.is_project and not self.errors

    @property
    def title(self) -> str:
        return Target(self.target).title

    @property
    def headline(self) -> str:
        if not self.is_project:
            return "This is not a Tiny Tapeout, wafer.space or LibreLane project."
        if not self.errors:
            return f"The {self.title} preflight check found no errors."
        first = self.errors[0]
        more = len(self.errors) - 1
        return (f"The {self.title} preflight check failed: {first.message} ({first.where})"
                + (f", and {more} more error{'s' if more > 1 else ''}." if more else "."))

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "target": self.target, "ok": self.ok,
                "headline": self.headline,
                "problems": [{k: v for k, v in asdict(p).items() if v not in (None, "", False)}
                             for p in self.problems],
                "not_checked": self.not_checked}


class _Check:
    """Shared by the per-target checks: the project and what was found so far."""

    def __init__(self, root: Path, target: str):
        self.root = root
        self.out = Preflight(target)

    def add(self, level: str, file: str, line: Optional[int], message: str,
            fix: str = "") -> None:
        self.out.problems.append(Problem(level, file, line, message, fix))

    def skip(self, what: str) -> None:
        self.out.not_checked.append(what)

    def text(self, rel: str) -> Optional[str]:
        """A project file as strict UTF-8, as the official tools open it."""
        path = self.root / rel
        try:
            if not path.resolve().is_relative_to(self.root.resolve()):
                self.skip(f"{rel}: it is outside the project")
                return None
            if not isfile(path) or path.stat().st_size > MAX_TEXT_BYTES:
                self.skip(f"{rel}: not a file, or too large")
                return None
            data = path.read_bytes()
        except (OSError, RuntimeError):  # RuntimeError: a symlink loop, before 3.13
            self.skip(f"{rel}: it cannot be read")
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as e:
            self.add(ERROR, rel, data.count(b"\n", 0, e.start) + 1,
                     "The file is not valid UTF-8", "Save it as UTF-8.")
            return None

    def config_files(self, config: dict[str, Any], base: str, file: str,
                     line_of: Any) -> None:
        """``dir::`` paths of a LibreLane config that must exist."""
        for key in FILE_KEYS:
            v = config.get(key)
            if not isinstance(v, str) or not v.startswith("dir::") or "$" in v:
                continue
            rel = v[len("dir::"):]
            if not re.search(r"[*?\[]", rel) and not exists(self.root / base / rel):
                start = f"to {base}/" if base else "to the config file"
                self.add(ERROR, file, line_of(key),
                         f"{key} points to {rel}, which does not exist",
                         f"The path is relative {start}. LibreLane stops when it "
                         "reads the config.")

    def json_error(self, rel: str, text: str, e: json.JSONDecodeError) -> None:
        if text.startswith("\ufeff"):
            self.add(ERROR, rel, 1, f"{rel} starts with an invisible byte order mark, which JSON "
                     "does not allow", "Save it as UTF-8 without BOM.")
            return
        self.add(ERROR, rel, e.lineno, f"{rel} is not valid JSON: {e.msg}", _conflict(text) or
                 "A missing comma, or a comma after the last entry, is the usual cause.")


def _conflict(text: str) -> str:
    m = re.search(r"^<{7} ", text, re.M)
    return "" if m is None else (
        f"Line {text.count(chr(10), 0, m.start()) + 1} has a git merge conflict marker. Keep one "
        "side and delete the marker lines.")


# ------------------------------------------------------------- Tiny Tapeout

_TOP = r"(?:^|[\s])module[\s]{1,}([\w]+)"  # as in tt-support-tools project.py


def guess_pdk(root: Path) -> Optional[str]:
    """The PDK the project's own workflow passes to tt-gds-action, if there is
    exactly one."""
    found = set()
    try:
        flows = sorted((root / ".github" / "workflows").glob("*.y*ml"))
    except OSError:
        return None
    for p in flows[:50]:
        try:
            text = p.read_text(encoding="utf-8", errors="replace") if isfile(p) else ""
        except OSError:
            continue
        for m in re.finditer(r"^[ -]*uses:[ \"']*TinyTapeout/tt-gds-action@.*\n"
                             r"((?:[ \t]*(?:#.*)?\n|(?![ \t]*- ).*\n?){0,12})", text, re.M):
            k = re.search(r"^\s*pdk:\s*[\"']?([^\s\"'#]+)", m.group(1), re.M)
            if k:
                found.add(k.group(1))
    pdk = found.pop() if len(found) == 1 else None
    return _pdk_name(pdk) if pdk and tile_family(_pdk_name(pdk)) else None


def _pdk_name(pdk: str) -> str:
    return {"sky130": "sky130A", "ihp": "ihp-sg13g2"}.get(pdk, pdk)  # as the action does


def _tile_names(root: Path, pdk: str) -> set[str]:
    names = set(read_tile_table(root, pdk))
    table = root / "tt" / "tech" / pdk / "tile_sizes.yaml"
    try:
        micro = re.search(r"^micro:", table.read_text(encoding="utf-8"), re.M) is not None
    except (OSError, UnicodeDecodeError):
        micro = tile_family(pdk) != "ihp-sg13g2"
    return names | {"micro"} if names and micro else names


def _tinytapeout(c: _Check, pdk: Optional[str]) -> None:
    clock_hz: Optional[Node] = None
    if not exists(c.root / "info.yaml"):
        c.add(ERROR, "info.yaml", None, "info.yaml is missing",
              "Copy it from the Tiny Tapeout template and fill it in.")
    else:
        text = c.text("info.yaml")
        info = _read_info(c, text) if text is not None else None
        if info is not None:
            clock_hz = _check_info(c, info, pdk)
    _check_tt_config(c, clock_hz)
    c.skip("the ports of the top module, and whether the RTL compiles")


def _read_info(c: _Check, text: str) -> Optional[dict[str, Node]]:
    try:
        node = read_yaml(text)
    except YamlError as e:
        c.add(ERROR, "info.yaml", e.line, f"info.yaml is not valid YAML: {e.message}",
              "Fix this line first. The rest of the file is not checked until it can "
              "be read.")
        c.skip("the rest of info.yaml")
        return None
    except YamlUnsure as e:
        c.skip(f"info.yaml: line {e.line} uses YAML that this check does not read")
        return None
    for line in unknown_lines(node)[:5]:
        c.skip(f"info.yaml: line {line} uses YAML that this check does not read")
    if node.value is UNKNOWN:
        return None
    if not isinstance(node.value, dict):
        c.add(ERROR, "info.yaml", None, "info.yaml must contain a YAML mapping")
        return None
    return node.value


def _check_info(c: _Check, info: dict[str, Node], pdk: Optional[str]) -> Optional[Node]:
    """The checks of ``ProjectInfo``, in its order. Returns ``clock_hz``."""
    def err(node: Optional[Node], message: str, fix: str = "") -> None:
        c.add(ERROR, "info.yaml", node.line if node else None, message, fix)

    version = info.get("yaml_version")
    if version is None or version.value is None:
        err(version, "Missing 'yaml_version'", "Add the line: yaml_version: 6")
    elif version.value is not UNKNOWN and version.value != 6:
        err(version, f"Unsupported YAML version: {_show(version)}, expected 6",
            "Start from the current template's info.yaml. The layout of the file changed "
            "between versions.")

    section = info.get("project")
    if section is None or section.value is None:
        err(section, "Missing 'project' section")
        return None
    if section.value is UNKNOWN:
        return None
    if not isinstance(section.value, dict):
        err(section, "'project' section must be a mapping of keys to values")
        return None
    project: dict[str, Node] = section.value

    def required(key: str, empty: str, fix: str) -> Optional[Node]:
        node = project.get(key)
        if node is None or node.value is None:
            err(node or section, f"Missing key '{key}' in 'project' section",
                f'For example: {key}: "..."' if key in ("title", "author", "description")
                else fix)
        elif node.value == "":
            err(node, empty, fix)
        elif node.value is not UNKNOWN:
            return node
        return None

    required("title", "Project title cannot be empty",
             "Write a title between the quotes.")
    required("author", "Project author cannot be empty",
             "Write your name between the quotes.")
    required("description", "Project description cannot be empty",
             "Write one line on what the project does.")
    tiles = project.get("tiles")
    _check_tiles(c, tiles, section, pdk)
    analog = _check_analog(c, project, tiles)

    language = required("language", "Project language cannot be empty",
                        'For example: language: "Verilog"')
    if language is not None:
        if language.value == "Wokwi":
            wokwi = required("wokwi_id", "Please provide a valid Wokwi project ID",
                             "Use the number from the address of your Wokwi project.")
            if wokwi is not None and wokwi.value in (0, "0"):
                err(wokwi, "Please provide a valid Wokwi project ID",
                    "Use the number from the address of your Wokwi project.")
        else:
            _check_sources(c, project, section)

    clock = project.get("clock_hz")
    if clock is None:
        err(section, "Missing key 'clock_hz' in 'project' section",
            "Use 0 if the project has no clock.")
    elif clock.value is not UNKNOWN and not isinstance(clock.value, int):
        err(clock, "Invalid value for 'clock_hz' in 'project' section, must be an integer",
            "Write the frequency in Hz as a plain number: 50000000 is 50 MHz.")
        clock = None
    _check_pinout(c, info.get("pinout"), analog)
    return clock


def _check_tiles(c: _Check, tiles: Optional[Node], section: Node,
                 pdk: Optional[str]) -> None:
    if tiles is None or tiles.value is None:
        c.add(ERROR, "info.yaml", (tiles or section).line,
              "Missing key 'tiles' in 'project' section", 'For example: tiles: "1x1"')
        return
    if tiles.value is UNKNOWN:
        return
    pdks = [pdk] if pdk and _tile_names(c.root, pdk) else \
        ["sky130A", "gf180mcuD", "ihp-sg13g2", "ihp-sg13cmos5l"]
    per_pdk = [_tile_names(c.root, p) for p in pdks]
    if not isinstance(tiles.value, str) or not any(tiles.value in s for s in per_pdk):
        sizes = ", ".join(sorted(set().union(*per_pdk), key=_tile_key))
        c.add(ERROR, "info.yaml", tiles.line,
              f"Invalid value for 'tiles' in 'project' section: {_show(tiles)}",
              f"Sizes for {pdks[0]}: {sizes}." if len(pdks) == 1
              else f"Sizes that exist on some PDK: {sizes}.")
    elif not all(tiles.value in s for s in per_pdk):
        ok = [p for p, s in zip(pdks, per_pdk) if tiles.value in s]
        c.skip(f"whether your PDK has a {tiles.value} tile ({', '.join(ok)} "
               f"do{'es' if len(ok) == 1 else ''}); say which one with --pdk")


def _tile_key(name: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", name)) or (0,)


def _check_analog(c: _Check, project: dict[str, Node], tiles: Optional[Node]) -> bool:
    pins = project.get("analog_pins")
    n: Any = 0
    if pins is not None and pins.value is not UNKNOWN:
        n = pins.value
        if not isinstance(n, int):
            c.add(ERROR, "info.yaml", pins.line, "Invalid value for 'analog_pins' in "
                  "'project' section, must be an integer")
            n = 0
        elif not 0 <= n <= 6:
            c.add(ERROR, "info.yaml", pins.line, "Invalid value for 'analog_pins' in "
                  "'project' section, must be between 0 and 6")
            n = 0
    if n > 0 and tiles is not None and tiles.value == "micro":
        c.add(ERROR, "info.yaml", tiles.line, "Micro tile projects cannot have analog pins")
    vapwr = project.get("uses_vapwr", project.get("uses_3v3"))
    if n == 0 and vapwr is not None and vapwr.value and vapwr.value is not UNKNOWN:
        c.add(ERROR, "info.yaml", vapwr.line,
              "Projects with VAPWR power need at least one analog pin")
    return n > 0


def _check_sources(c: _Check, project: dict[str, Node], section: Node) -> None:
    def err(node: Node, message: str, fix: str = "") -> None:
        c.add(ERROR, "info.yaml", node.line, message, fix)

    top = project.get("top_module")
    top_ok = False
    if top is None or top.value is None:
        err(top or section, "Missing key 'top_module' in 'project' section")
    elif top.value is UNKNOWN:
        pass
    elif not isinstance(top.value, str):
        err(top, "'top_module' in 'project' section must be a string")
    elif not top.value.startswith("tt_um_"):
        err(top, "Top module must start with 'tt_um_' (e.g. tt_um_my_project)",
            f"Rename the module {top.value} in your Verilog too.")
    elif top.value.startswith("tt_um_microtile_group_"):
        err(top, "Top module must not start with 'tt_um_microtile_group_' (reserved for "
                 "micro tile containers)")
    else:
        top_ok = True

    files = project.get("source_files")
    if files is None:
        err(section, "Missing key 'source_files' in 'project' section")
        return
    if files.value is UNKNOWN or (isinstance(files.value, list)
                                  and any(f.value is UNKNOWN for f in files.value)):
        return
    if not isinstance(files.value, list) or not files.value:
        err(files, "'source_files' must be a non-empty list",
            'One file per line, each starting with "- ".')
        return
    if not all(isinstance(f.value, str) for f in files.value):
        err(files, "Every entry in 'source_files' must be a string")
        return
    complete = True
    for f in files.value:
        if "*" in f.value:
            err(f, "* not allowed, please specify each file")
            complete = False
        elif not exists(c.root / "src" / f.value):
            err(f, f"{f.value} doesn't exist in the repo", _missing_file_hint(c.root, f.value))
            complete = False
        elif not isfile(c.root / "src" / f.value):
            err(f, f"{f.value} is not a file")
            complete = False
    if not complete or not top_ok:
        return
    assert top is not None
    names = [f.value for f in files.value]
    if any(n.endswith(".vhdl") for n in names):
        c.skip(f"whether {top.value} is defined: the VHDL is translated first")
        return
    _find_top(c, top, names)


def _missing_file_hint(root: Path, name: str) -> str:
    if name.startswith("src/") and isfile(root / name):
        return f"Paths start at src/ already. Write {name[4:]}."
    if not isdir(root / "src"):
        return "There is no src/ directory."
    base = name.rsplit("/", 1)[-1].lower()
    for i, p in enumerate((root / "src").rglob("*")):
        if p.name.lower() == base and isfile(p):
            return f"Did you mean {p.relative_to(root / 'src').as_posix()}?"
        if i > 5000:
            break
    return f"It should be at src/{name}. Check that it is committed."


def _find_top(c: _Check, top: Node, names: list[str]) -> None:
    hits: list[str] = []
    others: list[str] = []
    for name in names:
        text = c.text(f"src/{name}")
        if text is None:
            return
        for line in re.split(r"\r\n|\r|\n", text):
            for m in re.finditer(_TOP, line):
                if m.group(1) == top.value:
                    hits.append(name)
                elif m.group(1).startswith("tt_um_"):
                    others.append(f"{m.group(1)} in src/{name}")
    if not hits:
        c.add(ERROR, "info.yaml", top.line,
              f"Couldn't find verilog module '{top.value}' in any of the project's "
              "source files",
              f"There is {', '.join(others[:3])}. The names must be the same." if others
              else "Name the top module of your Verilog exactly like this, on one line "
                   "with the word module, and list its file in source_files.")
    elif len(hits) > 1:
        c.add(ERROR, "info.yaml", top.line,
              f"Top verilog module '{top.value}' found in multiple source files: "
              + ", ".join(hits),
              "Keep one definition. A comment that contains the words module "
              f"{top.value} counts too.")


def _check_pinout(c: _Check, pinout: Optional[Node], analog: bool) -> None:
    def err(line: Optional[int], message: str, fix: str = "") -> None:
        c.add(ERROR, "info.yaml", line, message, fix)

    if pinout is None:
        return err(None, "Missing 'pinout' section", "Copy it from the template.")
    if pinout.value is UNKNOWN:
        return None
    if pinout.value is None:
        return err(pinout.line, "Please fill in the 'pinout' section")
    if not isinstance(pinout.value, dict):
        return err(pinout.line, "'pinout' section must be a mapping of pin names to signals")
    pins: dict[str, Node] = pinout.value
    wanted = [f"{n}[{i}]" for n in ("ui", "uo", "uio") for i in range(8)]
    ua0 = pins.get("ua[0]")
    if ua0 is not None and ua0.value is not None:
        wanted += [f"ua[{i}]" for i in range(6)]
    present = {k for k, n in pins.items() if n.value is not None}
    missing = [k for k in wanted if k not in present]
    if missing:
        err(pins[missing[0]].line if missing[0] in pins else pinout.line,
            f"Missing {', '.join(repr(k) for k in missing)} in 'pinout' section",
            'Keep every pin, also the unused ones. Write "" for those.')
    extra = [k for k in pins if k not in wanted or k in missing]
    if extra:
        err(pins[extra[0]].line, f"Invalid keys {extra} in 'pinout' section. "
            "Please remove them.",
            "" if any(k not in wanted for k in extra) else 'Write "" for an unused pin.')
    if not missing and all(pins[k].value == "" for k in wanted):
        c.add(WARNING, "info.yaml", pinout.line, "Please fill in the 'pinout' section",
              "The GDS job accepts empty pin names. The docs job does not.")


def _check_tt_config(c: _Check, clock_hz: Optional[Node]) -> None:
    rel = "src/config.json"
    if not exists(c.root / rel):
        own = next((n for n in ("config.yaml", "config.json") if exists(c.root / n)), None)
        c.add(ERROR, rel, None, f"{rel} is missing",
              "Copy it from the Tiny Tapeout template for your shuttle."
              + (f" The Tiny Tapeout action does not read {own}." if own else "")
              + (" src/config.tcl is of the old template and is not read any more. Move your own "
                 "settings over." if exists(c.root / "src" / "config.tcl") else ""))
        return
    text = c.text(rel)
    if text is None:
        return
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        c.json_error(rel, text, e)
        return
    except (ValueError, RecursionError):
        c.skip(f"{rel}: it cannot be read")
        return
    if not isinstance(config, dict):
        c.add(ERROR, rel, None, f"{rel} must contain a JSON object")
        return

    def line_of(key: str) -> Optional[int]:
        hits = [i for i, ln in enumerate(text.splitlines(), 1)
                if re.match(rf'\s*"{re.escape(key)}"\s*:', ln)]
        return hits[-1] if hits else None  # with duplicate keys the last one counts

    for key in TT_FORCED_KEYS:
        if key in config:
            c.add(NOTE, rel, line_of(key),
                  f"{key} has no effect. Tiny Tapeout sets it for every project",
                  {"DESIGN_NAME": "Set top_module in info.yaml.",
                   "VERILOG_FILES": "Set source_files in info.yaml.",
                   "DIE_AREA": "Set tiles in info.yaml."}.get(key, ""))
    if "FP_CORE_UTIL" in config and config.get("FP_SIZING") == "absolute":
        c.add(NOTE, rel, line_of("FP_CORE_UTIL"),
              "FP_CORE_UTIL has no effect, because the tile size is fixed",
              "To get more room, set more tiles in info.yaml.")
    c.config_files(config, "src", rel, line_of)
    _typing(c, rel, {k: (json.dumps(v), line_of(k) or 1) for k, v in config.items()
                     if isinstance(v, str)}, strict=False)
    _check_clock(c, config, rel, line_of("CLOCK_PERIOD"), clock_hz)


def _check_clock(c: _Check, config: dict[str, Any], rel: str, line: Optional[int],
                 clock_hz: Optional[Node]) -> None:
    if clock_hz is None or not isinstance(clock_hz.value, int) or clock_hz.value <= 0:
        return  # 0 means "no clock"
    per_pdk = any(isinstance(v, dict) and "CLOCK_PERIOD" in v for v in config.values())
    try:
        period = float(config["CLOCK_PERIOD"])
    except (KeyError, TypeError, ValueError, OverflowError):
        period = 0.0
    if per_pdk or not 1e-3 < period < 1e9 or clock_hz.value > 1e12:
        c.skip("clock_hz against CLOCK_PERIOD: no single usable number in each file")
        return
    wanted = 1e9 / clock_hz.value
    if abs(period - wanted) <= 0.01 * wanted:
        return
    said = (f"info.yaml asks for {_mhz(clock_hz.value)} MHz ({wanted:.4g} ns), but "
            f"CLOCK_PERIOD is {period:g} ns ({_mhz(1e9 / period)} MHz)")
    if period > wanted:
        c.add(WARNING, rel, line, said, "Timing is checked at the slower speed only. Make "
              "the two agree.")
    else:
        c.add(NOTE, rel, line, said, "Timing is checked at the higher speed, which is "
              "harder to meet. If setup fails, relax CLOCK_PERIOD first.")


def _mhz(hz: float) -> str:
    return f"{hz / 1e6:.4g}"


# -------------------------------------------------------------- wafer.space

def _wafer_space(c: _Check) -> None:
    rel = "librelane/config.yaml"
    slots = sorted(p.stem[5:] for p in (c.root / "librelane" / "slots").glob("slot_*.yaml"))
    makefile = c.root / "Makefile"
    if isfile(makefile):
        text = c.text("Makefile") or ""
        m = re.search(r"^DEFAULT_SLOT\s*[?:]?=[ \t]*([\w.]+)[ \t]*(?:#.*)?$", text, re.M)
        if m and m.group(1) not in slots:
            c.add(ERROR, "Makefile", text.count("\n", 0, m.start()) + 1,
                  f"DEFAULT_SLOT is {m.group(1)}, but there is no "
                  f"librelane/slots/slot_{m.group(1)}.yaml",
                  f"Slots in this project: {', '.join(slots) or 'none'}.")
    else:
        c.skip("the slot: there is no Makefile")
    c.skip("whether the RTL compiles, the pads, and everything the precheck looks at")
    if not exists(c.root / rel):
        c.add(ERROR, rel, None, f"{rel} is missing", "Copy it from the project template.")
        return
    text_or_none = c.text(rel)
    if text_or_none is None:
        return
    try:
        node = read_yaml(text_or_none)
    except YamlError as e:
        c.add(ERROR, rel, e.line, f"{rel} is not valid YAML: {e.message}", _conflict(text_or_none))
        return
    except YamlUnsure as e:
        c.skip(f"{rel}: line {e.line} uses YAML that this check does not read")
        return
    if not isinstance(node.value, dict):
        c.skip(f"{rel}: it is not a mapping")
        return
    config: dict[str, Node] = node.value

    files = config.get("VERILOG_FILES")
    if files is not None and isinstance(files.value, list):
        for f in files.value:
            v = f.value
            if not isinstance(v, str) or not v.startswith("dir::") or re.search(r"[*?\[$]", v):
                continue
            if not exists(c.root / "librelane" / v[5:]):
                c.add(ERROR, rel, f.line, f"VERILOG_FILES lists {v[5:]}, which does not exist",
                      "The path is relative to librelane/.")
    else:
        c.skip(f"the source files: VERILOG_FILES in {rel} is not a plain list")
    c.config_files({k: n.value for k, n in config.items()}, "librelane", rel,
                   lambda key: config[key].line)
    for key in ("FP_SIZING", "DIE_AREA", "CORE_AREA"):
        if key in config:
            c.add(WARNING, rel, config[key].line, f"{key} here overrides the slot file",
                  "The precheck wants the exact slot size. Choose the slot in the Makefile.")
    if "FP_CORE_UTIL" in config and "FP_SIZING" not in config:
        c.add(NOTE, rel, config["FP_CORE_UTIL"].line,
              "FP_CORE_UTIL has no effect, because the slot size is fixed")


# ------------------------------------------------- any other LibreLane project

CONFIG_NAMES = ("config.yaml", "config.yml", "config.json")


def find_config(root: Path) -> str:
    """The one LibreLane config of a project; empty if there is none, or a choice."""
    found = []
    for name in CONFIG_NAMES:
        try:
            if isfile(root / name) and re.search(
                    r"^\s*DESIGN_NAME\s*:|\"DESIGN_NAME\"\s*:", (root / name).read_text(
                        encoding="utf-8", errors="replace")[:1_000_000], re.M):
                found.append(name)
        except OSError:
            continue
    return found[0] if len(found) == 1 else ""


def _librelane(c: _Check) -> None:
    rel = c.out.config
    c.skip("whether the RTL compiles, and files named under MACROS or by a pattern")
    text = c.text(rel)
    if text is None:
        return
    if len(text) > 1_000_000:
        c.skip(f"{rel}: too large")
        return
    config: dict[str, Node] = {}
    # A YAML config is typed strictly, a JSON config only if it says "meta": {"version": 2}.
    if rel.endswith(".json"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            c.json_error(rel, text, e)
            return
        except (ValueError, RecursionError):
            c.skip(f"{rel}: it cannot be read")
            return
        if not isinstance(data, dict):
            c.add(ERROR, rel, None, f"{rel} must contain a JSON object")
            return
        lines = {}
        for i, ln in enumerate(text.splitlines(), 1):
            m = re.match(r'\s*"([^"]+)"\s*:', ln)
            if m:
                lines[m[1]] = i
        config = {k: Node([Node(x, lines.get(k, 1)) for x in v] if isinstance(v, list) else v,
                          lines.get(k, 1)) for k, v in data.items()}
        meta = data.get("meta")
        strict = isinstance(meta, dict) and meta.get("version") == 2
        written = {k: (json.dumps(v), lines.get(k, 1)) for k, v in data.items()}
    else:
        try:
            node = read_yaml(text)
            if isinstance(node.value, dict):
                config = node.value
        except YamlError as e:
            c.add(ERROR, rel, e.line, f"{rel} is not valid YAML: {e.message}", _conflict(text))
            return
        except YamlUnsure as e:
            c.skip(f"{rel}: the files it names, because line {e.line} uses YAML that this check "
                   "does not read")
        meta_lines: list[str] = []
        for ln in text.splitlines():
            if ln.startswith("meta:") or meta_lines and ln[:1] in (" ", "\t"):
                meta_lines.append(ln[:200])
            elif meta_lines:
                break
        strict = not re.search(r"\bversion: *1\b", " ".join(meta_lines[:200]))
        # Read as written: YAML 1.1, which info.yaml uses, takes "yes" for true.
        line_of_key = re.compile(r"([A-Za-z]\w*)[ \t]*:(?=[ \t]|$)[ \t]*(\"[^\"]*\"|'[^']*'|[^#]*)")
        written = {m[1]: (m[2].strip(), i) for i, m in enumerate(
            (line_of_key.match(ln) for ln in text.split("\n")), 1) if m}
    _typing(c, rel, written, strict)
    files = config.get("VERILOG_FILES")
    for f in (files.value if files is not None and isinstance(files.value, list) else
              [files] if files is not None else []):
        v = f.value
        if isinstance(v, str) and v.startswith("dir::") and not re.search(r"[*?\[$]", v) \
                and not exists(c.root / v[5:]):
            if len(c.out.errors) >= 20:
                c.skip("more files that VERILOG_FILES lists")
                break
            c.add(ERROR, rel, f.line, f"VERILOG_FILES lists {v[5:]}, which does not exist",
                  _other_case(c.root, c.root / v[5:]) or "The path is relative to the config file.")
    c.config_files({k: n.value for k, n in config.items()}, "", rel, lambda key: config[key].line)


#: refused for a switch: always, and only with strict typing
_NO_SWITCH = re.compile(r"(?i)(['\"]?)(?:yes|no|on|off|y|n)\1")
_LOOSE_SWITCH = re.compile(r"(?i)(['\"]?)[01]\1|(['\"])(?:true|false)\2")


def _typing(c: _Check, rel: str, written: dict[str, tuple[str, int]], strict: bool) -> None:
    unknown = 0
    for key, (value, line) in written.items():
        if key in SWITCHES and (_NO_SWITCH.fullmatch(value)
                                or strict and _LOOSE_SWITCH.fullmatch(value)):
            on = value.strip("'\"").lower() in ("yes", "on", "y", "1", "true")
            c.add(ERROR, rel, line, f"{key} must be true or false, not {value}",
                  f"Write {key}: {'true' if on else 'false'}." if not rel.endswith(".json") else
                  f"Write {'true' if on else 'false'}, without quotes.")
        elif strict and key not in NAMES and key != "meta" and "_OPT" not in key \
                and re.fullmatch(r"[A-Za-z]\w{0,99}", key) and unknown < 20:
            unknown += 1
            near = difflib.get_close_matches(key, sorted(NAMES), 1, 0.85)
            c.out.problems.append(Problem(
                WARNING, rel, line, f"{key} is not a setting of LibreLane {KNOWN_IN} or older",
                (f"Did you mean {near[0]}? " if near else "")
                + "LibreLane refuses a config with a key it does not know, unless a plugin or "
                "another version defines it.", may_stop=True))


def _other_case(root: Path, path: Path) -> str:
    try:
        if not path.parent.resolve().is_relative_to(root.resolve()):
            return ""
        names = sorted(p.name for p in path.parent.iterdir())[:5000]
    except (OSError, RuntimeError):
        return ""
    same = [n for n in names if n.lower() == path.name.lower()]
    return f"The file is called {same[0]}. Upper and lower case count." if same else ""


def _library(c: _Check, pdk: Optional[str], env: Mapping[str, str]) -> None:
    """LibreLane takes STD_CELL_LIBRARY from the environment if the config has none."""
    library = env.get("STD_CELL_LIBRARY", "")
    file = {TINYTAPEOUT: "src/config.json", WAFER_SPACE: "librelane/config.yaml"}.get(
        c.out.target, c.out.config)
    try:
        text = (c.root / file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if not library or re.search(r"^\s*\"?STD_CELL_LIBRARY\"?\s*:", text, re.M):
        return
    m = re.search(r"^\s*\"?PDK\"?\s*:\s*[\"']?([\w-]+)", text, re.M)
    pdk = m[1] if m else pdk or env.get("PDK")
    ours = next((f for start, f in (("sky130_", "sky130"), ("gf180mcu_", "gf180mcu"),
                                    ("sg13g2_", "ihp-sg13g2"), ("sg13cmos5l_", "ihp-sg13cmos5l"))
                 if library.startswith(start)), None)
    if ours and tile_family(pdk) and tile_family(pdk) != ours:
        c.out.problems.append(Problem(
            WARNING, "environment", None,
            f"STD_CELL_LIBRARY is set to {library[:80]}, but the PDK is {pdk}",
            "LibreLane uses this variable. Run: unset STD_CELL_LIBRARY", may_stop=True))


# -------------------------------------------------------------- entry points

def detect_project(root: Path) -> str:
    """Which shuttle a source tree is for; ``generic`` if neither."""
    info = root / "info.yaml"
    if isfile(info):
        try:
            with open(info, encoding="utf-8", errors="replace") as f:
                head = f.read(200_000)
        except OSError:
            head = ""
        if re.search(r"tt_um_|tiny ?tapeout|^[ \t]+(?:tiles|wokwi_id|top_module)\s*:", head,
                     re.I | re.M):
            return TINYTAPEOUT
    if isdir(root / "librelane" / "slots"):
        return WAFER_SPACE
    return GENERIC


def preflight(repo_root: str | Path, target: str = "auto", pdk: Optional[str] = None,
              env: Optional[Mapping[str, str]] = None) -> Preflight:
    """Check a project tree. Reads files only; never raises on a broken project."""
    root = Path(repo_root)
    if target in ("", "auto"):
        target = detect_project(root)
    if target not in TARGETS:
        raise ValueError(f"unknown target {target!r}; use one of auto, {', '.join(TARGETS)}")
    if not isdir(root):
        target = GENERIC
    c = _Check(root, target)
    if target == TINYTAPEOUT:
        _tinytapeout(c, _pdk_name(pdk) if pdk else guess_pdk(root))
    elif target == WAFER_SPACE:
        _wafer_space(c)
    elif isdir(root):
        c.out.config = find_config(root)
        if c.out.config:
            _librelane(c)
    if c.out.is_project:
        _library(c, pdk, os.environ if env is None else env)
    order = {ERROR: 0, WARNING: 1, NOTE: 2}
    c.out.problems.sort(key=lambda p: order[p.level])  # stable: file order within a level
    return c.out


def to_text(p: Preflight) -> str:
    """For a terminal."""
    if not p.is_project:
        return p.headline + "\n"
    n = len(p.errors)
    out = [p.headline if not n else
           f"The {p.title} preflight check found {n} error{'s' if n != 1 else ''}."]
    for x in p.problems:
        out += ["", _plain(f"{x.level}: {x.where}: {x.message}")]
        if x.fix:
            out.append(f"  {_plain(x.fix)}")
    if p.not_checked:
        out += ["", "Not checked:"] + [f"  {_plain(s)}" for s in p.not_checked]
    return "\n".join(out) + "\n"


def to_markdown(p: Preflight, heading: bool = True) -> str:
    """For a job summary. File content is untrusted, so it is escaped."""
    n = len(p.errors)
    out = []
    if heading:
        icon = "❌" if n else ("⚠️" if not p.is_project else "✅")
        out += [f"## {icon} {p.title} preflight", ""]
    if not p.is_project:
        return "\n".join(out + [p.headline]) + "\n"
    out.append(f"{n} error{'s' if n != 1 else ''} in the project files:" if n
               else "No errors found in the project files.")
    for x in p.problems:
        level = "" if x.level == ERROR else f"{x.level}: "
        out += ["", f"- {level}**{_md(x.message)}** ({_code(x.where)})"]
        if x.fix:
            out.append(f"  <br>{_md(x.fix)}")
    if p.not_checked:
        out += ["", "<sub>Not checked: " + _md("; ".join(p.not_checked)) + ".</sub>"]
    return "\n".join(out) + "\n"


def cmd_preflight(args: Any) -> int:
    """Exit status: 0 no errors, 1 errors, 2 not a project this can check."""
    p = preflight(args.repo, target=args.target, pdk=args.pdk)
    render = {"json": lambda: json.dumps(p.to_dict(), indent=2) + "\n",
              "markdown": lambda: to_markdown(p), "text": lambda: to_text(p)}
    print(render[args.format](), end="")
    if not p.is_project:
        return 2
    return 0 if p.ok else 1


def register_cli(subparsers: Any) -> None:
    sp = subparsers.add_parser(
        "preflight", help="check a project before hardening it")
    sp.add_argument("repo", nargs="?", default=".", help="the project directory (default: .)")
    sp.add_argument("--target", choices=["auto", TINYTAPEOUT, WAFER_SPACE, GENERIC],
                    default="auto")
    sp.add_argument("--pdk", help="PDK, for the list of tile sizes (default: read it from "
                                  "the project's workflow)")
    sp.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    sp.set_defaults(func=cmd_preflight)
