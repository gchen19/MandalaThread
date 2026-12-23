#!/usr/bin/env python3
"""Check that a version is ready to release, and print its section of the changelog.

    python3 ci/release_notes.py          the version in the code; a development version
                                         or a pre-release prints what is unreleased so far
    python3 ci/release_notes.py v0.3.0   the same, and the tag must match the code

``.github/workflows/release.yml`` runs it. Standard library only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def code_version(root: Path = ROOT) -> str:
    text = (root / "src" / "mandalathread" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__ = "([^"]+)"$', text, re.M)
    if not m:
        raise SystemExit("No __version__ line in src/mandalathread/__init__.py.")
    return m[1]


def section(changelog: str, heading: str) -> str:
    """The text under ``## <heading>``, or under ``## <heading> — <date>``."""
    m = re.search(rf"^## {re.escape(heading)}(?: — \d{{4}}-\d\d-\d\d)?[ \t]*\n(.*?)(?=^## |\Z)",
                  changelog, re.M | re.S)
    return m[1].strip() if m else ""


def notes(tag: str = "", root: Path = ROOT) -> str:
    version = code_version(root)
    if tag and tag != f"v{version}":
        raise SystemExit(f"The tag is {tag}, but the code says {version}.")
    released = re.fullmatch(r"\d+\.\d+\.\d+", version) is not None
    if tag and not released and not re.fullmatch(r"\d+\.\d+\.\d+(?:a|b|rc)\d+", version):
        raise SystemExit(f"{version} is not a release version.")
    heading = version if released else "Unreleased"
    text = section((root / "CHANGELOG.md").read_text(encoding="utf-8"), heading)
    if released and not text:
        raise SystemExit(f"CHANGELOG.md has no text under '## {version} — <date>'.")
    return text


if __name__ == "__main__":
    print(notes(*sys.argv[1:2]))
