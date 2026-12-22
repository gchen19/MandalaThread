"""Functional test results, read as typed records.

cocotb writes a JUnit ``results.xml``. ``parse_junit`` reads it, ``run_cocotb`` runs a
test command and reads what that run wrote, and the other functions here point at a
failure: its cycle and signal, the waveform around it, missing coverage bins, or the
first sample that differs from a golden model.

A suite has passed only if at least one test ran and passed, and none failed. If every
test was skipped, no test ran, or the command itself failed, the design is not checked.
"""

from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .evidence import clip
from .models import CosimResult


@dataclass
class TestCase:
    name: str
    classname: str = ""
    status: str = "passed"  # passed | failed | error | skipped
    message: str = ""
    time_s: Optional[float] = None


@dataclass
class TestResults:
    __test__ = False  # not a pytest class

    total: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    cases: list[TestCase] = field(default_factory=list)
    #: why the results cannot be trusted: the command failed, or wrote no results
    error: str = ""

    @property
    def status(self) -> str:
        """``passed``, ``failed`` or ``not_checked``."""
        if self.failures or self.errors:
            return "failed"
        return "not_checked" if self.error or self.passed_count < 1 else "passed"

    @property
    def passed(self) -> bool:
        return self.status == "passed"

    @property
    def passed_count(self) -> int:
        return self.total - self.failures - self.errors - self.skipped

    @property
    def summary(self) -> str:
        """The result in one sentence."""
        bad = self.failures + self.errors
        if bad:
            return f"{bad} of {self.total} tests failed."
        if self.error:
            return f"Not checked. {self.error}"
        if not self.total:
            return "Not checked. No test ran."
        if self.passed_count < 1:
            return f"Not checked. All {self.total} tests were skipped."
        skipped = f" Skipped: {self.skipped}." if self.skipped else ""
        return f"{self.passed_count} of {self.total} tests passed.{skipped}"

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "summary": self.summary,
            "passed": self.passed,
            "total": self.total,
            "passed_count": self.passed_count,
            "failures": self.failures,
            "errors": self.errors,
            "skipped": self.skipped,
            "error": self.error,
            "cases": [vars(c) for c in self.cases],
        }


def _message(node: ET.Element) -> str:
    """The text of a ``<failure>``: cocotb 2 uses ``error_msg``, others ``message``."""
    if node.get("error_msg"):
        return f"{node.get('error_type', 'Error')}: {node.get('error_msg')}"
    return node.get("message") or node.get("msg") or node.text or ""


def parse_junit(path: str | Path) -> TestResults:
    """Read a JUnit XML file. Raises ``ET.ParseError`` if the file is not XML."""
    results = TestResults()
    root = ET.parse(Path(path)).getroot()
    # Suites can be nested, so go over the cases and not over the suites.
    for case in root.iter("testcase"):
        tc = TestCase(name=case.get("name", ""), classname=case.get("classname", ""),
                      time_s=_maybe_float(case.get("time")))
        failure, error = case.find("failure"), case.find("error")
        if failure is not None:
            tc.status, tc.message = "failed", _message(failure)
            results.failures += 1
        elif error is not None:
            tc.status, tc.message = "error", _message(error)
            results.errors += 1
        elif case.find("skipped") is not None:
            tc.status = "skipped"
            results.skipped += 1
        results.total += 1
        results.cases.append(tc)
    # A suite can fail outside its tests, for example in its setup.
    counted = max((sum(int(n) for n in (s.get("failures", ""), s.get("errors", ""))
                       if n.isdecimal())
                   for s in root.iter() if s.tag in ("testsuite", "testsuites")), default=0)
    if counted > results.failures + results.errors:
        results.error = (f"The results file counts {counted} failure(s) but does not say "
                         f"which test each one belongs to.")
    return results


def _maybe_float(value: Optional[str]) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _stamp(path: Path) -> Optional[tuple[int, int, int]]:
    """Changes whenever the file is written again; None if there is no file."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


def run_cocotb(
    command: list[str],
    cwd: str | Path,
    results_xml: str | Path = "results.xml",
) -> TestResults:
    """Run a test command such as ``["make", "SIM=verilator"]`` and read its results.

    Only a ``results.xml`` that this run wrote counts. A command that cannot start,
    fails without a recorded test failure, or leaves the file of an earlier run in
    place gives a result with status ``not_checked`` and the reason in ``error``.
    """
    xml_path = Path(cwd) / results_xml
    before = _stamp(xml_path)
    try:
        proc = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True,
                              errors="replace")
    except OSError as e:
        return TestResults(error=f"The test command did not start: {e}.")

    tail = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines()
            if ln.strip()][-3:]
    said = f" It ended with: {clip(' / '.join(tail))}" if tail else ""
    after = _stamp(xml_path)
    if after is None or after == before:
        what = ("wrote no results file" if after is None else
                "left the results file of an earlier run unchanged")
        return TestResults(error=f"The test command {what} ({xml_path}) and exited with "
                                 f"status {proc.returncode}.{said}")
    try:
        results = parse_junit(xml_path)
    except ET.ParseError as e:
        return TestResults(error=f"{xml_path} is not valid XML: {e}.{said}")
    except OSError as e:
        return TestResults(error=f"The results file cannot be read: {e}.{said}")
    if proc.returncode != 0:
        results.error = (f"The test command exited with status {proc.returncode}.{said}")
    return results


# --- where a test failed ------------------------------------------------------


@dataclass
class TestFailure:
    """A localized functional failure recovered from a cocotb JUnit <failure>.

    The coordinates an agent needs to find the bug: *which* test, *when*
    (``cycle`` for a synchronous design, else ``time`` with ``time_unit``),
    *which* ``signal``, and the ``expected`` vs ``got`` values. Any field may be
    ``None`` when the assertion message did not encode it; ``message`` always
    carries the raw assertion text as a fallback for the report/prompt.
    """

    __test__ = False  # not a pytest test class (name starts with "Test")

    test: str = ""
    cycle: Optional[int] = None
    time: Optional[float] = None
    time_unit: Optional[str] = None
    signal: Optional[str] = None
    expected: Optional[str] = None
    got: Optional[str] = None
    message: str = ""

    @property
    def localized(self) -> bool:
        """True iff we recovered enough to point at a coordinate (cycle/time)."""
        return self.cycle is not None or self.time is not None

    def to_dict(self) -> dict:
        return vars(self)


@dataclass
class Coverage:
    """A functional-coverage summary (e.g. an FSM-state cover point).

    ``points_hit``/``points_total`` are the bin counts; ``by_bin`` maps each bin
    name to its hit count (0 == never exercised). ``missing_bins`` names the
    unhit bins — the actionable part: a 3/4 coverage report is only useful if it
    says *which* state was never reached.
    """

    points_hit: int = 0
    points_total: int = 0
    by_bin: dict[str, int] = field(default_factory=dict)
    point: str = ""  # the cover-point name, if the summary records one

    @property
    def complete(self) -> bool:
        return self.points_total > 0 and self.points_hit >= self.points_total \
            and not self.missing_bins

    @property
    def missing_bins(self) -> list[str]:
        return [name for name, hits in self.by_bin.items() if not hits]

    def to_dict(self) -> dict:
        return {
            "points_hit": self.points_hit,
            "points_total": self.points_total,
            "complete": self.complete,
            "missing_bins": self.missing_bins,
            "by_bin": self.by_bin,
            "point": self.point,
        }


# cocotb wraps a user assertion as e.g.
#   "AssertionError: count mismatch at cycle 255: signal count expected 255 got 254"
# These patterns recover the coordinates from that free-ish text. They are
# deliberately tolerant (case-insensitive, optional pieces) so a hand-written
# assert message still localizes as far as it can.
_RE_CYCLE = re.compile(r"\b(?:cycle|clk|tick)\s*[:=]?\s*(\d+)", re.IGNORECASE)
_RE_TIME = re.compile(r"(?:\btime|@)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(ps|ns|us|ms|s)?\b", re.IGNORECASE)
_RE_SIGNAL = re.compile(r"\bsignal\s+([A-Za-z_][\w.\[\]]*)", re.IGNORECASE)
_RE_EXP_GOT = re.compile(
    r"\bexpected\s+(?P<exp>\S+?)\s*[,;]?\s+(?:but\s+)?(?:got|was|actual)\s+(?P<got>\S+)",
    re.IGNORECASE,
)
_RE_EQ_NEQ = re.compile(
    r"\b(?P<got>\S+)\s*!=\s*(?P<exp>\S+)", re.IGNORECASE
)


def parse_failure_message(message: str, *, test: str = "") -> TestFailure:
    """Extract a :class:`TestFailure` coordinate from one assertion message.

    Pure and tolerant: recovers whatever the wording exposes (cycle/time,
    signal, expected/got) and always keeps the raw ``message``.
    """
    tf = TestFailure(test=test, message=message.strip())

    m = _RE_CYCLE.search(message)
    if m:
        tf.cycle = int(m.group(1))
    else:
        mt = _RE_TIME.search(message)
        if mt:
            tf.time = float(mt.group(1))
            tf.time_unit = mt.group(2)

    ms = _RE_SIGNAL.search(message)
    if ms:
        tf.signal = ms.group(1)

    me = _RE_EXP_GOT.search(message)
    if me:
        tf.expected = me.group("exp").rstrip(".,;")
        tf.got = me.group("got").rstrip(".,;")
    else:
        mn = _RE_EQ_NEQ.search(message)
        if mn:
            tf.got = mn.group("got").rstrip(".,;")
            tf.expected = mn.group("exp").rstrip(".,;")
    return tf


def parse_failures(path: str | Path) -> list[TestFailure]:
    """One :class:`TestFailure` per failed test in a JUnit XML file.

    An empty list is not a pass: every test may have been skipped. Use
    :func:`parse_junit` for the verdict.
    """
    return [parse_failure_message(c.message, test=c.name)
            for c in parse_junit(path).cases if c.status in ("failed", "error")]


def parse_coverage(path: str | Path) -> Coverage:
    """Parse a functional-coverage summary (JSON) into a typed :class:`Coverage`.

    Accepts the cocotb_coverage-style export this repo's fixtures emit::

        {"point": "fsm.state", "points_total": 4, "points_hit": 3,
         "by_bin": {"IDLE": 1, "LOAD": 1, "RUN": 1, "DONE": 0}}

    ``points_hit``/``points_total`` are taken verbatim if present, else derived
    from ``by_bin`` so a summary that only ships the bin map still works.
    """
    data = json.loads(Path(path).read_text())
    by_bin = {str(k): int(v) for k, v in (data.get("by_bin") or {}).items()}
    total = data.get("points_total")
    hit = data.get("points_hit")
    if total is None:
        total = len(by_bin)
    if hit is None:
        hit = sum(1 for v in by_bin.values() if v)
    return Coverage(
        points_hit=int(hit),
        points_total=int(total),
        by_bin=by_bin,
        point=str(data.get("point", "")),
    )


# --- VCD window extractor ---------------------------------------------------
# A minimal VCD reader: enough to slice "these signals over this time window"
# into a compact text table. It is *not* a full VCD implementation (no real/
# string vars beyond skipping them) — just the digital-vector subset cocotb +
# iverilog emit, which is all the report card needs.


def _vcd_signal_key(name: str, signals: dict[str, str]) -> Optional[str]:
    """Resolve a (possibly hierarchical) signal name to its VCD id char."""
    if name in signals:
        return signals[name]
    # allow a bare leaf name to match a hierarchical decl (top.dut.count)
    for full, sid in signals.items():
        if full == name or full.endswith("." + name) or full.split(".")[-1] == name:
            return sid
    return None


@dataclass
class VcdWindow:
    """A compact signal × time slice of a VCD (the waveform around a failure)."""

    signals: list[str] = field(default_factory=list)
    times: list[int] = field(default_factory=list)  # timestamps (in VCD timescale units)
    rows: list[dict[str, str]] = field(default_factory=list)  # one per time: {signal: value}
    timescale: str = ""
    missing: list[str] = field(default_factory=list)  # asked for, but not in the file

    def to_text(self) -> str:
        """Render the slice as a fixed-width text table for the card / agent."""
        gone = f"(not in the VCD file: {', '.join(self.missing)})" if self.missing else ""
        if not self.signals and gone:
            return gone
        if not self.times:
            return "(no samples in window)"
        cols = ["time"] + self.signals
        widths = {c: len(c) for c in cols}
        for t, row in zip(self.times, self.rows):
            widths["time"] = max(widths["time"], len(str(t)))
            for s in self.signals:
                widths[s] = max(widths[s], len(row.get(s, "x")))
        header = " | ".join(c.ljust(widths[c]) for c in cols)
        sep = "-+-".join("-" * widths[c] for c in cols)
        lines = [header, sep]
        for t, row in zip(self.times, self.rows):
            cells = [str(t).ljust(widths["time"])]
            cells += [row.get(s, "x").ljust(widths[s]) for s in self.signals]
            lines.append(" | ".join(cells))
        return "\n".join(lines + ([gone] if gone else []))


_TIME_UNITS = {"fs": 1e-15, "ps": 1e-12, "ns": 1e-9, "us": 1e-6, "ms": 1e-3, "s": 1.0}


def _vcd_time(value: float, unit: str, timescale: str) -> int:
    """``value`` in ``unit`` as a timestamp of a file with this ``$timescale``."""
    m = re.fullmatch(r"(\d+)\s*([munpf]?s)", timescale)
    if not m or unit.lower() not in _TIME_UNITS:
        raise ValueError(f"cannot convert {value:g} {unit} to the VCD timescale "
                         f"{timescale!r}")
    return round(value * _TIME_UNITS[unit.lower()]
                 / (int(m.group(1)) * _TIME_UNITS[m.group(2)]))


def vcd_window(
    path: str | Path,
    signals: Sequence[str],
    *,
    center_time: Optional[float] = None,
    center_unit: Optional[str] = None,
    cycle: Optional[int] = None,
    clock_period: Optional[int] = None,
    pre: int = 3,
    post: int = 1,
) -> VcdWindow:
    """Extract an N-signal × M-sample slice of a VCD around a failure point.

    The window is centred on ``center_time``, which is a VCD timestamp or, with
    ``center_unit`` ("ns", ...), a time that is converted with the file's timescale. For a
    synchronous design ``cycle * clock_period`` can be given instead. With neither, the
    window is the end of the file. ``pre``/``post`` set how many recorded timestamps of
    context to keep on each side. Values are the last-known value of each signal
    at each retained timestamp (proper VCD level-hold semantics).

    Only ``signals`` are tracked; a bare leaf name (``count``) matches a
    hierarchical declaration (``counter_tb.dut.count``).
    """
    text = Path(path).read_text()
    # --- parse declarations: map var names -> id chars, and the timescale ----
    name_to_id: dict[str, str] = {}
    timescale = ""
    scope: list[str] = []
    body_start = 0
    lines = text.splitlines()
    for i, line in enumerate(lines):
        toks = line.split()
        if not toks:
            continue
        if toks[0] == "$timescale":  # "1ps" is on this line or on the next one
            rest = toks[1:] or (lines[i + 1].split() if i + 1 < len(lines) else [])
            timescale = " ".join(t for t in rest if t != "$end")
        elif toks[0] == "$scope" and len(toks) >= 3:
            scope.append(toks[2])
        elif toks[0] == "$upscope":
            if scope:
                scope.pop()
        elif toks[0] == "$var" and len(toks) >= 5:
            # $var <type> <width> <id> <name> [bitrange] $end
            sid, vname = toks[3], toks[4]
            full = ".".join(scope + [vname])
            name_to_id.setdefault(full, sid)
        elif toks[0] == "$enddefinitions":
            body_start = i + 1
            break

    wanted: dict[str, str] = {}  # signal-name -> id
    for s in signals:
        sid = _vcd_signal_key(s, name_to_id)
        if sid is not None:
            wanted[s] = sid
    id_to_names: dict[str, list[str]] = {}  # several names can share one id
    for s, sid in wanted.items():
        id_to_names.setdefault(sid, []).append(s)

    # --- walk the value-change body, holding last-known values ---------------
    samples: list[tuple[int, dict[str, str]]] = []  # (time, {signal: value})
    cur: dict[str, str] = {s: "x" for s in wanted}
    t = 0
    have_t = False

    def _emit():
        if have_t:
            samples.append((t, dict(cur)))

    for line in lines[body_start:]:
        line = line.strip()
        if not line or line.startswith("$"):
            continue
        if line[0] == "#":
            # timestamp boundary: flush the previous time's state
            _emit()
            try:
                t = int(line[1:])
            except ValueError:
                continue
            have_t = True
        elif line[0] in "bB":
            # vector: "b<bits> <id>"
            parts = line.split()
            if len(parts) == 2:
                for s in id_to_names.get(parts[1], []):
                    cur[s] = _vcd_value(parts[0][1:])
        elif line[0] in "rR":
            parts = line.split()
            if len(parts) == 2:
                for s in id_to_names.get(parts[1], []):
                    cur[s] = parts[0][1:]
        else:
            # scalar: "<value><id>" (e.g. "1#", "x!")
            val, sid = line[0], line[1:]
            for s in id_to_names.get(sid, []):
                cur[s] = _vcd_value(val)
    _emit()  # final timestamp

    # --- pick the window -----------------------------------------------------
    if center_time is None:
        if cycle is not None and clock_period is not None:
            center_time = cycle * clock_period
        else:
            center_time = samples[-1][0] if samples else 0
    elif center_unit:
        center_time = _vcd_time(center_time, center_unit, timescale)

    # nearest recorded timestamp at or before center, else the first after
    idx = 0
    for j, (st, _) in enumerate(samples):
        if st <= center_time:
            idx = j
        else:
            break
    lo = max(0, idx - pre)
    hi = min(len(samples), idx + post + 1)
    win = samples[lo:hi]

    out = VcdWindow(signals=list(wanted.keys()), timescale=timescale,
                    missing=[s for s in signals if s not in wanted])
    for st, row in win:
        out.times.append(st)
        out.rows.append(row)
    return out


def _vcd_value(bits: str) -> str:
    """Render a VCD bit-vector as a decimal when purely binary, else raw bits.

    Keeps ``x``/``z`` vectors readable (returned verbatim) while collapsing a
    clean binary vector to a decimal an agent reads at a glance.
    """
    if bits in ("0", "1"):
        return bits
    if all(c in "01" for c in bits):
        try:
            return str(int(bits, 2))
        except ValueError:
            return bits
    return bits


def format_test_failure(tf: TestFailure) -> str:
    """One-line, report-card-friendly summary of a localized failure."""
    where = (
        f"cycle {tf.cycle}" if tf.cycle is not None
        else (f"t={tf.time}{tf.time_unit or ''}" if tf.time is not None else "?")
    )
    sig = f" signal `{tf.signal}`" if tf.signal else ""
    vals = (
        f": expected {tf.expected}, got {tf.got}"
        if tf.expected is not None or tf.got is not None else ""
    )
    return f"{tf.test or 'test'} FAILED @ {where}{sig}{vals}"


def format_coverage(cov: Coverage) -> str:
    """One-line coverage summary naming the missing bins."""
    head = f"coverage {cov.points_hit}/{cov.points_total}"
    if cov.point:
        head = f"{cov.point}: {head}"
    if cov.complete:
        return f"{head} — all bins hit"
    missing = ", ".join(cov.missing_bins) or "?"
    return f"{head} — missing: {missing}"


# --- comparison with a golden model -------------------------------------------
# Takes plain integers, so the package does not need numpy. The designs supply the
# model.


def diff_streams(
    rtl: Sequence[int] | Iterable[int],
    model: Sequence[int] | Iterable[int],
    *,
    tolerance: int = 0,
    label: str = "",
) -> CosimResult:
    """Diff an RTL output stream against a golden-model stream, sample-by-sample.

    Returns a typed :class:`~mandalathread.models.CosimResult` recording the first
    sample where ``abs(rtl[i] - model[i]) > tolerance`` (``tolerance=0`` == bit
    exact), the values + error there, and the worst error magnitude. A length
    mismatch (a wrong-decimation bug emits the wrong sample count) is itself
    flagged and, if no earlier value divergence exists, reported as the first
    out-of-range index. ``matched`` is True only when there are samples, the streams
    are equal in length and they agree within tolerance everywhere.
    """
    rtl = [int(x) for x in rtl]
    model = [int(x) for x in model]
    n = min(len(rtl), len(model))

    res = CosimResult(n_samples=n, tolerance=tolerance, label=label)
    if len(rtl) != len(model):
        res.length_mismatch = (len(rtl), len(model))

    for i in range(n):
        err = rtl[i] - model[i]
        mag = abs(err)
        if mag > res.max_abs_error:
            res.max_abs_error = mag
        if mag > tolerance and res.first_divergence is None:
            res.first_divergence = i
            res.rtl_value = rtl[i]
            res.model_value = model[i]
            res.error_at_divergence = err

    # No value divergence in the overlap, but the streams are different lengths:
    # localize the divergence at the first index the shorter stream lacks.
    if res.first_divergence is None and res.length_mismatch is not None:
        res.first_divergence = n
        res.rtl_value = rtl[n] if n < len(rtl) else None
        res.model_value = model[n] if n < len(model) else None

    res.matched = (n > 0 and res.first_divergence is None
                   and res.length_mismatch is None)
    return res


def load_stream(path: str | Path) -> list[int]:
    """Load a one-integer-per-line output-stream fixture (``# ...`` lines ignored)."""
    out: list[int] = []
    for line in Path(path).read_text().splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(int(s))
    return out


def format_cosim_result(res: CosimResult) -> str:
    """One-line, report-card-friendly summary of a co-sim diff."""
    tag = f"{res.label}: " if res.label else ""
    if res.matched:
        return f"{tag}co-sim PASS — {res.n_samples} samples match golden model (tol={res.tolerance})"
    if not res.n_samples and res.length_mismatch is None:
        return f"{tag}co-sim not checked: there are no samples"
    parts = [f"{tag}co-sim FAIL"]
    if res.first_divergence is not None:
        parts.append(
            f"first divergence @ sample {res.first_divergence} "
            f"(rtl={res.rtl_value}, model={res.model_value}, err={res.error_at_divergence})"
        )
    if res.length_mismatch is not None:
        parts.append(f"length {res.length_mismatch[0]} vs {res.length_mismatch[1]}")
    parts.append(f"max|err|={res.max_abs_error}")
    return "; ".join(parts)
