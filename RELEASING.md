# Releasing MandalaThread

This document defines how MandalaThread is versioned and released so that any tagged
release can be rebuilt and audited exactly. Releases are a maintainer
responsibility (see [`GOVERNANCE.md`](GOVERNANCE.md)).

## Versioning

- MandalaThread follows [Semantic Versioning](https://semver.org/). It is currently
  **pre-1.0**; while pre-1.0, minor/patch boundaries are best-effort and
  the public API may change.
- The single source of truth for the version is `__version__` in
  [`src/mandalathread/__init__.py`](src/mandalathread/__init__.py). A git tag `vX.Y.Z` must match it.

## Reproducibility: what gets pinned

MandalaThread is a thin Python harness, but a *result* depends on the whole flow.
A reproducible release pins three layers:

1. **The harness** — pure-Python, pinned by the git tag and its
   version. Runtime deps are intentionally minimal (`pyyaml`).
2. **The toolchain** — LibreLane and all engines (Yosys, OpenROAD, Magic, KLayout,
   Netgen) are pinned via **nix-eda** (LibreLane `3.0.4` on this machine; see
   `docs/m0-setup.md`). The harness never builds or vendors these.
3. **The PDK** — installed and pinned via **ciel** (SKY130A); never hand-installed.
   (See decisions D-002, D-006.)

A release note should record the exact LibreLane version and PDK
version/commit used for any silicon-relevant artifacts, so the run can be
reproduced. The harness already captures these in each run's typed provenance
(`librelane_version`, `pdk`) — quote them in the release notes.

## Release checklist

1. Ensure `main` is green: `.venv/bin/pytest -q` (the full harness suite).
2. Update [`CHANGELOG.md`](CHANGELOG.md): move `[Unreleased]` entries under a new
   `[X.Y.Z] — YYYY-MM-DD` heading; update the compare/tag links at the bottom.
3. Set `__version__` in `src/mandalathread/__init__.py`.
4. Record any toolchain/PDK version changes since the last release (and confirm the
   nix-eda / ciel pins).
5. Commit (`-s` for DCO sign-off), then tag: `git tag -a vX.Y.Z -m "vX.Y.Z"`.
6. Push the branch and the tag: `git push && git push --tags`.
7. Create the GitHub release from the tag, pasting the changelog section.
8. (Optional, once published to PyPI) build and upload:
   `python -m build && twine upload dist/*`.

## Before the first public release

- Make the repository public. Until then nobody else can `pip install` it or use the action.
- Push the tags `v0.1.0` and `v0.2.0`, or remove the links to them from the changelog.
- Try the action in a Tiny Tapeout project that fails, and put its commit in the examples.

## What is *not* part of a MandalaThread release

The underlying engines, LibreLane, Tiny Tapeout tooling, and the PDKs are not
redistributed by MandalaThread (see `NOTICE`); they are pinned dependencies installed
separately. Their versions are referenced, not bundled.
