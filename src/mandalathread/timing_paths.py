"""Parse OpenROAD ``report_checks`` STA output into typed timing paths (arc O-4).

The flow already gives us the WNS/TNS *scalars* (:mod:`mandalathread.ingest`). This
module turns the matching ``report_checks`` report into the actual **failing
paths** — startpoint, endpoint, slack, path kind, and the cells on the path — so a
timing fix can target the worst endpoint instead of resizing the whole design
blind.

Format facts, validated against a **real** LibreLane 3.0.4 / OpenROAD run (the
induced 3.6 ns-clock PWM, captured to ``tests/fixtures/timing/`` and the clean
O-0 reports under ``tests/fixtures/signoff/``):

  * A ``report_checks`` report is a sequence of *path blocks*, each opened by::

        Startpoint: _086_ (rising edge-triggered flip-flop clocked by clk)
        Endpoint: uo_out[0] (output port clocked by clk)
        Path Group: clk
        Path Type: max

    and closed by a line ``<value>   slack (MET)`` or ``slack (VIOLATED)``.
  * The path body lists, one cell per "driver" line, a leaf instance and its
    library cell: ``... ^ _086_/Q (sky130_fd_sc_hd__dfxtp_2)``. We collect the
    *instance* names (the part before ``/pin``) in path order — those are the
    cells a path-aware resizer would target.
  * OpenROAD prints the same worst path twice (under ``report_checks
    -unconstrained`` *and* under ``report_checks --slack_max``), so we dedupe by
    (startpoint, endpoint, path_type, rounded-slack).
  * A *clean* report's ``--slack_max`` section is literally ``No paths found.`` and
    every printed block ends ``slack (MET)`` — so :func:`parse_failing_paths`
    returns ``[]`` (the clean half of the gate).

We parse the **committed** ``.rpt`` text; we never invoke OpenROAD here (CI runs
plain ``pytest`` with no EDA tools). Generating a fresh report is an in-session
harden, captured once as a fixture.
"""

from __future__ import annotations

import re
from pathlib import Path

from .models import TimingPath

# "Startpoint: <name> (<descriptor>)" — descriptor tells us the path-endpoint kind.
_ENDPOINT_RE = re.compile(r"^(Startpoint|Endpoint):\s+(\S+)\s+\((.*)\)\s*$")
_PATH_TYPE_RE = re.compile(r"^Path Type:\s+(\S+)\s*$")
# A path-detail "driver" line: leading fanout int, then numeric cols, an edge
# arrow (^/v), then "<instance>/<pin> (<libcell>)". We want the instance name.
_CELL_RE = re.compile(
    r"^\s+\d+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+[\^v]\s+(\S+)\s+\(\S+\)\s*$"
)
# The block-closing slack line: "<value>   slack (MET|VIOLATED)".
_SLACK_RE = re.compile(r"^\s*(-?[\d.]+)\s+slack\s+\((MET|VIOLATED)\)\s*$")


def _classify_path_type(start_desc: str, end_desc: str) -> str:
    """Map the start/end descriptors to a coarse path kind.

    Descriptors seen on real sky130 runs: ``"... flip-flop clocked by clk"`` and
    ``"input port clocked by clk"`` / ``"output port clocked by clk"``.
    """
    start_ff = "flip-flop" in start_desc or "latch" in start_desc
    end_ff = "flip-flop" in end_desc or "latch" in end_desc
    start_port = "input port" in start_desc
    end_port = "output port" in end_desc
    if start_ff and end_ff:
        return "reg2reg"
    if start_port and end_ff:
        return "in2reg"
    if start_ff and end_port:
        return "reg2out"
    if start_port and end_port:
        return "in2out"
    return "other"


def parse_paths(text: str) -> list[TimingPath]:
    """Parse every path block in a ``report_checks`` report (MET and VIOLATED).

    Deduplicated and sorted worst-slack-first. Use :func:`parse_failing_paths`
    for just the violations.
    """
    paths: list[TimingPath] = []
    cur_start: str | None = None
    cur_start_desc = ""
    cur_end: str | None = None
    cur_end_desc = ""
    cur_type = "max"
    cur_cells: list[str] = []

    def _reset() -> None:
        nonlocal cur_start, cur_start_desc, cur_end, cur_end_desc, cur_type, cur_cells
        cur_start = cur_end = None
        cur_start_desc = cur_end_desc = ""
        cur_type = "max"
        cur_cells = []

    for line in text.splitlines():
        m = _ENDPOINT_RE.match(line)
        if m:
            which, name, desc = m.group(1), m.group(2), m.group(3)
            if which == "Startpoint":
                # A new block starts at Startpoint; drop any half-built state.
                _reset()
                cur_start, cur_start_desc = name, desc
            else:
                cur_end, cur_end_desc = name, desc
            continue
        m = _PATH_TYPE_RE.match(line)
        if m:
            cur_type = m.group(1)
            continue
        m = _CELL_RE.match(line)
        cut = m.group(1).find("/", 1) if m else -1
        if m and 0 < cut < len(m.group(1)) - 1:
            inst = m.group(1)[:cut]
            # Skip clock-tree buffers/leaves: they are not the data path's logic.
            if not (inst.startswith("clkbuf") or inst.startswith("clknet")):
                if inst not in cur_cells:
                    cur_cells.append(inst)
            continue
        m = _SLACK_RE.match(line)
        if m and cur_start is not None and cur_end is not None:
            slack = float(m.group(1))
            paths.append(
                TimingPath(
                    startpoint=cur_start,
                    endpoint=cur_end,
                    slack_ns=slack,
                    path_type=_classify_path_type(cur_start_desc, cur_end_desc),
                    violated=(m.group(2) == "VIOLATED"),
                    stages=list(cur_cells),
                    delay_type=cur_type,
                )
            )
            _reset()

    return _dedupe_sorted(paths)


def _dedupe_sorted(paths: list[TimingPath]) -> list[TimingPath]:
    """Drop duplicate prints of the same path; sort worst-slack-first."""
    seen: dict[tuple, TimingPath] = {}
    for p in paths:
        key = (p.startpoint, p.endpoint, p.path_type, p.delay_type, round(p.slack_ns, 4))
        # Prefer the richer record (more stages captured) on a tie.
        if key not in seen or len(p.stages) > len(seen[key].stages):
            seen[key] = p
    return sorted(seen.values(), key=lambda p: p.slack_ns)


def parse_failing_paths(text: str) -> list[TimingPath]:
    """The setup-violating paths only (slack < 0), sorted worst-first.

    The clean half of the O-4 oracle: a report whose paths all MET returns ``[]``.
    """
    return [p for p in parse_paths(text)
            if (p.violated or p.slack_ns < 0) and p.delay_type == "max"]


def parse_failing_paths_file(path: str | Path) -> list[TimingPath]:
    """Convenience wrapper: read a ``report_checks`` ``.rpt`` and parse failures."""
    return parse_failing_paths(Path(path).read_text())
