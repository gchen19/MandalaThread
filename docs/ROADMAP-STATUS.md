# MandalaThread — Roadmap Status Snapshot (2026-06-20)

> Point-in-time status after the observability + SoC build-out. `main` @ clean,
> `pytest` **278 passed / 5 skipped**, no open PRs, one (main) worktree.
> Merged via 18 PRs (#38–#55) on branch → green-CI PR → **human-merge** discipline.

## Headline

- **Observability roadmap (`docs/observability-roadmap.md`) — COMPLETE, 9/9.**
- **SoC roadmap (`docs/soc-roadmap.md`) — COMPLETE, 6/6.** RTOS-capable RISC-V SoC,
  validated to both D-012 acceptance levels (full SoC in sim+Spike; TT-silicon proof).
- **Backlog (`docs/backlog.md`)** — Arc 5 (release) staged at 0.2.0 (tag pending human);
  Arcs 1–4 not started.

## Observability arcs (O-0 … O-8) — all ✅

| Arc | What landed |
|---|---|
| O-0 | 9 deferred designs proven to clean signoff (8 clean; `sram_demo` precise blocker). Caught a real synth bug in `cic_decimator.v`. |
| O-1 | Structured yosys/verilator lint warnings + pre-harden gate |
| O-2 | Waveform-aware verify: failing cycle + signal trace + coverage |
| O-3 | numpy golden-model co-sim (CIC/ΔΣ), first-divergence localization |
| O-4 | Critical-path / timing-path ingestion + path-aware recipe (real OpenROAD format validated) |
| O-5 | Congestion hotspots + DRC clustering (real GRT format validated) |
| O-6 | CDC / reset-domain / X-prop lint |
| O-7 | RTL↔netlist LEC with distinguishing counterexample |
| O-8 | Loop self-observability: decision log + per-step runtime; `mandalathread why` |

## SoC arcs (S-1 … S-6) — all ✅

| Arc | Design / proof |
|---|---|
| S-1 | `designs/qspi_mem/` — external QSPI flash+PSRAM controllers + Wishbone fabric + memory map. Hardened clean, 8 tiles / 3×3. |
| S-2 | `designs/rv32_core/` — PicoRV32 RV32IM + CLINT + minimal PLIC + traps + GPIO/timer/UART. Local DoD + clean signoff (LVS confirmed). **ADR D-015** (core choice). |
| S-3 | `designs/qspi_boot/` — boot ROM copies firmware flash→PSRAM→jump; UART banner `TW-BOOT OK`. **ADR D-016**. |
| S-5 | TT-silicon: `qspi_boot` subsystem hardens clean to **5×5 / 25 tiles** (DRC 0 / LVS / antenna 0 / WNS 0) **and boots in gate-level sim**; `tt-submit` bundle ready. **ADR D-017** (GL-boot ROM-bake fix). |
| S-6 | Clock-gating + WFI + deep-sleep (folded into rv32_core). |
| S-4 | `designs/soc_rtos/` — FreeRTOS (custom PicoRV32-IRQ-ABI port) boots from QSPI, schedules 3 tasks preemptively; Spike lockstep clean (1305 instrs); O-7 LEC equivalent. **ADR D-018**. FPGA leg optional/deferred. |

**ADRs added:** D-015 (PicoRV32), D-016 (qspi_boot subsystem), D-017 (TT floorplan + GL-boot fix), D-018 (FreeRTOS port).

## Bugs the harness caught (proof it earns its keep)

- **O-0:** `cic_decimator.v` procedural comb-cascade → yosys "drivers conflicting with a constant"; refactored to `genvar generate`.
- **S-5 GL sim:** `boot_rom.v` zero-fill + `$readmemh` in one `initial` block → yosys merges `$meminit` by **priority not source order**, baking the ROM to all zeros (invisible to RTL sim; trapped on first fetch in GL). Fixed on the synth-bake path.

## Verification notes (independently checked by me, not just agent-reported)

- S-2/S-3/S-4 cocotb gates re-run locally (clean + mutants).
- S-4: re-ran the RTOS boot sim (3 tasks scheduled, banner `RTOS UP`) + LEC pytest (3/3).
- S-5 GL-boot: trusted agent run + committed Verilator GL gate (re-sim is a full re-harden).

## What remains

### Not started (backlog — `docs/backlog.md`)
- **Arc 2 — Live multi-PDK validation** (GF180MCU / IHP SG13G2). *This is the "other PDK toward silicon simulation" from the original request.* Toolchain ready; **blocked only on installing the GF180 PDK via `ciel`**. Then harden `gf180_demo` live and flip `PdkProfile.validated`. Runbook: `docs/multi-pdk-validation.md`.
- **Arc 1 — First silicon (TTSKY26c)** — `tt-submit` bundle ready; human web-app submit + payment. **Deadline 2026-09-07.**
- **Arc 3 — In-process LibreLane Step path.**
- **Arc 4 — Analog / IHP BiCMOS** (research spike + ADR; depends on Arc 2).

### Optional / hardware-gated
- **S-4 FPGA leg** — optional per D-012. If pursued: ECP5 board (~$100–150, ULX3S/OrangeCrab) + yosys/nextpnr (open toolchain; fits the ~73k-cell subsystem).

### Human-only steps
- TT submission of the S-5 `qspi_boot` bundle (and Arc 1's PWM bundle) — outward-facing.
- Cut the **v0.2.0** tag (Arc 5 staged the CHANGELOG + version bump; tag is a maintainer action).
- Merging is done by you; all 18 PRs above are already merged.

## How this was built (for reference)

Parallel **background worktree agents** (not ralph loops — single-session + promise-not-detected
here), one per arc, each: read its arc → (clean,mutant) gate with localization → branch → green-CI
PR → stop. Hot-file merge conflicts (models.py / report.py / patterns.py / soc-roadmap.md) resolved
by hand at merge. Harden arcs serialized on the single nix daemon; `runs/` gitignored so durable
evidence lives in `tests/fixtures/signoff/`. See memory `parallel-arcs-via-worktree-agents`.
