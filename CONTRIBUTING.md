# Contributing to MandalaThread

Thanks for your interest in MandalaThread, the run doctor for LibreLane. This guide covers how to set up, the
contribution workflow, and the licence of what you contribute.

MandalaThread is part of the **Hephaestus** ecosystem (alongside SilkRoute and
AnkusDrive) and follows the same lightweight, ADR-driven process.

## Ground rules

- **Do not reinvent the engines.** MandalaThread's value is *judgment and
  interpretation* on top of the flow, not re-implementing Yosys/OpenROAD/Magic.
  Prefer structured data (LibreLane metrics JSON, cocotb JUnit) to log text. The
  doctor reads logs only for what no structured file holds: the error message.
- **Do not duplicate a neighbour.** An OpenROAD console, waveforms and layout
  viewing belong to other tools; see "Use it alongside" in the README.
- **Fix rules are honest.** A rule matches an exact error code, proposes only what
  can act on the target, states its evidence level, and never proposes switching a
  check off. See "Adding a rule" in [`docs/architecture.md`](docs/architecture.md).
- **Do not commit other people's run data.** Test fixtures are captures of our own
  runs, because the licence of a public CI artifact is usually unknown.
- **Decisions are recorded.** Anything architectural or version/date-sensitive
  goes in `docs/decisions.md` as an ADR (D-NNN). Re-verify date- or
  version-sensitive claims at build time.

## Development setup

The Python harness is pure-Python with no EDA dependencies, so you can develop
and test most of it without the toolchain installed:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,mcp]"
.venv/bin/pytest -q                        # the test suite
.venv/bin/ruff check src ci tests          # CI runs this first
```

To exercise the live flow / iterate loop you also need the LibreLane toolchain
(LibreLane 3.0.4 via nix-eda + SKY130A via ciel) — see `docs/m0-setup.md`. Then:

```bash
.venv/bin/mandalathread harden  <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
.venv/bin/mandalathread iterate <design>/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
```

## Contribution workflow

1. **Open an issue first** for anything non-trivial, so the approach can be
   agreed before you invest in a PR.
2. **Branch** off `main`. Keep PRs focused — one logical change per PR.
3. **Add tests.** New behavior needs unit tests; we test against *real*
   LibreLane artifacts where possible (see `tests/` — e.g. ingest is verified
   against a real `metrics.json`). The full suite must stay green.
4. **Match the surrounding style.** Type hints, terse docstrings that cite the
   spec section, and the existing module conventions.
5. **Open the PR.** CI (`.github/workflows/ci.yml`) runs `ruff`, the tests on three Python versions and the
   GitHub action itself. For a pull request from outside the project it starts after a
   maintainer approves the run.
6. **Merging.** `main` takes changes only through a pull request whose required checks pass
   and whose review threads are resolved. A maintainer merges it.

## Reporting security issues

Do **not** open a public issue for vulnerabilities — see [`SECURITY.md`](SECURITY.md).

## Code of Conduct

Participation is governed by [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).

## License

By contributing you agree that your contribution is licensed under Apache-2.0, per section 5
of [`LICENSE`](LICENSE). There is no CLA and no DCO sign-off. The name and logo are separate
from the code licence: see [`TRADEMARKS.md`](TRADEMARKS.md) if you plan to fork and rename.
