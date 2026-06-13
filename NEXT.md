# TapeWright — Next-Session Kickoff

**State (2026-06-13):** **M0–M5 done.** M4/M5 are **closed** by a **green `tt-gds-action`
gate** for `tt_um_tapewright_pwm` (the D-004 acceptance oracle: harden → DRC → LVS →
gate-level cocotb → viewer) at [`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm),
run on a **local self-hosted runner**. Also: M5 governance + release pinning done
(LICENSE/CLA/GOVERNANCE/etc.); **O-B resolved → SKY130/TTSKY26c (D-009)**; congestion
iterate demo added. Branch `main`, pushed to `gchen19/TapeWright`, **40 tests green**, tree
clean. Full detail: [`README.md`](README.md), [`tapewright-spec.md`](tapewright-spec.md) §8.

## Resume the environment (installed; persists across sessions/reboots)

```bash
cd ~/TapeWright
.venv/bin/pytest -q                       # harness: 40 tests (~0.1s)
.venv/bin/tapewright version              # CLI -> 0.0.1

# LibreLane toolchain — nix-shell is already on PATH in login shells:
cd ~/librelane && nix-shell --run 'librelane --version'   # -> 3.0.4
```

- LibreLane **3.0.4** @ `~/librelane` (pinned tag `3.0.4`); SKY130A via `ciel` @ `~/.ciel`.
- Drive a flow through the harness (run from a shell with nix on PATH; ~3 min):

```bash
.venv/bin/tapewright harden designs/tt_um_tapewright_pwm/config.yaml \
  --librelane-repo ~/librelane --pdk-root ~/.ciel
# introspect any run:  .venv/bin/tapewright metrics designs/tt_um_tapewright_pwm --latest
# closed loop demo:    .venv/bin/tapewright iterate designs/tt_um_tapewright_pwm/config_speed.yaml \
#                        --librelane-repo ~/librelane --pdk-root ~/.ciel --budget 3
```

If a flow ever can't find `nix-shell`, prepend:
`. /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh`.

## ✅ M4 / M5 closed — TT gate is green

The `tt-gds-action@ttsky26c` (`sky130A`) gate runs **green** for `tt_um_tapewright_pwm` at
[`gchen19/my-tt-pwm`](https://github.com/gchen19/my-tt-pwm) — all four jobs pass:
`gds` (harden → DRC → LVS), `precheck`, `gl_test` (gate-level cocotb), `viewer`
(datasheet → [Pages](https://gchen19.github.io/my-tt-pwm/)). This is the D-004 acceptance
oracle, so **M4 and M5 are complete**.

`gds`/`gl_test`/`viewer` run on a **local self-hosted runner** (`my-tt-pwm-local`, a systemd
service); `precheck` runs GitHub-hosted (its nix install can't coexist with this host's
root-owned multi-user nix, and containerizing it proved fragile). See [[tt-gate-local-runner]]
in memory for the setup (Docker for LibreLane; `/home/runner/pdk`). The staging that fed this
lives in `designs/tt_um_tapewright_pwm/tt-submission/` (GL harness + `gds.yaml`).

**Remaining (optional capstone only):** submit to a physical shuttle — commit the design in
the Tiny Tapeout web app before the **TTSKY26c deadline 2026-09-07** (D-009; re-confirm on
tinytapeout.com ~2 weeks out). Not required for M4/M5.

## Done (already on `main`)

- ✅ **O-B resolved → SKY130 via Tiny Tapeout `TTSKY26c`** (D-009 in
  [`docs/decisions.md`](docs/decisions.md)); GF180/wafer.space is the fallback.
- ✅ **Congestion fix→clean demo** — `designs/congestion_demo/` (dense MAC) drives
  `congestion_lower_util` live (util 87.8→81.6→75.3%, then escalates the setup gap to
  judgment). Convergence locked in by `tests/test_iterate.py::test_congestion_loop_converges_by_lowering_util`.
  See `designs/congestion_demo/README.md` for why a *fully*-closing live demo is flow-limited.
- ✅ **M5 governance + release pinning** — `LICENSE`, `NOTICE`, `CONTRIBUTING.md`,
  `GOVERNANCE.md`, `CLA.md`, `TRADEMARKS.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`,
  `CHANGELOG.md`, `RELEASING.md`; `pyproject.toml` URLs/classifiers/license-files.

## Map

| Where | What |
|---|---|
| `tapewright-spec.md` | implementation brief + milestone status (§8) |
| `docs/decisions.md` | D-001..D-009 (accepted); O-A/O-B/O-C resolved |
| `docs/librelane-api-notes.md` | verified LibreLane 3.0.4 API + metric keys |
| `docs/ecosystem-assessment.md` | 2026 ecosystem research (what to build on / skip) |
| `docs/m0-setup.md` | environment setup runbook |
| `src/tapewright/` | the package (models, ingest, config, patterns, iterate, flow, verify, steps, mcp_server, cli, tiles) |
| `designs/tt_um_tapewright_pwm/` | first silicon target (+ `tt-submission/` gate, now with staged GL harness) |
| `designs/congestion_demo/` | dense MAC for the live congestion iterate demo (action #3) |
| governance | `LICENSE`, `NOTICE`, `CONTRIBUTING.md`, `GOVERNANCE.md`, `CLA.md`, `TRADEMARKS.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CHANGELOG.md`, `RELEASING.md` |
