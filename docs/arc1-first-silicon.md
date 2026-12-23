# Arc 1 — First physical silicon via Tiny Tapeout `TTSKY26c` (runbook)

> **Out of date.** Written for shuttle TTSKY26c, which closed on 2026-09-07. `tt-submit` now takes
> the shuttle tag from the official template.

Tape out `tt_um_tapewright_pwm` on SKY130 through the Tiny Tapeout **`TTSKY26c`** shuttle
(D-009) — the optional proof-in-silicon of the whole harness. **Submission deadline
2026-09-07** (re-confirm ~2 weeks out on the live TT calculator, per D-009).

## Status

| Step | State |
|---|---|
| 1. `tt-submit` bundle scaffolds clean | ✅ **verified** — exits 0, `warnings: []`, sky130 / ttsky26c |
| 2. template-derived repo + GitHub-hosted CI green (`gds`/`precheck`/`gl_test`/`viewer`) | ✅ **green on GitHub-hosted** — `gchen19/my-tt-pwm`, first on 2026-06-16; latest [run 51283426713](https://github.com/gchen19/my-tt-pwm/actions/runs/51283426713), commit `19e22bd`, 2026-12-23 |
| 3. submit + pay in the TT web app | ⛔ **human gate** — before 2026-09-07 |
| 4. record submission + close D-009 | ⏳ after (3) |

## 1. Generate the submission bundle (loopable — verified)

```bash
.venv/bin/mandalathread tt-submit designs/tt_um_tapewright_pwm \
    --out build/tt-submission --shuttle ttsky26c --pdk sky130A
```

Verified **2026-06-15**: exits 0 with `"warnings": []` (sky130 is validated, so none are
expected — D-010), producing `src/tt_um_tapewright_pwm.v`, `info.yaml`, `docs/info.md`,
`test/{tb.v,Makefile,test.py}`, `.github/workflows/gds.yaml`, and `README.md`. `build/` is
gitignored — the bundle is a **reproducible artifact** (re-run the command), not committed.

## 2. Template-derived repo + GitHub-hosted CI (external) — ✅ done

**Confirmed 2026-06-16:** `gchen19/my-tt-pwm` (a `ttsky-verilog-template`-derived repo) runs the
full gate **green on stock GitHub-hosted `ubuntu-24.04` runners** — `gds`, `precheck`,
`gl_test`, and `viewer` all succeeded. The latest run on `main` is
[run 51283426713](https://github.com/gchen19/my-tt-pwm/actions/runs/51283426713) (commit
`19e22bd`, 2026-12-23). The repo's `gds.yaml` was flipped from the dedicated self-hosted runner
to stock GitHub-hosted (the Tiny Tapeout default); the self-hosted variant remains in that repo's
git history. This satisfies Arc 1's CI acceptance.

Arc 1's acceptance is the **TT gate green on GitHub-hosted runners** for a repo derived from
`TinyTapeout/ttsky-verilog-template`:

1. Create a repo **from** `TinyTapeout/ttsky-verilog-template` (or reuse the existing
   `gchen19/my-tt-pwm`), copy the §1 bundle over it, and push.
2. Get `gds` / `precheck` / `gl_test` / `viewer` green on **GitHub-hosted** runners. The
   existing `gchen19/my-tt-pwm` already runs this gate green on a **self-hosted** runner (with
   `precheck` already GitHub-hosted); this step confirms the rest on stock GitHub infra.

Gotchas learned on `my-tt-pwm` (carry them forward):
- Keep **`precheck` on `ubuntu-24.04`** (GitHub-hosted) — it does `install-nix-action` →
  `nix-build` → `nix-shell`, which a self-hosted runner without a usable nix can't borrow.
- Push a **fresh commit per run** — re-running just the `viewer` job accumulates
  `github-pages` artifacts and breaks `actions/deploy-pages` ("Multiple artifacts named
  github-pages").
- `gl_test` / `precheck` hardcode `PDK_ROOT=/home/runner/pdk` (install the PDK on the host /
  GitHub-hosted image accordingly).

This step is **outward-facing** (public repo + CI minutes) — drive it with the maintainer, or
explicitly authorize the harness to push the bundle to the TT repo and trigger the
GitHub-hosted workflow.

## 3. Submit + pay (human gate)

Submit the project in the TT web app and pay before **2026-09-07**. Re-confirm the exact
`TTSKY26c` close date + tile price on the live TT calculator ~2 weeks out, and that
`@ttsky26c` is still the current shuttle tag (D-009). Indicative cost: ~$150 (first-100
individuals) / $300 standard, all-in incl. packaged ASIC + demo board.

## 4. Record + close D-009

After submission, record the **shuttle**, the **submitted commit SHA**, and the **toolchain
pins** (LibreLane **3.0.4**, PDK **SKY130A**) in a release note / `CHANGELOG.md`, and reference
it from `docs/decisions.md` to close the D-009 capstone.

## See also

- `designs/tt_um_tapewright_pwm/tt-submission/` — the captured bundle + its README/runbook.
- `docs/decisions.md` — D-004 (`tt-gds-action` is the acceptance oracle), D-009 (TTSKY26c
  target, deadline, cost, alternatives).
- `src/mandalathread/ttsubmit.py` / `tests/test_ttsubmit.py` — the `tt-submit` implementation.
