"""A stand-in for the ``librelane`` command, for tests of background jobs.

``FAKE_MODE`` in the environment picks what it does: ``replay:<captured run>``,
``slow`` (hangs in its second step, with a child process in a session of its own),
``hang`` (the same without the child), ``lies`` (a clean run, but exit status 3) or
``norun`` (dies before it creates a run directory).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def install(bin_dir: Path) -> None:
    """Put a ``librelane`` that runs this file into ``bin_dir``."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / "librelane"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" "$@"\n')
    exe.chmod(0o755)


def main(argv: list[str]) -> int:
    config = Path(argv[0])
    run = config.parent / "runs" / argv[argv.index("--run-tag") + 1]
    mode, _, arg = os.environ["FAKE_MODE"].partition(":")
    print("PYTHONPATH:", os.environ.get("PYTHONPATH"))
    if mode == "norun":
        print("error: attribute 'librelane' missing", file=sys.stderr)
        return 1
    if mode == "replay":
        from captured_runs import unpack

        unpack(arg, run)
        return 0 if arg == "clean" else 2
    if mode == "lies":
        from captured_runs import unpack

        unpack("clean", run)
        return 3
    for i, name in enumerate(("yosys-synthesis", "openroad-detailedrouting"), 1):
        step = run / f"{i:02d}-{name}"
        step.mkdir(parents=True)
        (step / "state_in.json").write_text("{}")
        (step / "config.json").write_text(json.dumps({"meta": {"step": name}}))
        if i == 1:
            (step / "state_out.json").write_text("{}")
    if mode == "slow":
        child = subprocess.Popen(["sleep", "300"], start_new_session=True)
        (run / "child.pid").write_text(str(child.pid))
    time.sleep(300)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
