# Contributing to MandalaThread

Thanks for your interest in MandalaThread — an agent/MCP harness over the open
digital ASIC flow (LibreLane / OpenROAD). This guide covers how to set up, the
contribution workflow, and the legal sign-off we require.

MandalaThread is part of the **Hephaestus** ecosystem (alongside SilkRoute and
DriftPin) and follows the same lightweight, ADR-driven process.

## Ground rules

- **Do not reinvent the engines.** MandalaThread's value is *judgment and
  interpretation* on top of the flow, not re-implementing Yosys/OpenROAD/Magic.
  If a change starts shelling out to a tool and regex-parsing stdout, stop —
  there is almost certainly a structured surface (LibreLane metrics JSON,
  OpenROAD METRICS 2.1, cocotb JUnit) to use instead. See `mandalathread-spec.md` §1.
- **Recipes stay conservative and auditable.** New entries in the
  `mandalathread.patterns` fix-recipe table must pair a typed detector with a
  config-mutation proposer, cite the real LibreLane variables they touch, and
  default to `auto=False` (escalate to judgment) when the fix is a PPA tradeoff.
- **Decisions are recorded.** Anything architectural or version/date-sensitive
  goes in `docs/decisions.md` as an ADR (D-NNN). Re-verify date- or
  version-sensitive claims at build time.

## Development setup

The Python harness is pure-Python with no EDA dependencies, so you can develop
and test most of it without the toolchain installed:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,mcp]"
.venv/bin/pytest -q          # the harness test suite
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
5. **Sign off your commits** (see below) and open the PR. CI
   (`.github/workflows/ci.yml`) runs `pytest` on every push/PR.

## Developer Certificate of Origin (DCO) — required on every commit

Every commit must carry a `Signed-off-by` line certifying you have the right to
submit it under the project license, per the
[Developer Certificate of Origin 1.1](https://developercertificate.org/). Add it
automatically with:

```bash
git commit -s -m "your message"
```

which appends:

```
Signed-off-by: Your Name <your.email@example.com>
```

## Contributor License Agreement (CLA) — required before merge

In addition to the per-commit DCO, MandalaThread requires a one-time **Contributor
License Agreement** before your first contribution is merged, so the project can
relicense/defend the aggregate work if needed. See [`CLA.md`](CLA.md) for the
agreement text and how to sign. For most individual contributors this is a quick,
one-time step; corporate contributors should use the entity section of `CLA.md`.

## Reporting security issues

Do **not** open a public issue for vulnerabilities — see [`SECURITY.md`](SECURITY.md).

## Code of Conduct

Participation is governed by [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).

## License

By contributing, you agree that your contributions are licensed under the
[Apache License 2.0](LICENSE), consistent with the DCO and CLA above.
