# MandalaThread Governance

This document describes how the MandalaThread project is governed: who decides what,
how decisions are made and recorded, and how roles change over time. It is
intentionally lightweight for an early-stage project and will be revised (via the
process below) as the community grows.

MandalaThread is part of the **Hephaestus** ecosystem (SilkRoute, DriftPin,
MandalaThread) and shares its conventions.

## Roles

### Maintainers

Maintainers are responsible for the overall direction, code review, releases, and
holding the line on scope (see "Scope guardrails"). They have merge rights.

- **Lead maintainer / BDFL-delegate:** George C (4622700+gchen19@users.noreply.github.com).
  As the founding maintainer, the lead has final say on decisions that cannot
  reach consensus, and is responsible for delegating as the project grows.

Current maintainers are listed in `MAINTAINERS` (or, until that file exists, this
section). Maintainers may step back to emeritus at any time.

### Contributors

Anyone who submits a contribution (code, docs, issues, reviews) under the
[`CONTRIBUTING.md`](CONTRIBUTING.md) process, having agreed to the DCO and
[`CLA.md`](CLA.md). Sustained, high-quality contribution is the path to
maintainership.

## How decisions are made

1. **Default: lazy consensus.** Most changes proceed through normal PR review.
   A change merges when a maintainer approves it and no other maintainer has a
   sustained objection.
2. **Architectural / scope / version-sensitive decisions** are recorded as
   lightweight ADRs in [`docs/decisions.md`](docs/decisions.md) (one entry per
   decision, `D-NNN`, status `Accepted | Provisional | Open | Superseded`). This
   is already the project's working record — see D-001..D-008.
3. **Disagreement** is resolved by discussion in the issue/PR. If consensus is
   not reached, the lead maintainer decides and records the rationale as an ADR.

## Scope guardrails (the project's "constitution")

These are the load-bearing principles a governance change should not casually
overturn — they define what MandalaThread *is*:

- **Do not reinvent the engines.** Orchestrate, gate, and interpret the open
  flow; never re-implement Yosys/OpenROAD/Magic/KLayout/Netgen. (spec §1)
- **Build on LibreLane natively** (its `State` + METRICS 2.1 JSON), not a generic
  tool wrapper. (D-002)
- **Three-layer decomposition:** deterministic (orchestrate) / pattern
  (recipe table) / judgment (LLM-reserved). (spec §1)
- **Silicon-proven libraries are the trusted default.** (D-003)

Changing one of these is a deliberate act and must be an ADR with explicit
rationale.

## Releases

Release management is the maintainers' responsibility and follows
[`RELEASING.md`](RELEASING.md): semantic-versioned tags, a curated
[`CHANGELOG.md`](CHANGELOG.md), and reproducible toolchain/PDK pinning
(nix-eda + ciel) so a release can be rebuilt exactly.

## Code of Conduct

All participation is governed by [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
Enforcement is a maintainer responsibility.

## Changing this document

Amendments to governance follow the same process as any architectural decision:
open a PR, record the change as an ADR in `docs/decisions.md`, and obtain lead
maintainer approval. Significant changes should have a reasonable comment period.
