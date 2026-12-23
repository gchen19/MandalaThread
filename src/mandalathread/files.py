"""Writing files next to data that may come from a stranger."""

from __future__ import annotations

import os
import secrets
from pathlib import Path


def replace_file(path: str | Path, data: str | bytes) -> Path:
    """Write ``path`` in one step. If it is a link, the link is replaced: its target,
    which can be any file of the user, stays as it is."""
    path = Path(path)
    tmp = path.with_name(f".{secrets.token_hex(8)}.tmp")
    try:
        with open(tmp, "xb") as f:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path
