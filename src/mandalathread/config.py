"""Config-as-data (spec §3 point 3, §4).

The iterate loop must change one flow parameter and re-run *programmatically* —
no hand-edited config files in the loop. So flow config is always handled as a
plain ``dict``: loaded from JSON/YAML, mutated by returning a **new** dict
(never in place), diffed for the run history, and written back only when a run
actually needs a file on disk.

LibreLane accepts Tcl, JSON, or YAML config. We read/write JSON and YAML here;
Tcl (legacy OpenLane) is intentionally not authored by the loop.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

try:  # YAML is a declared dependency, but degrade gracefully if missing.
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]


def load_config(path: str | Path) -> dict[str, Any]:
    """Load a LibreLane config file (``.json`` / ``.yaml`` / ``.yml``)."""
    path = Path(path)
    if path.suffix == ".json":
        return json.loads(path.read_text())
    if path.suffix in (".yaml", ".yml"):
        if yaml is None:  # pragma: no cover
            raise RuntimeError(
                f"{path} is YAML but PyYAML is not installed (pip install pyyaml)"
            )
        return yaml.safe_load(path.read_text())
    raise ValueError(f"Unsupported config format: {path.suffix} ({path})")


def mutate_config(config: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Return a **new** config with ``changes`` applied (pure; input untouched).

    A value of ``None`` in ``changes`` removes the key, so a recipe can both set
    and unset variables.
    """
    new = copy.deepcopy(config)
    for key, value in changes.items():
        if value is None:
            new.pop(key, None)
        else:
            new[key] = value
    return new


def diff_config(old: dict[str, Any], new: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Structured diff for the run history: added / removed / changed keys."""
    added = {k: new[k] for k in new.keys() - old.keys()}
    removed = {k: old[k] for k in old.keys() - new.keys()}
    changed = {
        k: {"from": old[k], "to": new[k]}
        for k in old.keys() & new.keys()
        if old[k] != new[k]
    }
    return {"added": added, "removed": removed, "changed": changed}


def write_config(config: dict[str, Any], path: str | Path) -> Path:
    """Write a config dict to disk (format inferred from suffix). Returns path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(json.dumps(config, indent=2, sort_keys=True))
    elif path.suffix in (".yaml", ".yml"):
        if yaml is None:  # pragma: no cover
            raise RuntimeError("PyYAML is not installed (pip install pyyaml)")
        path.write_text(yaml.safe_dump(config, sort_keys=True))
    else:
        raise ValueError(f"Unsupported config format: {path.suffix}")
    return path
