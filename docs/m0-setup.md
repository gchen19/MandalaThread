# MandalaThread — M0 Environment Setup (Runbook)

> **Primary target: this Linux dev machine** (Ubuntu 24.04, x86-64). Linux x86-64 is the
> best-supported LibreLane path and the FOSSi binary cache covers it well, so toolchain
> bring-up here is low-risk and the **D-001 aarch64 concern does not apply to local dev** —
> it only resurfaces if/when an Apple-Silicon (M4) Mac is used as a CI runner (see the
> appendix).
>
> This installs LibreLane via Nix (with the FOSSi cache), installs/pins SKY130 via `ciel`,
> runs the `spm` smoke test, and captures provenance into `docs/librelane-api-notes.md`.
>
> **Commands verified against the LibreLane / ciel docs on 2026-06-12.** Versions move fast —
> if a tag/flag has changed, record the real value in the notes rather than forcing these.
> Three things are left to confirm on the machine (flagged ⚠️): the exact LibreLane tag, the
> metrics/State JSON paths, and the per-tool version flags.

---

## Prerequisites (this machine — already satisfied)
- Ubuntu 24.04 x86-64 ✓ · `git` ✓ · `curl` ✓ · `gcc`/`make` ✓ · Python 3.12 ✓
- ~30 GB free disk (have 1.5 TB ✓) and a good connection (first realization downloads a lot).
- `sudo` rights — the Nix installer does a multi-user (daemon) install (Step 1).

---

## Step 1 — Install Nix with the FOSSi binary cache

The official LibreLane installer. It pre-seeds `nix.conf` with the FOSSi substituter
(`nix-cache.fossi-foundation.org`) and its trusted key, and enables flakes — so the toolchain
(OpenROAD/Yosys/Magic/KLayout/Netgen) is pulled prebuilt instead of compiled. **Needs sudo.**

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://artifacts.nixos.org/nix-installer | sh -s -- install --no-confirm --extra-conf "
    extra-substituters = https://nix-cache.fossi-foundation.org
    extra-trusted-public-keys = nix-cache.fossi-foundation.org:3+K59iFwXqKsL7BNu6Guy0v+uTlwsxYQxjspXzqLYQs=
    extra-experimental-features = nix-command flakes
"
```

Then **open a new shell** (so `nix` is on `PATH`) and confirm:

```bash
nix --version
grep -A1 fossi-foundation /etc/nix/nix.conf   # confirm substituter + key are present
```

---

## Step 2 — Clone and pin LibreLane

Checking out a release **tag** pins `flake.lock`, which pins the whole toolchain to known-good
versions — the reproducibility win.

```bash
git clone https://github.com/librelane/librelane
cd librelane
git tag | sort -V | tail            # ⚠️ inspect tags; pick the latest 3.0.x
git checkout 3.0.4                   # ⚠️ replace with the actual tag you see
git describe --tags                  # record this exact string in the notes
```

---

## Step 3 — Enter the environment and smoke-test

LibreLane's docs use `nix-shell` from the repo root. The **first** entry realizes the whole
toolchain (fast if substituted from the cache — see Step 5). The built-in smoke test runs the
full RTL→GDSII flow on a tiny design and auto-downloads the PDK it needs, so a green result
validates Nix + the engines + signoff in one shot.

```bash
nix-shell                           # from the librelane/ repo root
# --- now inside the LibreLane environment ---
librelane --version
librelane --smoke-test              # full-flow self-test on a built-in design
```

A passing smoke test is the single best signal that the environment is sound.

---

## Step 4 — Install/pin SKY130 and run the `spm` example

PDKs install under `$HOME/.ciel` (the default `PDK_ROOT`). The smoke test likely populated it;
do this for **explicit, pinned** control and to run the canonical example.

```bash
# ciel ships inside the nix-shell; if it's missing: python3 -m pip install --user --upgrade --no-cache-dir ciel
ciel ls-remote --pdk-family sky130          # list versions (open_pdks commit hashes)
ciel enable  --pdk-family sky130 <hash>     # ⚠️ pin a specific hash from the list above
ciel ls      --pdk-family sky130            # confirm what's enabled/installed

# Run the canonical serial-parallel multiplier end to end (example ships inside the module):
librelane ./librelane/examples/spm/config.json
```

Produces `librelane/examples/spm/runs/<tag>/` containing the GDSII, the metrics, and the
serialized final `State` — the inputs to the §4 report surface.

---

## Step 5 — Confirm the cache is healthy (x86-64 baseline; informs D-001)

On x86-64 Linux you should see near-total cache hits. Capture the realization log from the
**first** `nix-shell` entry — *substituted* paths are hits, *built* paths are misses. This is
also the baseline the future M4/aarch64 CI gets compared against.

```bash
# On a cold store (re-clone or fresh machine to re-measure):
nix-shell --run 'true' 2>&1 | tee /tmp/ll-nix-first.log
echo "cache hits  (substituted): $(grep -cE \"copying path .* from \" /tmp/ll-nix-first.log)"
echo "cache misses (local build): $(grep -cE \"^building '\" /tmp/ll-nix-first.log)"
```

A large local-build count on x86-64 would be surprising — investigate the substituter config.
(The genuinely open question is the *aarch64* hit rate; that lives in the appendix.)

---

## Step 6 — Capture provenance into `docs/librelane-api-notes.md`

Run inside `nix-shell`, after the `spm` run. Paste outputs into sections 0/2/3 of the notes.
(⚠️ some `--version` flags differ per tool — adjust as needed.)

```bash
# --- versions (section 0) ---
librelane --version
openroad -version 2>&1 | head -1
yosys -V        2>&1 | head -1
magic --version 2>&1 | head -1
klayout -v      2>&1 | head -1
python3 --version
git describe --tags
ciel ls --pdk-family sky130

# --- module layout, to fill the §3 API checklist (section 2) ---
python3 - <<'PY'
import librelane, pkgutil
print("version :", getattr(librelane, "__version__", "?"))
print("path    :", list(librelane.__path__))
print("modules :", [m.name for m in pkgutil.iter_modules(librelane.__path__)])
PY

# --- run-dir layout + locate the metrics / State JSON (section 3) ---
find librelane/examples/spm/runs -maxdepth 3 -type d | sort
find librelane/examples/spm/runs -iname '*.json'  | sort      # ⚠️ identify the metrics + final State files
```

---

## M0 exit criteria (all must hold)
1. `librelane --smoke-test` passes on this Linux box.
2. `spm` runs end to end and produces a GDSII under `librelane/examples/spm/runs/<tag>/`.
3. SKY130 is installed and **pinned** to a recorded `ciel` hash.
4. `docs/librelane-api-notes.md` sections 0/2/3 are filled from real install output; the
   pinned LibreLane tag and the metrics/State JSON paths are recorded.

---

## Appendix — macOS / Apple-Silicon (M4) CI runner (deferred; resolves D-001)

Only relevant if an M4 Mac becomes a CI runner. The install command in Step 1 is identical on
macOS 14+ (Apple M1+). The one open check is whether the FOSSi cache serves prebuilt
**aarch64-darwin** binaries or forces local builds:

```bash
# On the M4, on a cold store:
nix-shell --run 'true' 2>&1 | tee /tmp/ll-nix-arm.log
grep -cE "copying path .* from " /tmp/ll-nix-arm.log   # hits
grep -cE "^building '"           /tmp/ll-nix-arm.log   # misses (built from source)
```

Record the numbers + wall-clock in D-001. If aarch64 coverage is poor, the documented
fallback is the LibreLane Docker image or an x86 CI builder. Do **not** build raw OpenROAD
from source on macOS — use the `nix-shell` toolchain, which pins a known-good aarch64 build.

---

## Notes / troubleshooting
- **`nix-shell` vs `nix develop`:** the docs specify `nix-shell` from the repo root — prefer
  it. The repo also has a flake, so `nix develop` may work, but stick to the supported path.
- **Slow first entry:** expected on a cold store; later entries are instant.
- **PDK_ROOT:** defaults to `$HOME/.ciel`; pass `--pdk-root` explicitly in CI. Don't
  hand-install PDKs — let `ciel` own them.
