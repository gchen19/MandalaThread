# TapeWright — Next-Session Kickoff

**State (2026-06-13):** M0–M3 done; M4 first TT tile (`tt_um_tapewright_pwm`) hardened to
**clean signoff** and fits a 1×1 tile; cocotb passes; live iterate loop demonstrated; harness
CI green on GitHub. Branch `main`, pushed to `gchen19/TapeWright`, **39 tests green**, tree
clean. Full detail: [`README.md`](README.md), [`tapewright-spec.md`](tapewright-spec.md) §8.

## Resume the environment (installed; persists across sessions/reboots)

```bash
cd ~/TapeWright
.venv/bin/pytest -q                       # harness: 39 tests (~0.1s)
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

## Next actions (priority order)

1. **Run the real TT gate on GitHub (closes M4).** Create a repo from
   `TinyTapeout/ttsky-verilog-template` (gives the `tt` submodule), drop in the design
   (`designs/tt_um_tapewright_pwm/{src,info.yaml,docs}`; adapt `test/` to the TT gate-level
   harness), and use `designs/tt_um_tapewright_pwm/tt-submission/gds.yaml` (already pinned
   `tt-gds-action@ttsky26c`, `sky130A`). Push → `gds`+`precheck`+`gl_test`+`viewer` run.
   Shuttle TTSKY26c deadline ~2026-09-07 — re-confirm on tinytapeout.com.
2. **Resolve O-B** — target PDK for a physical tapeout (SKY130/IHP/GF180). See
   [`docs/decisions.md`](docs/decisions.md).
3. **Optional: a fix→clean convergence demo** on a congestion-prone design. The setup-resizer
   loop *improves* but doesn't fully close for shallow logic; the antenna→clean convergence is
   unit-tested (`tests/test_iterate.py`).
4. **M5 harden** — governance (`LICENSE`, `CLA`, `GOVERNANCE.md`, trademark policy), release
   version pinning.

## Map

| Where | What |
|---|---|
| `tapewright-spec.md` | implementation brief + milestone status (§8) |
| `docs/decisions.md` | D-001..D-008 (accepted) + open decisions (O-B) |
| `docs/librelane-api-notes.md` | verified LibreLane 3.0.4 API + metric keys |
| `docs/ecosystem-assessment.md` | 2026 ecosystem research (what to build on / skip) |
| `docs/m0-setup.md` | environment setup runbook |
| `src/tapewright/` | the package (models, ingest, config, patterns, iterate, flow, verify, steps, mcp_server, cli, tiles) |
| `designs/tt_um_tapewright_pwm/` | first silicon target (+ `tt-submission/` gate) |
