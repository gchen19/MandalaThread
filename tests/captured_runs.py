"""Real LibreLane 3.0.4 run directories, trimmed and packed one JSON per run.

We hardened a 4-tap dot product on sky130A four ways, once per kind of outcome:

* ``clean``              161 x 225.76 um die, everything passes
* ``placement_abort``    161 x 111.52 um (a Tiny Tapeout 1x1): GPL-0301 at 129.7 %
* ``legalization_abort`` 161 x 155 um: DPL-0036 after global placement
* ``setup_deferred``     8 ns clock: runs to the end, then fails setup

Each JSON maps a relative path to file content. Step logs keep their message lines
and their end; ``state_*.json`` of earlier steps are emptied; nothing is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

RUNS = Path(__file__).resolve().parent / "fixtures" / "runs"


def unpack(name: str, dest: Path) -> Path:
    """Write captured run ``name`` to ``dest`` and return it."""
    for rel, text in json.loads((RUNS / f"{name}.json").read_text()).items():
        p = Path(dest) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return Path(dest)


def edit_json(path: Path, **changes: Any) -> None:
    d = json.loads(path.read_text())
    d.update(changes)
    path.write_text(json.dumps({k: v for k, v in d.items() if v is not None}))


def edit_metrics(run: Path, **changes: Any) -> None:
    edit_json(run / "final" / "metrics.json", **changes)


def unfinish(run: Path, step_suffix: str) -> Path:
    """Make a finished step look like it raised: LibreLane then writes no
    ``state_out.json`` for it, deferred or not."""
    step = next(p for p in run.iterdir() if p.name.endswith(step_suffix))
    (step / "state_out.json").unlink()
    return step


def tinytapeout(run: Path, repo: Path, tiles: str = "1x1", clock_hz: int = 50_000_000,
                config: Optional[str] = None) -> Path:
    """Give a captured run the surroundings of a Tiny Tapeout repository."""
    edit_json(run / "resolved.json", DESIGN_NAME="tt_um_x",
              FP_DEF_TEMPLATE=f"/w/tt/tech/sky130A/def/tt_block_{tiles}_pg.def")
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "info.yaml").write_text(
        "project:\n"
        f"  clock_hz:     {clock_hz}  # Hz\n"
        f'  tiles: "{tiles}"          # Valid values: 1x1, 1x2, 2x2\n'
        '  top_module:  "tt_um_x"\nyaml_version: 6\n')
    (repo / "src" / "config.json").write_text(config or (
        '{\n  "//": "first comment",\n  "PL_TARGET_DENSITY_PCT": 60,\n'
        '  "//": "second comment",\n  "CLOCK_PERIOD": 8\n}\n'))
    return run
