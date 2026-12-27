#!/usr/bin/env python3
"""The LibreLane doctor as a CI step. ``action.yml`` runs this file.

It finds the newest LibreLane run of the job, explains it, and writes the answer to
the job summary, to one annotation, to the log and to the step's outputs. When
LibreLane never ran, it checks the project files instead.

What the job can rely on:

* It always exits 0. The doctor explains a result and never changes one, not even
  when it breaks itself.
* It needs Python 3.10 and nothing else: no packages, no network, no token.
* It writes only to the files GitHub hands it and to one JSON file in RUNNER_TEMP,
  never to the project.
* Everything it reads may come from a stranger's pull request. Log text cannot
  issue workflow commands, and a link inside the project that points out of it is
  not followed.

Inputs come from the environment: DOCTOR_RUN_DIR, DOCTOR_TARGET, DOCTOR_REPO,
DOCTOR_PREFLIGHT.
"""

from __future__ import annotations

import errno
import json
import os
import re
import secrets
import signal
import stat
import sys
import tempfile
import traceback
from pathlib import Path

TIME_LIMIT_S = 120
SUMMARY_LIMIT = 100_000  # bytes; GitHub drops a step summary above 1 MiB
LOG_LIMIT = 100_000
OUTPUT_LIMIT = 1_000
ANNOTATION_LIMIT = 2_000


class TooSlow(BaseException):
    """Not an Exception (and not an OSError), so no handler on the way eats it."""


def _too_slow(signum, frame):
    raise TooSlow


# ------------------------------------------------------------------- safety

#: paths that :func:`confine_reads` refused
refused: set[str] = set()


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def confine_reads(roots: list[Path]) -> None:
    """From now on, refuse to open or list anything that lies in ``roots`` by name but
    is really elsewhere (a symlink), anything in a ``.git`` directory (it can hold the
    job's token), and anything that is not a plain file (a pipe would block). A refusal
    looks like an unreadable file to the readers. Calls add up: each one is a further limit."""
    given = [os.path.abspath(r) for r in roots]
    real = [os.path.realpath(r) for r in roots]

    def hook(event, args):
        if event not in ("open", "os.listdir", "os.scandir"):
            return
        if not args or not isinstance(args[0], (str, bytes, os.PathLike)):
            return
        path = os.path.abspath(os.fsdecode(args[0]))
        if not any(_inside(path, r) for r in given + real):
            return
        target = os.path.realpath(os.fsdecode(args[0]))
        if not any(_inside(target, r) for r in real) or ".git" in target.split(os.sep):
            refused.add(path)
            raise PermissionError(errno.EACCES, "link out of the project", path)
        if event == "open":
            try:
                regular = stat.S_ISREG(os.stat(target).st_mode)
            except OSError:
                return
            if not regular:
                refused.add(path)
                raise PermissionError(errno.EACCES, "not a regular file", path)

    sys.addaudithook(hook)


def cap_markdown(text: str, limit: int = SUMMARY_LIMIT) -> str:
    """Cut at a line, and close whatever the cut left open."""
    data = text.encode("utf-8", "replace")
    if len(data) <= limit:
        return text
    kept = data[:limit].decode("utf-8", "ignore")
    kept = kept[:kept.rfind("\n") + 1] or kept
    fence, details = "", 0
    for line in kept.split("\n"):
        m = re.match(r"`{3,}", line)
        if m and not fence:
            fence = m.group()
        elif fence and line == fence:
            fence = ""
        elif not fence:
            details += line.startswith("<details>") - line.startswith("</details>")
    return (kept + "\n" + (fence + "\n" if fence else "") + "\n</details>\n" * details
            + "\nThis report was cut short.\n")


def _property(s: str) -> str:
    """A value for the ``file=`` part of a workflow command."""
    s = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", s)
    for a, b in (("%", "%25"), (":", "%3A"), (",", "%2C")):
        s = s.replace(a, b)
    return s


def _cap_command(s: str) -> str:
    return s if len(s) <= ANNOTATION_LIMIT else re.sub(r"%\w?$", "", s[:ANNOTATION_LIMIT])


# ------------------------------------------------------------- the examination

def find_run(repo: Path, wanted: str):
    """The run to explain: the newest one, also if it is empty. None if there is none.

    The project root itself is not a candidate: the wafer.space Makefile copies
    ``final/`` there, which looks like a run."""
    from mandalathread import runstate as rs

    if wanted:
        base = repo / wanted
        if rs.inspect_run(base).status != rs.NOT_A_RUN:
            return base
        holders = [base, base / "runs", base / "librelane" / "runs"]
    else:
        holders = [repo / "runs", repo / "librelane" / "runs"]
    found = []
    for holder in holders:
        try:
            entries = [p for p in holder.iterdir() if p.is_dir()]
        except OSError:
            continue
        for p in entries:
            try:
                if rs.inspect_run(p).status != rs.NOT_A_RUN:
                    found.append((rs.run_mtime(p), p.name, p))
            except OSError:
                continue  # a link out of the project
    return max(found)[2] if found else None


def project_of(repo: Path, run) -> Path:
    """The project a run belongs to, when that is not ``repo`` itself (a repository
    with several designs)."""
    from mandalathread import preflight as pf

    if run is not None and run.parent.name == "runs":
        root = run.parent.parent
        root = root.parent if root.name == "librelane" else root
        if pf.detect_project(root) != "generic" or any(
                (root / n).is_file() for n in ("config.yaml", "config.json")):
            return root
    return repo


class Report:
    status = verdict = headline = first_fix = text = markdown = annotation = ""
    data: dict = {}


def examine(repo: Path, wanted: str, target: str, want_preflight: bool,
            workspace: Path) -> Report:
    from mandalathread import diagnose as dg
    from mandalathread import gates as gt
    from mandalathread import preflight as pf
    from mandalathread import runstate as rs
    from mandalathread.targets import TINYTAPEOUT

    r = Report()
    run = find_run(repo, wanted)
    hint = run if run is not None or not wanted else repo / wanted
    root = project_of(repo, hint)
    if not _inside(os.path.abspath(root), os.path.abspath(repo)):
        confine_reads([root, repo / wanted])
    d = dg.diagnose(run, target=target, repo_root=root) if run is not None else None
    pre = None
    if want_preflight:
        pdk = (d.pdk if d else None) or os.environ.get("PDK") or None
        pre = pf.preflight(root, target=target, pdk=str(pdk) if pdk else None)
        real_run = d is not None and d.status != rs.NOT_STARTED
        if not pre.is_project or (real_run and pf.detect_project(root) != pre.target):
            pre = None  # e.g. a downloaded log artifact: a run, but no project around it
    errors = pre.errors if pre else []

    # A run that did not fail cannot explain a failed job. Errors in the project files can,
    # unless the project does not use the Tiny Tapeout action, whose run is always "wokwi".
    # The same goes for a run with another config: LibreLane makes no new one when it
    # rejects the config. (File times alone say nothing here: a checkout renews them.)
    old_run = d is not None and not d.failed and (bool(d.config_changes) or bool(errors) and (
        pre.target != TINYTAPEOUT or run.name == "wokwi"))
    if d is not None and d.status != rs.NOT_STARTED and not old_run:
        r.status, r.verdict, r.headline = d.status, d.verdict, d.headline
        r.first_fix = d.fixes[0].title if d.fixes else ""
        r.text, r.markdown = dg.to_text(d), dg.to_markdown(d)
        r.annotation = dg.github_annotation(d)
        extra = ""
        if not d.failed:
            extra = ("If this job failed, LibreLane is probably not the reason. Look at the "
                     "other steps in the job log.")
        elif errors:
            extra = ("The project files also have errors that stop a job before LibreLane "
                     "starts. If this job got no further than that, the run above is from "
                     "an earlier job.")
        if extra:
            r.text += f"\n{extra}\n"
            r.markdown += f"\n{extra}\n"
        if pre and pre.problems:  # a warning can be the whole answer: a wrong clock passes
            r.text += "\n" + pf.to_text(pre)
            r.markdown += "\n" + pf.to_markdown(pre, heading=False)
            if not errors:
                p = pre.problems[0]
                note = dg._plain(f" The project files: {p.message} ({p.where}).").replace("%", "%25")
                r.annotation = re.sub(r"^::notice ", "::warning ", r.annotation) + note
    else:
        r.status = d.status if d else rs.NOT_STARTED if pre else rs.NOT_A_RUN
        r.verdict = d.verdict if d else gt.INCOMPLETE
        no_run = "There is no LibreLane run to read."
        if errors:
            r.headline, r.first_fix = pre.headline, errors[0].fix
            body = ["The project files have errors that stop a job before LibreLane starts."]
            if d is None:
                body.append(f"{no_run} The job probably stopped at these errors.")
            elif d.status == rs.NOT_STARTED:
                body.append(d.headline)
            else:
                body.append("The newest run did not fail, so it is probably from an "
                            f"earlier job. It says: {d.headline}")
        else:
            r.headline = (
                "LibreLane probably made no new run: the newest one had another config "
                f"({dg._some(d.config_changes)})." if old_run else d.headline if d else
                f"{no_run} The job probably failed before LibreLane started.")
            likely = pre.stoppers if pre and d is None else []
            if likely:
                r.headline = f"{no_run} A possible reason: {likely[0].message} ({likely[0].where})."
                r.first_fix = likely[0].fix
            body = [r.headline]
            if old_run:
                body.append(f"That run did not fail. It says: {d.headline}")
            if wanted and d is None:
                body.append(f"The doctor looked for a run in {wanted}.")
            if not (d and d.errors):
                body.append("Look for the first error in the job log. Common reasons are a "
                            "failed download (PDK, container or Python package), a bad "
                            "config key, and top module ports that do not match the "
                            "template.")
        if d and d.status == rs.NOT_STARTED:
            body += [e.text for e in d.errors]
        r.text = "\n".join(dg._plain(x) for x in body) + "\n"
        r.markdown = "\n\n".join(["## ❌ LibreLane doctor", *(dg._md(x) for x in body)]) + "\n"
        if pre:
            r.text += "\n" + pf.to_text(pre)
            r.markdown += "\n" + pf.to_markdown(pre, heading=False)
        message = dg._plain(r.headline + (f" Fix: {r.first_fix}" if r.first_fix else ""))
        place = ""
        if errors:
            file = os.path.relpath(root / errors[0].file, workspace)
            place = f"file={_property(file)}," + (
                f"line={errors[0].line}," if errors[0].line else "")
        r.annotation = (f"::error {place}title=LibreLane doctor::"
                        + message.replace("%", "%25"))
    if refused:
        note = (f"{len(refused)} path{'s' if len(refused) != 1 else ''} in the project "
                "not read: a link that leads out of the project, or not a plain file.")
        r.text += f"\n{note}\n"
        r.markdown += f"\n{note}\n"
    r.data = d.to_dict() if d else {"schema_version": dg.SCHEMA_VERSION}
    r.data.update(status=r.status, verdict=r.verdict, headline=r.headline)
    if pre:
        r.data["preflight"] = pre.to_dict()
    return r


# -------------------------------------------------------------------- output

def _append(var: str, text: str) -> None:
    path = os.environ.get(var)
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            f.write(text)
    except OSError as e:
        print(f"The doctor could not write to {var} ({type(e).__name__}).")


def write_outputs(values: dict) -> None:
    out = []
    for name, value in values.items():
        value = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(value))[:OUTPUT_LIMIT]
        mark = f"doctor_{secrets.token_hex(16)}"
        out.append(f"{name}<<{mark}\n{value}\n{mark}\n")
    _append("GITHUB_OUTPUT", "".join(out))


def write_json(data: dict) -> str:
    try:
        fd, path = tempfile.mkstemp(prefix="librelane-doctor-", suffix=".json",
                                    dir=os.environ.get("RUNNER_TEMP") or None)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return path
    except OSError:
        return ""


def publish(r: Report) -> None:
    write_outputs({"status": r.status, "verdict": r.verdict, "headline": r.headline,
                   "first-fix": r.first_fix, "json": write_json(r.data)})
    _append("GITHUB_STEP_SUMMARY", cap_markdown(r.markdown) + "\n")
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}")
    print(r.text[:LOG_LIMIT])
    print(f"::{token}::")
    print(_cap_command(r.annotation), flush=True)


def run() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    workspace = Path(os.environ.get("GITHUB_WORKSPACE") or os.getcwd())
    repo = workspace / os.environ.get("DOCTOR_REPO", "").strip()
    wanted = os.environ.get("DOCTOR_RUN_DIR", "").strip()
    target = os.environ.get("DOCTOR_TARGET", "").strip().lower() or "auto"
    want_preflight = os.environ.get("DOCTOR_PREFLIGHT", "").strip().lower() != "false"
    from mandalathread.targets import TARGETS

    if target not in ("auto", *TARGETS):
        print("::warning title=LibreLane doctor::Unknown target. Use auto, "
              f"{', '.join(TARGETS)}. Continuing with auto.")
        target = "auto"
    # Outside the workspace only what the workflow's author named is readable.
    confine_reads([workspace] + [
        p for p in (repo, repo / wanted)
        if not _inside(os.path.abspath(p), os.path.abspath(workspace))])
    # And in the workspace only the project: it can lie next to a private checkout.
    named = [] if _inside(os.path.abspath(repo / wanted), os.path.abspath(repo)) else [repo / wanted]
    confine_reads([repo, *named])
    report = examine(repo, wanted, target, want_preflight, workspace)
    if hasattr(signal, "SIGALRM"):
        signal.alarm(0)  # nothing may interrupt the output half-way
    publish(report)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if sys.version_info < (3, 10):
        print("::warning title=LibreLane doctor::The doctor needs Python 3.10 or newer. "
              "The job result is not affected.")
        return 0
    try:
        if hasattr(signal, "SIGALRM"):
            signal.signal(signal.SIGALRM, _too_slow)
            signal.alarm(TIME_LIMIT_S)
        run()
    except BaseException as e:  # noqa: BLE001 - a doctor must never fail the job
        if hasattr(signal, "SIGALRM"):
            signal.alarm(0)
        where = traceback.extract_tb(e.__traceback__)[-1:]
        at = f" at {Path(where[0].filename).name}:{where[0].lineno}" if where else ""
        what = f"took longer than {TIME_LIMIT_S} s" if isinstance(e, TooSlow) \
            else f"failed: {type(e).__name__}{at}"
        write_outputs({"status": "error", "verdict": "", "headline": "", "first-fix": "",
                       "json": ""})
        line = f"The doctor itself {what}. The job result is not affected."
        _append("GITHUB_STEP_SUMMARY", line + "\n")
        print(f"::warning title=LibreLane doctor::{line}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
