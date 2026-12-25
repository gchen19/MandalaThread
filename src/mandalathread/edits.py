"""Show a proposed change as a diff of the file the author actually edits.

The Tiny Tapeout ``config.json`` carries its documentation in dozens of duplicate
``"//"`` keys, which a JSON load/dump would destroy. So edits are made to the text,
one line at a time, and anything that is not a simple one-line value is left to the
author: no diff is better than a wrong one.

Nothing here writes to the project. Standard library only.
"""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any, Optional

#: older names LibreLane still accepts, and prefers when both are present
OLD_NAMES = {
    "PL_TARGET_DENSITY_PCT": ("PL_TARGET_DENSITY",),
    "EXTRA_EXCLUDED_CELLS": ("RSZ_DONT_USE_CELLS", "DONT_USE_CELLS"),
    "GRT_ANTENNA_REPAIR_ITERS": ("GRT_ANT_ITERS", "GRT_ANTENNA_ITERS"),
    "GRT_ANTENNA_REPAIR_MARGIN": ("GRT_ANT_MARGIN", "GRT_ANTENNA_MARGIN"),
    "DRT_ANTENNA_REPAIR_MARGIN": ("DRT_ANTENNA_MARGIN",),
    "DESIGN_REPAIR_MAX_SLEW_PCT": ("PL_RESIZER_MAX_SLEW_MARGIN",),
    "DESIGN_REPAIR_MAX_CAP_PCT": ("PL_RESIZER_MAX_CAP_MARGIN",),
    "GRT_DESIGN_REPAIR_MAX_SLEW_PCT": ("GLB_RESIZER_MAX_SLEW_MARGIN",),
    "ROUTING_OBSTRUCTIONS": ("GRT_OBS",),
    "FP_MACRO_HORIZONTAL_HALO": ("FP_TAP_HORIZONTAL_HALO",),
    "FP_MACRO_VERTICAL_HALO": ("FP_TAP_VERTICAL_HALO",),
    "CLOCK_UNCERTAINTY_CONSTRAINT": ("SYNTH_CLOCK_UNCERTAINTY",),
    "CLOCK_TRANSITION_CONSTRAINT": ("SYNTH_CLOCK_TRANSITION",),
    "TIME_DERATING_CONSTRAINT": ("SYNTH_TIMING_DERATE",),
    "IO_DELAY_CONSTRAINT": ("IO_PCT",),
    "OUTPUT_CAP_LOAD": ("SYNTH_CAP_LOAD",),
    "MAX_FANOUT_CONSTRAINT": ("SYNTH_MAX_FANOUT",),
    "PL_RESIZER_HOLD_MAX_BUFFER_PCT": ("PL_RESIZER_HOLD_MAX_BUFFER_PERCENT",),
    "PL_RESIZER_SETUP_MAX_BUFFER_PCT": ("PL_RESIZER_SETUP_MAX_BUFFER_PERCENT",),
    "GRT_RESIZER_HOLD_SLACK_MARGIN": ("GLB_RESIZER_HOLD_SLACK_MARGIN",),
    "GRT_RESIZER_HOLD_MAX_BUFFER_PCT": ("GLB_RESIZER_HOLD_MAX_BUFFER_PERCENT",),
    "GRT_RESIZER_SETUP_MAX_BUFFER_PCT": ("GLB_RESIZER_SETUP_MAX_BUFFER_PERCENT",),
    "RUN_CTS": ("CLOCK_TREE_SYNTH",),
    "RUN_POST_CTS_RESIZER_TIMING": ("PL_RESIZER_TIMING_OPTIMIZATIONS",),
    "RUN_POST_GPL_DESIGN_REPAIR": ("PL_RESIZER_DESIGN_OPTIMIZATIONS", "RUN_REPAIR_DESIGN"),
    "RUN_MAGIC_STREAMOUT": ("RUN_MAGIC",),
    "RUN_KLAYOUT_STREAMOUT": ("RUN_KLAYOUT",),
    "RUN_TAP_ENDCAP_INSERTION": ("TAP_DECAP_INSERTION", "RUN_TAP_DECAP_INSERTION"),
    "PDN_MULTILAYER": ("FP_PDN_MULTILAYER", "DESIGN_IS_CORE"),
    "PDN_CONNECT_MACROS_TO_GRID": ("FP_PDN_ENABLE_MACROS_GRID",),
} | {f"PDN_{k}": (f"FP_PDN_{k}",) for k in (
    "VPITCH", "HPITCH", "VOFFSET", "HOFFSET", "VWIDTH", "HWIDTH", "HORIZONTAL_HALO",
    "VERTICAL_HALO", "ENABLE_RAILS", "ENABLE_GLOBAL_CONNECTIONS", "CFG")}


MAX_SOURCE_BYTES = 256_000  # of a file people edit by hand
MAX_LINE = 2_000


def read_source(path: Path) -> str:
    """The text of a config file or info.yaml. Raises OSError if it is far too large to be
    one: the patterns here would take minutes on it."""
    with open(path, "rb") as f:
        data = f.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise OSError(f"{path} is too large")
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _json_line(line: str, key: str, value: Any) -> Optional[str]:
    m = re.match(rf'^(\s*"{re.escape(key)}"\s*:\s*)(.+?)(\s*,?\s*)$', line)
    if not m:
        return None
    try:
        json.loads(m.group(2))  # a value that ends on this line
    except ValueError:
        return None
    return f"{m.group(1)}{json.dumps(value)}{m.group(3)}"


def _yaml_line(line: str, key: str, value: Any) -> Optional[str]:
    m = re.match(rf'^(\s*"?{re.escape(key)}"?\s*:[ \t]+)'
                 r'("[^"]*"|\'[^\']*\'|\[[^\[\]]*\]|[^\s#\[{|>&*][^#]*?)(\s*(?:#.*)?)$', line)
    if not m:
        return None
    return f"{m.group(1)}{json.dumps(value)}{m.group(3)}"


def current_value(path: Path, key: str) -> Any:
    """What ``path`` sets ``key`` to, or None if it does not, or not on one line."""
    try:
        text = read_source(path)
    except (OSError, UnicodeDecodeError):
        return None
    m = re.search(rf'^[ \t]*"?{re.escape(key)}"?[ \t]*:[ \t]*(\S.*)$', text, re.M)
    value = m.group(1).strip() if m else ""
    if not value or len(value) > MAX_LINE:
        return None
    if Path(path).suffix == ".json":
        value = value.rstrip(",").rstrip()
    else:
        value = re.sub(r"\s+#.*$", "", value)
        if value[:1] == "'" and value[-1:] == "'":
            value = value[1:-1]
    try:
        return json.loads(value)
    except ValueError:
        return {"yes": True, "on": True, "no": False, "off": False}.get(value.lower(), value)


def same_value(a: Any, b: Any) -> bool:
    """Whether two settings are equal, however they were written (20 and "20.0")."""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    try:
        return float(a) == float(b)
    except (TypeError, ValueError, OverflowError):
        return str(a).lower() == str(b).lower()


def _edit(text: str, changes: dict[str, Any], is_json: bool,
          nested: bool) -> Optional[str]:
    lines = text.split("\n")
    for key, value in changes.items():
        if any(re.search(rf'^[ \t]*"?{re.escape(old)}"?[ \t]*:', text, re.M)
               for old in OLD_NAMES.get(key, ())):
            return None  # the old name would win over the line we add
        hits = [i for i, ln in enumerate(lines)
                if re.match(rf'^\s*"?{re.escape(key)}"?\s*:', ln)]
        if len(hits) > 1:
            return None  # set per PDK or SCL: which one applies is not ours to guess
        if hits and not is_json and not nested and lines[hits[0]][:1].isspace():
            return None  # inside a per-PDK section
        if not hits and nested:
            return None
        if hits:
            if len(lines[hits[0]]) > MAX_LINE:
                return None
            new = (_json_line if is_json else _yaml_line)(lines[hits[0]], key, value)
            if new is None:
                return None
            lines[hits[0]] = new
        elif is_json:
            start = next((i for i, ln in enumerate(lines) if ln.strip() == "{"), None)
            if start is None:
                return None
            lines.insert(start + 1, f'  "{key}": {json.dumps(value)},')
        else:
            end = len(lines) - 1 if lines and lines[-1] == "" else len(lines)
            lines.insert(end, f"{key}: {json.dumps(value)}")
    return "\n".join(lines)


def suggest_diff(path: Path, changes: dict[str, Any], label: Optional[str] = None,
                 nested: bool = False) -> Optional[str]:
    """A unified diff that applies ``changes`` to ``path``, or None if that cannot be
    done safely as a text edit. ``nested`` is for files like info.yaml, whose keys
    live inside a section: an indented key may be edited, but none is added."""
    if not changes:
        return None
    try:
        text = read_source(path)
    except (OSError, UnicodeDecodeError):
        return None
    is_json = Path(path).suffix == ".json"
    new = _edit(text, changes, is_json, nested)
    if new is None or new == text:
        return None
    if is_json:
        try:
            if any(json.loads(new).get(k) != v for k, v in changes.items()):
                return None
        except (ValueError, AttributeError):
            return None
    name = label or Path(path).name
    return "\n".join(difflib.unified_diff(
        text.splitlines(), new.splitlines(), f"a/{name}", f"b/{name}", lineterm="", n=2))
