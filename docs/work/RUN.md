# Ralph-loop launchers — prepared run order

Ready-to-fire `/ralph-loop` invocations for every work order in
[`README.md`](README.md). A ralph loop drives **one order at a time**, persists
progress **in the order file** (checks DoD boxes, updates the `Status` line), and
stops when its completion promise fires. Only one ralph loop can be active per
session, so run these **top to bottom** — the order below already satisfies every
dependency in the build graph (`05←04`, `07←06`, `08←02`, `09←08`).

## Conventions baked into every launcher

- **Scope = Local DoD.** A loop runs to the *Local DoD* (lint clean, cocotb +
  `mandalathread verify` pass, config/info TT-shaped, docs written, `pytest -q`
  green). The *Signoff DoD* (`mandalathread harden` → DRC0/LVS/antenna, tile-fit) **now runs
  in-session** (host nix is a Determinate multi-user daemon as of 2026-06-17 — see memory
  `tt-gate-local-runner`; ~3 min/run), so a loop should attempt *and complete* it rather than
  defer. The `DEFERRED: runner` annotations in the launchers below are historical (written
  under the old sandbox-only nix); only leave a box unchecked if nix is *verified* down.
  (Picked up by Arc O-0 in [`../observability-roadmap.md`](../observability-roadmap.md).)
- **Completion promise.** Each loop emits `<promise>…</promise>` only when every
  Local DoD box is checked and signoff is green-or-deferred. Without the promise
  the loop runs forever, so the tag is the stop condition.
- **Persist in the doc.** After each step the loop checks off completed DoD /
  task / test-plan boxes in the order file and updates its `Status` line, so the
  next iteration resumes from the first unchecked item.
- **Guardrails.** Permissive licenses only (note provenance for vendored RTL); do
  **not** touch `src/mandalathread/` except where the order explicitly says so (only
  09); keep `tt_um_*` naming and `yaml_version: 6`; convert relative dates to
  absolute.
- **Stop at the PR.** A loop run cannot merge to `main` (memory
  `autonomous-pr-merge-blocked`) — finish at a green branch/PR and hand off.

---

## Wave 1 — independent peripherals (any order; listed as the run sequence)

### 01 · UART → `designs/uart/`
```
/ralph-loop  Execute docs/work/01-uart.md to its Local Definition of Done. After each step,
check off completed DoD / task / test-plan boxes in that file and update its Status line.
Attempt the Signoff DoD; if nix is verified down (it now runs in-session, 2026-06-17), leave those boxes unchecked and annotate
"DEFERRED: runner". When every Local DoD box is checked and pytest -q is green, emit
<promise>UART LOCAL DOD COMPLETE</promise>.  --completion-promise "UART LOCAL DOD COMPLETE" --max-iterations 30
```

### 02 · SPI → `designs/spi/`  *(unlocks 08)*
```
/ralph-loop  Execute docs/work/02-spi.md to its Local Definition of Done. After each step,
check off completed DoD / task / test-plan boxes in that file and update its Status line.
Attempt the Signoff DoD; if nix is verified down (it now runs in-session, 2026-06-17), leave those boxes unchecked and annotate
"DEFERRED: runner". When every Local DoD box is checked and pytest -q is green, emit
<promise>SPI LOCAL DOD COMPLETE</promise>.  --completion-promise "SPI LOCAL DOD COMPLETE" --max-iterations 30
```

### 03 · I²C → `designs/i2c/`  *(exercises tristate/open-drain `uio`)*
```
/ralph-loop  Execute docs/work/03-i2c.md to its Local Definition of Done. After each step,
check off completed DoD / task / test-plan boxes in that file and update its Status line.
Attempt the Signoff DoD; if nix is verified down (it now runs in-session, 2026-06-17), leave those boxes unchecked and annotate
"DEFERRED: runner". When every Local DoD box is checked and pytest -q is green, emit
<promise>I2C LOCAL DOD COMPLETE</promise>.  --completion-promise "I2C LOCAL DOD COMPLETE" --max-iterations 30
```

### 04 · I²S → `designs/i2s/`  *(unlocks 05; multi-clock pattern)*
```
/ralph-loop  Execute docs/work/04-i2s.md to its Local Definition of Done. After each step,
check off completed DoD / task / test-plan boxes in that file and update its Status line.
Attempt the Signoff DoD; if nix is verified down (it now runs in-session, 2026-06-17), leave those boxes unchecked and annotate
"DEFERRED: runner". When every Local DoD box is checked and pytest -q is green, emit
<promise>I2S LOCAL DOD COMPLETE</promise>.  --completion-promise "I2S LOCAL DOD COMPLETE" --max-iterations 30
```

### 06 · PDM mic + CIC → `designs/pdm_cic/`  *(unlocks 07; CIC reused by ADC)*
```
/ralph-loop  Execute docs/work/06-pdm-cic.md to its Local Definition of Done. After each step,
check off completed DoD / task / test-plan boxes in that file and update its Status line.
Attempt the Signoff DoD; if nix is verified down (it now runs in-session, 2026-06-17), leave those boxes unchecked and annotate
"DEFERRED: runner". When every Local DoD box is checked and pytest -q is green, emit
<promise>PDM_CIC LOCAL DOD COMPLETE</promise>.  --completion-promise "PDM_CIC LOCAL DOD COMPLETE" --max-iterations 30
```

## Wave 2 — dependent peripherals (run after their prereq above is green)

### 05 · TDM → `designs/tdm/`  *(needs 04-i2s clock-gen pattern)*
```
/ralph-loop  Execute docs/work/05-tdm.md to its Local Definition of Done. Reuse the I2S
clock-gen pattern from designs/i2s/. After each step, check off completed DoD / task /
test-plan boxes in that file and update its Status line. Attempt the Signoff DoD; if host nix
blocks harden, leave those boxes unchecked and annotate "DEFERRED: runner". When every Local
DoD box is checked and pytest -q is green, emit <promise>TDM LOCAL DOD COMPLETE</promise>.
--completion-promise "TDM LOCAL DOD COMPLETE" --max-iterations 30
```

### 07 · Δ-Σ ADC → `designs/ds_adc/`  *(needs 06 cic_decimator)*
```
/ralph-loop  Execute docs/work/07-delta-sigma-adc.md to its Local Definition of Done. Reuse
the cic_decimator from designs/pdm_cic/. After each step, check off completed DoD / task /
test-plan boxes in that file and update its Status line. Attempt the Signoff DoD; if host nix
blocks harden, leave those boxes unchecked and annotate "DEFERRED: runner". When every Local
DoD box is checked and pytest -q is green, emit <promise>DS_ADC LOCAL DOD COMPLETE</promise>.
--completion-promise "DS_ADC LOCAL DOD COMPLETE" --max-iterations 30
```

### 08 · SERV RV32I → `designs/serv_riscv/`  *(needs 02; multi-tile, vendored RTL)*
```
/ralph-loop  Execute docs/work/08-serv-riscv.md to its Local Definition of Done. SERV is
vendored RTL — note its license/provenance. After each step, check off completed DoD / task /
test-plan boxes in that file and update its Status line. Attempt the Signoff DoD; if host nix
blocks harden, leave those boxes unchecked and annotate "DEFERRED: runner". When every Local
DoD box is checked and pytest -q is green, emit <promise>SERV LOCAL DOD COMPLETE</promise>.
--completion-promise "SERV LOCAL DOD COMPLETE" --max-iterations 40
```

## Wave 3 — capability arc (run last)

### 09 · SRAM macro → `designs/sram_demo/`  *(needs 08; **touches `src/mandalathread/`** — allowed by this order only)*
```
/ralph-loop  Execute docs/work/09-sram-macro.md to its Local Definition of Done. This order
explicitly authorizes harness changes under src/mandalathread/ (macro placement + PDN); keep all
existing tests green. After each step, check off completed DoD / task / test-plan boxes in
that file and update its Status line. Attempt the Signoff DoD; if nix is verified down (it now runs in-session, 2026-06-17),
leave those boxes unchecked and annotate "DEFERRED: runner". When every Local DoD box is
checked and pytest -q is green, emit <promise>SRAM LOCAL DOD COMPLETE</promise>.
--completion-promise "SRAM LOCAL DOD COMPLETE" --max-iterations 50
```

---

## Operating the queue

1. Copy the launcher for the next `NOT STARTED` order from the top down.
2. Let the loop run to its `<promise>`; if it hits `--max-iterations` first,
   inspect the order file's checked boxes and re-fire the same launcher to resume.
3. When it promises, the order's Local DoD is done; push the branch / open the PR
   and hand off for merge + (if deferred) the runner signoff.
4. Move to the next order. `05/07/08` only after `04/06/02` are green; `09` last.
