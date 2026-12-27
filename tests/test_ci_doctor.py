"""The CI doctor, run the way a GitHub runner runs a composite action: the ``run:`` text
of action.yml through bash, in an empty environment plus what the runner sets."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from captured_runs import tinytapeout, unpack

ROOT = Path(__file__).resolve().parent.parent
ACTION = yaml.safe_load((ROOT / "action.yml").read_text())

pytestmark = pytest.mark.skipif(
    os.name != "posix" or not shutil.which("bash") or not shutil.which("python3"),
    reason="needs bash and python3")


class Result:
    def __init__(self, proc, out: Path, summary: Path):
        self.code, self.stdout, self.stderr = proc.returncode, proc.stdout, proc.stderr
        self.summary = summary.read_text(encoding="utf-8")
        self.outputs = {}
        lines = out.read_text(encoding="utf-8").split("\n")
        while lines and lines[0]:
            name, mark = lines.pop(0).split("<<")
            end = lines.index(mark)
            self.outputs[name] = "\n".join(lines[:end])
            lines = lines[end + 1:]

    @property
    def commands(self) -> list[str]:
        """The workflow commands the runner would act on."""
        active, stop = [], None
        for line in re.split(r"\r\n|\r|\n", self.stdout + "\n" + self.stderr):
            if stop:
                stop = None if line == f"::{stop}::" else stop
            elif line.startswith("::stop-commands::"):
                stop = line[len("::stop-commands::"):]
            elif line.lstrip().startswith("::") or "##[" in line:
                active.append(line)
        assert stop is None, "commands were left disabled"
        return active

    @property
    def json(self) -> dict:
        return json.loads(Path(self.outputs["json"]).read_text())


def run_action(workspace: Path, tmp: Path, timeout: float = 60, env=None, **inputs) -> Result:
    tmp.mkdir(parents=True, exist_ok=True)
    out, summary = tmp / "output", tmp / "summary"
    out.write_text("")
    summary.write_text("")
    values = {k: str(v.get("default", "")) for k, v in ACTION["inputs"].items()}
    given = {k.replace("_", "-"): v for k, v in inputs.items()}
    assert set(given) <= set(values)
    values |= given
    (step,) = ACTION["runs"]["steps"]
    script = tmp / "step.sh"
    script.write_text(step["run"])
    python = tmp / "bin"  # the interpreter under test, whatever the PATH says
    python.mkdir(exist_ok=True)
    if not (python / "python3").exists():
        (python / "python3").write_text(
            f'#!/bin/sh\nexec "{os.path.realpath(sys.executable)}" "$@"\n')
        (python / "python3").chmod(0o755)
    full = {"PATH": f"{python}:/usr/bin:/bin",
            "GITHUB_ACTION_PATH": str(ROOT), "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(summary),
            "RUNNER_TEMP": str(tmp)}
    for k, v in step["env"].items():
        full[k] = re.sub(r"\$\{\{ inputs\.([\w-]+) \}\}", lambda m: values[m.group(1)], v)
    proc = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
        cwd=workspace, env=full | (env or {}), capture_output=True, encoding="utf-8",
        errors="surrogateescape", timeout=timeout, stdin=subprocess.DEVNULL)
    return Result(proc, out, summary)


def healthy(r: Result) -> None:
    """What holds after every run, whatever the input was."""
    assert r.code == 0 and "Traceback" not in r.stderr
    assert set(r.outputs) == {"status", "verdict", "headline", "first-fix", "json"}
    assert len(r.commands) == 1 and r.commands[0].startswith(("::error ", "::notice ",
                                                              "::warning "))
    assert 0 < len(r.summary.encode()) < 200_000


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "workspace"
    w.mkdir()
    return w


@pytest.fixture
def act(ws, tmp_path):
    return lambda **kw: run_action(ws, tmp_path / "runner", **kw)


def tt_run(ws: Path, name: str = "placement_abort") -> Path:
    """A captured run as runs/wokwi of a Tiny Tapeout project that passes preflight."""
    from test_preflight import project
    project(ws)
    run = tinytapeout(unpack(name, ws / "runs" / "wokwi"), ws)
    project(ws)
    return run


def files(root: Path) -> dict[str, float]:
    return {str(p.relative_to(root)): p.lstat().st_mtime for p in root.rglob("*")}


# ------------------------------------------------------------------- the action

def test_action_metadata():
    (step,) = ACTION["runs"]["steps"]
    assert ACTION["runs"]["using"] == "composite"
    assert "${{" not in step["run"]  # inputs reach the shell through env only
    for name, o in ACTION["outputs"].items():
        assert o["value"] == f"${{{{ steps.{step['id']}.outputs.{name} }}}}"


@pytest.mark.parametrize("name", ["tinytapeout", "wafer-space"])
def test_examples(name):
    wf = yaml.safe_load((ROOT / "ci" / "examples" / f"{name}.yml").read_text())
    (job,) = wf["jobs"].values()
    steps = job["steps"]
    at = next(i for i, s in enumerate(steps) if "MandalaThread@" in s.get("uses", ""))
    doctor, before = steps[at], steps[at - 1]
    assert doctor["if"] == f"failure() && steps.{before['id']}.outcome == 'failure'"
    assert doctor["continue-on-error"] is True
    assert doctor["with"]["target"] == name
    assert set(doctor["with"]) <= set(ACTION["inputs"])


# ------------------------------------------------------------------- real runs

def test_explains_a_failed_run_and_leaves_the_project_alone(ws, act):
    tt_run(ws)
    before = files(ws)
    r = act()
    healthy(r)
    assert files(ws) == before
    assert r.outputs["status"] == "aborted" and r.outputs["verdict"] == "incomplete"
    assert "GPL-0301" in r.outputs["headline"] and "tile" in r.outputs["first-fix"]
    assert r.commands[0].startswith("::error title=LibreLane doctor::")
    assert "GPL\\-0301" in r.summary or "GPL-0301" in r.summary
    assert r.json["target"] == "tinytapeout" and r.json["preflight"]["ok"]
    assert "preflight" not in r.summary


@pytest.mark.parametrize("name,status,command", [
    ("clean", "passed", "::notice "), ("setup_deferred", "failed_checks", "::error "),
    ("legalization_abort", "aborted", "::error ")])
def test_outcomes(ws, act, name, status, command):
    unpack(name, ws / "librelane" / "runs" / "RUN_1")
    r = act()
    healthy(r)
    assert r.outputs["status"] == status and r.commands[0].startswith(command)
    assert ("probably not the reason" in r.summary) == (name == "clean")


def test_takes_the_newest_run_also_if_it_is_empty(ws, act):
    old = unpack("clean", ws / "runs" / "RUN_1")
    for p in (old / "flow.log", old / "resolved.json", old):
        os.utime(p, (1, 1))
    new = unpack("placement_abort", ws / "runs" / "RUN_0")
    assert act().outputs["status"] == "aborted"
    assert act(run_dir="runs").outputs["status"] == "aborted"
    assert act(run_dir="runs/RUN_1").outputs["status"] == "passed"
    shutil.rmtree(new)
    new.mkdir()
    assert act().outputs["status"] == "not_started"


def test_final_views_in_the_project_root_are_not_a_run(ws, act):
    # wafer.space: make librelane --save-views-to final
    unpack("clean", ws / "x")
    shutil.move(ws / "x" / "final", ws / "final")
    shutil.rmtree(ws / "x")
    assert act().outputs["status"] == "not_a_run"


def test_repo_input_and_run_dir_outside_the_workspace(ws, act, tmp_path):
    unpack("placement_abort", ws / "chip" / "runs" / "a")
    assert act(repo="chip").outputs["status"] == "aborted"
    unpack("clean", tmp_path / "elsewhere" / "runs" / "b")
    assert act(run_dir=str(tmp_path / "elsewhere/runs/b")).outputs["status"] == "passed"


# --------------------------------------------------------------- no run at all

def test_no_run_leads_with_the_preflight_errors(ws, act):
    from test_preflight import project
    project(ws, title="", author="")
    r = act()
    healthy(r)
    assert r.outputs["status"] == "not_started"
    assert r.outputs["headline"] == ("The Tiny Tapeout preflight check failed: Project title "
                                     "cannot be empty (info.yaml:3), and 1 more error.")
    assert r.commands[0].startswith("::error file=info.yaml,line=3,title=LibreLane doctor::"
                                    "The Tiny Tapeout preflight check failed")
    assert "Project author cannot be empty" in r.summary
    assert [p["line"] for p in r.json["preflight"]["problems"]][:2] == [3, 4]


def test_empty_run_directory_with_a_sound_project(ws, act):
    from test_preflight import project
    project(ws)
    (ws / "runs" / "wokwi").mkdir(parents=True)
    r = act(target="tinytapeout", run_dir="runs/wokwi")
    healthy(r)
    assert r.outputs["status"] == "not_started"
    assert "job log" in r.summary and "no errors" in r.summary.lower()


def test_a_run_from_an_earlier_job_does_not_hide_preflight_errors(ws, act):
    tt_run(ws)
    info = ws / "info.yaml"
    info.write_text(info.read_text().replace('author: "A"', 'author: ""'))
    r = act()
    assert "GPL-0301" in r.outputs["headline"]
    assert "Project author cannot be empty" in r.summary and "earlier job" in r.summary


def test_a_passing_run_does_not_hide_preflight_errors(ws, act):
    # An old runs/ in the checkout: "signoff is clean" would be the wrong answer.
    tt_run(ws, "clean")
    assert act().commands[0].startswith("::notice ")
    info = ws / "info.yaml"
    info.write_text(info.read_text().replace('author: "A"', 'author: ""'))
    r = act()
    healthy(r)
    assert r.outputs["status"] == "passed"
    assert "Project author cannot be empty" in r.outputs["headline"]
    assert r.outputs["first-fix"] == "Write your name between the quotes."
    assert r.commands[0].startswith("::error file=info.yaml,line=4,")
    assert "earlier job" in r.summary and "✅" not in r.summary
    # Hardened some other way: the rules of the Tiny Tapeout action say less than the run.
    (ws / "runs" / "wokwi").rename(ws / "runs" / "RUN_1")
    r = act()
    healthy(r)
    assert r.commands[0].startswith("::notice ") and "earlier job" not in r.summary
    assert "Project author cannot be empty" in r.summary


def test_a_run_with_another_config_is_not_this_jobs_run(ws, act):
    """LibreLane makes no run directory when it rejects the config."""
    run = tt_run(ws, "clean")
    os.utime(run / "resolved.json", (1.7e9, 1.7e9))
    r = act()  # only the file times differ, as after a checkout
    healthy(r)
    assert r.commands[0].startswith("::notice ") and "no new run" not in r.summary
    config = ws / "src" / "config.json"
    config.write_text(re.sub(r'("CLOCK_PERIOD": )[\d.]+', r"\g<1>3", config.read_text()))
    r = act()
    healthy(r)
    assert r.outputs["headline"] == ("LibreLane probably made no new run: the newest one had "
                                     "another config (CLOCK_PERIOD).")
    assert "It says: The flow finished" in r.summary and "✅" not in r.summary
    assert not r.commands[0].startswith("::notice ")


def test_a_linked_step_directory_does_not_hide_the_diagnosis(ws, act, tmp_path):
    run = tt_run(ws, "setup_deferred")
    sta = next(run.glob("*-openroad-stapostpnr"))
    sta.rename(tmp_path / "outside")
    sta.symlink_to(tmp_path / "outside")
    r = act()
    healthy(r)
    assert "setup violation" in r.outputs["headline"]


@pytest.mark.parametrize("inputs", [
    {}, {"run_dir": "nope"}, {"repo": "nope"}, {"target": "nonsense"},
    {"target": "tinytapeout"}, {"target": "wafer-space"}, {"preflight": "false"}])
def test_nothing_there(ws, act, inputs):
    r = act(**inputs)
    assert r.code == 0 and "Traceback" not in r.stderr
    assert r.outputs["status"] in ("not_a_run", "not_started") and r.summary


def test_inputs_are_not_run_by_the_shell(ws, act, tmp_path):
    bad = f'$(touch {tmp_path}/pwned); `touch {tmp_path}/pwned` "\'\n::error::x'
    r = act(run_dir=bad, target=bad, repo=bad, preflight=bad)
    assert r.code == 0 and not (tmp_path / "pwned").exists()
    assert not any(c.startswith("::error::") for c in r.commands)


# --------------------------------------------------------------- hostile content

EVIL = [
    "::set-output name=x::y", "::stop-commands::abc", "::error::fake", "##[error]fake",
    "[ERROR GPL-9999] ::error::fake `code` ```` <img src=x onerror=alert(1)> </details> @all",
    "[ERROR GPL-9998] a\r::error::fake\x1b[2J\u2028::error::fake", "```", "%0A::error::fake"]


def test_log_text_cannot_issue_commands_or_markup(ws, act):
    run = tt_run(ws)
    log = max(run.rglob("*.log"), key=lambda p: p.stat().st_mtime_ns if
              "globalplacement" in p.name else 0)
    log.write_text("\n".join(EVIL))
    (run / "error.log").write_text("\n".join(EVIL))
    r = act()
    healthy(r)
    outside_code = re.sub(r"`[^`\n]*`", "", r.summary)
    assert "<img" not in outside_code.replace("\\<img", "")
    assert "@all" not in outside_code
    assert "\x1b" not in r.stdout + r.summary
    assert "\n" not in r.outputs["headline"]


def test_huge_and_binary_logs(ws, act):
    run = tt_run(ws)
    for log in run.rglob("*.log"):
        log.write_bytes(b"\xff\xfe\x00 [ERROR GPL-1] x\n" + b"A" * 5_000_000 + b"\n")
    (run / "error.log").write_bytes(b"[GPL-1234] " + b"<b>" * 1_700_000)
    healthy(act())


def test_a_broken_core_is_one_line_and_exit_zero(ws, act):
    run = tt_run(ws)
    (run / "resolved.json").write_text("[" * 200_000)  # RecursionError on some versions
    for s in run.glob("*-*"):
        if (s / "state_out.json").exists():
            (s / "state_out.json").write_text('{"metrics": 3}')
    r = act()
    assert r.code == 0 and "Traceback" not in r.stderr and len(r.commands) == 1
    if r.outputs["status"] == "error":
        assert "The doctor itself failed" in r.commands[0] and "failed" in r.summary


def test_links_out_of_the_project_are_not_read(ws, act, tmp_path):
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "s.log").write_text("[ERROR GPL-0001] TOPSECRET\n")
    (secret / "state_out.json").write_text('{"metrics": {"TOPSECRET": 1}}')
    run = tt_run(ws)
    (run / "error.log").unlink()
    (run / "error.log").symlink_to(secret / "s.log")
    for log in list(run.glob("*-*/*.log")):
        log.unlink()
        log.symlink_to(secret / "s.log")
    (run / "99-evil-step").symlink_to(secret)
    (ws / "src" / "project.v").unlink()
    (ws / "src" / "project.v").symlink_to(secret / "s.log")
    r = act()
    healthy(r)
    seen = r.stdout + r.summary + json.dumps(r.outputs) + json.dumps(r.json)
    assert "TOPSECRET" not in seen and "not read: a link" in r.summary


def leaks(r: Result) -> bool:
    healthy(r)
    return "TOPSECRET" in r.stdout + r.summary + json.dumps(r.outputs) + json.dumps(r.json)


def link_logs(run: Path, target: Path) -> None:
    for log in list(run.glob("*-*/*.log")):
        log.unlink()
        log.symlink_to(target)


def test_only_the_project_is_read_not_its_neighbours(ws, act):
    (ws / "private").mkdir()
    (ws / "private" / "s.log").write_text("[ERROR GPL-0001] TOPSECRET\n")
    run = unpack("placement_abort", ws / "pr" / "runs" / "a")
    link_logs(run, ws / "private" / "s.log")
    assert not leaks(act(repo="pr"))


def test_the_git_directory_is_not_read(ws, act):
    run = tt_run(ws)
    (ws / ".git").mkdir()
    (ws / ".git" / "config").write_text("[ERROR GPL-0001] TOPSECRET\n")
    link_logs(run, ws / ".git" / "config")
    assert not leaks(act())


def test_a_project_that_is_a_link_out_is_not_read(ws, act, tmp_path):
    run = unpack("placement_abort", tmp_path / "other" / "runs" / "a")
    for log in run.glob("*-*/*.log"):
        log.write_text("[ERROR GPL-0001] TOPSECRET\n")
    (ws / "pr").mkdir()
    (ws / "pr" / "chip").symlink_to(tmp_path / "other")
    assert not leaks(act(repo="pr/chip"))


@pytest.mark.parametrize("inside", [False, True])
def test_the_project_around_a_run_elsewhere_is_confined(ws, act, tmp_path, inside):
    art = (ws if inside else tmp_path) / "art"
    unpack("placement_abort", art / "runs" / "a")
    (tmp_path / "secret").write_text("A: 1\nTOPSECRET: 2\n")
    (art / "config.yaml").symlink_to(tmp_path / "secret")
    (ws / "pr").mkdir()
    assert not leaks(act(repo="pr", run_dir=str(art / "runs" / "a")))


def test_a_named_run_may_be_a_link(ws, act, tmp_path):
    unpack("placement_abort", tmp_path / "store" / "x")
    (tmp_path / "art" / "runs").mkdir(parents=True)
    (tmp_path / "art" / "runs" / "latest").symlink_to(tmp_path / "store" / "x")
    assert act(run_dir=str(tmp_path / "art/runs/latest")).outputs["status"] == "aborted"


def test_a_run_that_is_itself_a_link_out(ws, act, tmp_path):
    unpack("placement_abort", tmp_path / "other" / "runs" / "wokwi")
    (ws / "runs").symlink_to(tmp_path / "other" / "runs")
    r = act()
    healthy(r)
    assert "GPL" not in r.stdout + r.summary
    assert "GPL" not in act(run_dir="runs/wokwi").summary


def test_a_pipe_does_not_block(ws, act):
    run = tt_run(ws)
    (run / "error.log").unlink()
    os.mkfifo(run / "error.log")
    healthy(act(timeout=20))


def test_very_deep_and_dangling_directories(ws, act):
    run = tt_run(ws)
    here = os.getcwd()
    try:
        os.chdir(next(run.glob("*-openroad-globalplacement*")))
        for _ in range(1500):  # deeper than Python's recursion limit and than PATH_MAX
            os.mkdir("01-x")
            os.chdir("01-x")
            Path("state_in.json").write_text("{}")
    finally:
        os.chdir(here)
    r = act()
    assert r.code == 0 and "Traceback" not in r.stderr and len(r.commands) == 1
    subprocess.run(["rm", "-rf", str(run)], check=True)
    healthy(act())


def test_no_runner_files_and_unwritable_files(ws, act):
    tt_run(ws)
    r = act(env={"GITHUB_STEP_SUMMARY": "/nonexistent/x", "RUNNER_TEMP": "/nonexistent"})
    assert r.code == 0 and r.outputs["status"] == "aborted" and r.outputs["json"] == ""
    r = act(env={"GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""})
    assert r.code == 0 and "GPL-0301" in r.stdout


def test_missing_python_does_not_fail_the_step(ws, tmp_path):
    (tmp_path / "runner" / "bin").mkdir(parents=True)
    fake = tmp_path / "runner" / "bin" / "python3"
    fake.write_text("#!/bin/sh\nexit 127\n")
    fake.chmod(0o755)
    r = run_action(ws, tmp_path / "runner")
    assert r.code == 0 and "could not run" in r.stdout


def test_only_the_standard_library_is_loaded(ws):
    code = ("import sys, runpy; sys.argv=['doctor.py']\n"
            "try: runpy.run_path(%r, run_name='__main__')\n"
            "except SystemExit: pass\n"
            "bad=[n for n in sys.modules if n.split('.')[0] not in sys.stdlib_module_names"
            " and n.split('.')[0] not in ('mandalathread', '__main__')]\n"
            "print('BAD', bad)") % str(ROOT / "ci" / "doctor.py")
    tt_run(ws)
    p = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code], cwd=ws,
                       env={"GITHUB_WORKSPACE": str(ws), "RUNNER_TEMP": str(ws.parent)},
                       capture_output=True, text=True, timeout=60)
    assert "BAD []" in p.stdout and "GPL-0301" in p.stdout


def test_time_limit(tmp_path):
    out = tmp_path / "out"
    code = ("import runpy, sys, time; d = runpy.run_path(%r); g = d['main'].__globals__\n"
            "g.update(TIME_LIMIT_S=1, examine=lambda *a: time.sleep(30)); sys.exit(g['main']())"
            ) % str(ROOT / "ci" / "doctor.py")
    p = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code], cwd=tmp_path,
                       env={"GITHUB_OUTPUT": str(out)}, capture_output=True, text=True,
                       timeout=20)
    assert p.returncode == 0 and "took longer than 1 s" in p.stdout
    assert p.stdout.count("\n") == 1 and "error" in out.read_text()


def test_cap_markdown_closes_what_it_cuts():
    sys.path.insert(0, str(ROOT / "ci"))
    try:
        from doctor import cap_markdown
    finally:
        sys.path.pop(0)
    text = "a\n<details><summary>x</summary>\n\n````\n" + "line\n```\n" * 1000
    out = cap_markdown(text, 500)
    assert len(out) < 700 and "\n````\n" in out[-120:] and "</details>" in out
    assert cap_markdown("short") == "short"
    assert len(cap_markdown("é" * 10_000, 501).encode()) < 700


@pytest.mark.parametrize("line, says, fix", [
    ("RUN_CTS: yes", "RUN_CTS must be true or false, not yes", "Write RUN_CTS: true."),
    ("SYNTH_STRATERGY: 1", "A possible reason: SYNTH_STRATERGY", "Did you mean SYNTH_STRATEGY?")])
def test_no_run_of_a_plain_librelane_project(ws, act, line, says, fix):
    (ws / "a.v").write_text("module a; endmodule\n")
    (ws / "config.yaml").write_text(f"DESIGN_NAME: a\nVERILOG_FILES: [dir::a.v]\n{line}\n")
    r = act()
    assert says in r.outputs["headline"] and fix in r.outputs["first-fix"]
    assert fix.split()[-1].rstrip("?") in r.summary


def test_a_wrong_clock_is_shown_next_to_a_run_that_passed(ws, act):
    run = tt_run(ws, "clean")
    info = ws / "info.yaml"
    text = info.read_text()
    assert "clock_hz:" in text
    info.write_text(re.sub(r"clock_hz:\s*\d+", "clock_hz: 100000000", text))
    r = act()
    healthy(r)
    assert run.is_dir() and r.outputs["status"] == "passed"
    said = "info.yaml asks for 100 MHz"
    assert said in r.summary and said in r.stdout
    assert said in r.commands[0] and r.commands[0].startswith("::warning ")
