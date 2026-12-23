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
   Netgen) are pinned via **nix-eda** (LibreLane `3.0.4`; see
   `docs/m0-setup.md`). The harness never builds or vendors these.
3. **The PDK** — installed and pinned via **ciel** (SKY130A); never hand-installed.
   (See decisions D-002, D-006.)

A release note should record the exact LibreLane version and PDK
version/commit used for any silicon-relevant artifacts, so the run can be
reproduced. The harness already captures these in each run's typed provenance
(`librelane_version`, `pdk`) — quote them in the release notes.

## Release checklist

1. On a branch, move the `Unreleased` entries of [`CHANGELOG.md`](CHANGELOG.md) under a new
   heading `## X.Y.Z — YYYY-MM-DD`, and set `__version__` in `src/mandalathread/__init__.py`.
2. Record any toolchain or PDK version change since the last release, and confirm the
   nix-eda and ciel pins.
3. Merge it through a pull request. The `release` workflow builds and tries the package there
   and shows the release notes in its summary, but publishes nothing.
4. Tag the merged commit:
   `git switch main && git pull && git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin vX.Y.Z`.
5. The tag starts [`release.yml`](.github/workflows/release.yml): all tests, the build, PyPI, then
   the GitHub release with both files. If a job fails for a
   temporary reason, such as a network error, run it again.
6. On a branch, set `__version__` to the next `X.Y.Z.dev0` and add an empty `## Unreleased`.

For a **pre-release** use a version such as `X.Y.Za1` or `X.Y.Zrc1` and leave the changelog as it
is: the release shows the `Unreleased` entries. `pip install` skips it once there is a full release.

A pushed `v*` tag cannot be moved or deleted, and PyPI never accepts the same version twice. A
mistake is fixed by the next version.

PyPI accepts the upload because its *trusted publisher* for `mandalathread` names this repository,
the workflow `release.yml` and the environment `pypi`. There is no password or token.

## Before the first release

- In the README, change the install command to `pip install "mandalathread[mcp]"`.
- Try the action in a Tiny Tapeout project that fails, and put its commit in the examples.

## What is *not* part of a MandalaThread release

The underlying engines, LibreLane, Tiny Tapeout tooling, and the PDKs are not
redistributed by MandalaThread, apart from the few files that `NOTICE` lists; they are
pinned dependencies installed
separately. Their versions are referenced, not bundled.
