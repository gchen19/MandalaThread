# Live multi-PDK validation runbook (backlog Arc 2)

Turn `PdkProfile.validated` `False → True` for **GF180MCU** (then **IHP SG13G2**) by
hardening a design **clean, live** through the real LibreLane flow, then locking the result
in with a regression. P4b (D-010) built the PDK-as-data scaffolding and a deterministic test;
this runbook is what makes the *live* promotion turnkey.

## Status

| Stage | What | State |
|---|---|---|
| **(a) prep** | validation harness + golden scaffolding, no live run | ✅ **done** — `tests/test_pdk_validation.py`; this runbook |
| **(b) live run** | install PDK + harden `gf180_demo` clean | ✅ **done (GF180, 2026-06-20)** — ciel PDK `54435919abffb937387ec956209f9cf5fd2dfbee` installed; `gf180_demo` hardens clean live (DRC/LVS/antenna 0, signoff clean; 177 inst, 86% util) under LibreLane 3.0.4 |
| **(c) flip + lock** | capture the golden, flip the flag, update tests | ✅ **done (GF180, 2026-06-20)** — golden in `tests/fixtures/gf180_demo_metrics.json`; `gf180mcu` `validated=True`; `test_pdk_validation.py` armed; `pytest` green |

This split mirrors the backlog Arc 2 loop framing: a loop prepares the harness (a), a
human/Docker pass does the live run (b), a loop ingests the result and flips the flags (c).
**Do not flip the flag without (b)** — a `validated=True` with no proven live close is a lie
the whole harness then trusts. **GF180MCU is complete; IHP SG13G2 remains.**

### Gotcha found in (b): pass LibreLane's `--pdk`

LibreLane's default `--ciel-pdk` mode resolves the PDK *family* from the `--pdk` flag (which
defaults to `sky130A`), uses it to pick the versioned ciel dir that becomes `PDK_ROOT`, then
looks up the config's `PDK` key *under* that dir. With a non-sky130 config and no `--pdk`,
the lookup lands in the sky130 tree and fails with **"The PDK gf180mcuD was not found"** even
though the GF180 PDK is installed. Fix (in `src/tapewright/flow.py`): `harden` now passes
`--pdk <config PDK>` so the family resolves correctly. sky130 worked before only because its
config PDK matched the `--pdk` default.

## Why (b) is PDK-gated (no longer nix-gated)

TapeWright's recipes mutate flow-level OpenROAD/LibreLane variables that exist across PDKs,
so the loop is PDK-agnostic in *mechanism* (D-010) — but actually *running* it needs
LibreLane (Yosys/OpenROAD/Magic/KLayout/Netgen) **and the GF180 PDK present**. The toolchain
half is no longer a blocker: host nix runs in-session as of 2026-06-17 (Determinate multi-user
daemon; memory `tt-gate-local-runner`), so `nix-shell` and a live harden work from a normal
session. What remains for (b) is **installing the GF180 PDK** (only sky130A is present via
ciel today) — run (b) in-session once that PDK is in place, or on the self-hosted runner /
a LibreLane Docker image.

## (b) Live run — on a nix/Docker runner with the GF180 PDK

```bash
# 1. Install/enable the GF180MCU PDK under the harness's --pdk-root (ciel; see D-006).
#    Pin the version; record the exact hash for the release note.
ciel enable --pdk-family gf180mcu <version>     # installs into ~/.ciel/...

# 2. Harden the demo live (or `iterate` to also capture the trajectory/report card).
.venv/bin/tapewright harden designs/gf180_demo/config.yaml \
    --librelane-repo ~/librelane --pdk-root ~/.ciel

# 3. Confirm clean signoff + tile/PPA, and inspect the PDK caveat surfacing.
.venv/bin/tapewright metrics  designs/gf180_demo --latest
.venv/bin/tapewright classify designs/gf180_demo --latest   # expect clean; pdk_warnings present pre-flip
```

Confirm the recipe mechanics behave on GF180 (the congestion util-step, the resizer passes,
the clock-relax escalation are flow-level vars, so they *should* port). **Record any threshold
that needs a per-PDK value** — if tuning genuinely differs, add the PDK to the relevant
recipe's `validated_pdks` (in `patterns.py`) and/or a per-PDK constant rather than silently
reusing the sky130 number; keep `recipe_pdk_warning` honest.

## (c) Capture, flip, and lock in — exact diffs

Once the demo **hardens clean live**:

1. **Capture the golden** (arms `tests/test_pdk_validation.py`):
   ```bash
   cp <gf180_demo run dir>/final/metrics.json tests/fixtures/gf180_demo_metrics.json
   ```
2. **Flip the flag** in `src/tapewright/pdk.py`, the `gf180mcu` profile:
   ```diff
   -        validated=False,
   +        validated=True,
   ```
3. **Update `tests/test_pdk.py`** to match the new truth:
   - `test_only_sky130_is_validated`: `assert pdk.is_validated("gf180mcuD") is False` → `is True`.
   - `test_warning_on_unvalidated_pdk`: GF180 no longer warns — re-point this case to a still-
     unvalidated PDK (`ihp-sg13g2`), or assert GF180 now produces **no** warning.
   - (The seeded recipes can also add `"gf180mcu"` to `validated_pdks` if their tuning was
     confirmed in (b); then `test_recipes_default_to_sky130_validated` needs updating too.)
4. **Un-skip** runs automatically — `test_pdk_validation.py` arms itself once the golden exists;
   it asserts clean signoff **and** that the flag was flipped (the two must land together).
5. `.venv/bin/pytest -q` green.
6. **Record it:** update D-010's evidence note and `docs/roadmap.md` P4b to mark GF180MCU
   validated (cite the LibreLane version + GF180 PDK hash from (b), per `RELEASING.md`).

## Then: IHP SG13G2

Repeat (b)+(c) for the `ihp-sg13g2` profile once GF180 proves the path. IHP ships a single
combined gate-level cell-model file (already encoded in `pdk.py`); it is the analog/RF process
(D-009, D-011) but the **digital** LibreLane flow is what gets validated here.

## See also

- `src/tapewright/pdk.py` (the `validated` flag), `src/tapewright/patterns.py`
  (`validated_pdks`), `tests/test_pdk.py`, `tests/test_pdk_validation.py`.
- `docs/decisions.md` D-006 (ciel), D-010 (PDK-as-data + validation caveat).
- `designs/gf180_demo/` (the design hardened here).
