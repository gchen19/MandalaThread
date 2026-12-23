"""ci/release_notes.py, which decides whether a tag may be released."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from mandalathread import __version__

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "ci" / "release_notes.py")
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)


@pytest.fixture
def repo(tmp_path):
    def make(version, changelog):
        (tmp_path / "src" / "mandalathread").mkdir(parents=True)
        (tmp_path / "src/mandalathread/__init__.py").write_text(f'__version__ = "{version}"\n')
        (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
        return tmp_path
    return make


LOG = ("# Changelog\n\n## Unreleased\n\n- next\n\n## 1.2.0 — 2027-01-02\n\n### Fixed\n- it\n\n"
       "## 1.1.0 — 2027-01-01\n\n- old\n")


def test_a_release_gets_its_own_section(repo):
    assert rn.notes("v1.2.0", repo("1.2.0", LOG)) == "### Fixed\n- it"


def test_a_pre_release_shows_what_is_unreleased(repo):
    assert rn.notes("v1.3.0a1", repo("1.3.0a1", LOG)) == "- next"


def test_a_development_version_shows_what_is_unreleased(repo):
    assert rn.notes("", repo("1.3.0.dev0", LOG)) == "- next"


@pytest.mark.parametrize("version, tag, says", [
    ("1.2.0", "v1.1.0", "the code says 1.2.0"),
    ("1.3.0.dev0", "v1.3.0.dev0", "not a release version"),
    ("1.3.0", "v1.3.0", "no text under"),
    ("1.3.0", "", "no text under"),
    ("1.2", "v1.2", "not a release version"),
])
def test_what_is_not_ready_is_refused(repo, version, tag, says):
    with pytest.raises(SystemExit, match=says):
        rn.notes(tag, repo(version, LOG))


def test_this_repository():
    assert rn.code_version() == __version__
    rn.notes()  # raises if the version is a release without a section


def test_the_readme_also_works_on_pypi():
    """PyPI shows the README without the repository around it."""
    import re

    text = (ROOT / "README.md").read_text(encoding="utf-8")
    links = re.findall(r'\]\(([^)\s]+)|(?:src|srcset|href)="([^"]+)"', text)
    relative = [a or b for a, b in links if not (a or b).startswith(("https://", "#"))]
    assert relative == []
    ours = [a or b for a, b in links if "MandalaThread/" in (a or b)]
    for link in ours:
        m = re.search(r"MandalaThread/(?:blob/)?main/([^#]+)", link)
        assert not m or (ROOT / m[1]).is_file(), link
    assert len(ours) >= 10
