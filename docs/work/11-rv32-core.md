# RV32 core + privileged infrastructure — scoped work order (SoC Arc S-2 + S-6)

**Status:** LOCAL DOD COMPLETE (iverilog lint clean; cocotb clean + all mutants pass via SIM=icarus; `mandalathread verify` + `pytest -q` green — 268 passed, 5 skipped) · Signoff: **DRC 0 / antenna 0 / route-DRC 0 / XOR 0 / setup-WNS 0 ns** (LibreLane Classic, sky130A, 2026-06-20; 58354 inst, 28.9% util, DIE 1700×1700 ≈ **181 tiles** — flop RAM dominates, see Harden) · **Design dir:** designs/rv32_core/ · **Depends on:** S-1 (designs/qspi_mem fabric/memory-map precedent) · **Core:** PicoRV32 RV32IM (vendored, ISC; ADR D-015) · **Loop:** ralph

This is **SoC Arc S-2** (`docs/soc-roadmap.md`) — the RTOS enabler — with **Arc
S-6** (low-power: clock gating + WFI) folded in, per the roadmap's suggested
sequencing. It builds on the S-1 Wishbone fabric/memory-map precedent
(`designs/qspi_mem/`, work order 10) and mirrors the SERV vendoring precedent
(order 08) for the RISC-V core.

## Goal

A **PicoRV32 RV32IM** core with the **privileged interrupt infrastructure an RTOS
requires**, on a TT multi-tile:

- the core wrapped as a **Wishbone master** onto an extended memory map;
- a **CLINT** — memory-mapped `mtime`/`mtimecmp` (machine timer interrupt) + `msip`
  (machine software interrupt);
- **traps** — M-mode vectored interrupt entry so an RTOS trap handler installs and
  fires (via PicoRV32's IRQ ABI — see the trap-model note);
- a **minimal PLIC** — priority aggregator with claim/complete wiring the
  UART / timer / GPIO peripheral IRQs;
- **GPIO** + a system **timer** + a **UART receiver**, mapped into the memory map;
- **S-6 fold-in:** clock-gate the core on WFI (resume on a pending interrupt),
  per-peripheral clock-enable registers, and a deep-sleep (stopped core clock)
  woken by a timer/GPIO interrupt.

## Why

This is what makes "run an RTOS" *true* (`docs/soc-roadmap.md` S-2): preemptive
scheduling needs a timer interrupt + a trap path; peripheral-driven RTOS work needs
external interrupts. S-6 gives the legitimate RTOS power story (active → clock-gated
idle → deep sleep → wake) the open flow can actually deliver (D-013).

## Core choice (ADR D-015)

**PicoRV32** over VexRiscv: single-file `picorv32.v` (clean verbatim vendoring vs
VexRiscv's SpinalHDL/Scala-generated netlist), small + synthesis-friendly through
the open sky130/OpenROAD flow, RV32IM via `ENABLE_MUL`/`ENABLE_DIV`, and
`ENABLE_IRQ` for vectored traps. Full rationale + provenance/license in
`docs/decisions.md` D-015 and `src/picorv32/PROVENANCE.md` (ISC, pinned commit
`87c89acc18994c8cf9a2311e871818e87d304568`, unmodified).

**Trap-model note (honest caveat).** PicoRV32 uses its **own IRQ ABI** (vectored
entry at `PROGADDR_IRQ`, pending bitmap in custom q-register `q1`, `retirq`/
`maskirq`) rather than the **standard RISC-V CSR** path (`mtvec`/`mepc`/`mcause`/
`mstatus`) the roadmap text names. It is *functionally* the same trap
infrastructure (`PROGADDR_IRQ` = `mtvec`), and the CLINT/PLIC are standard
SiFive-layout memory-mapped blocks; only the **delivery into the core** uses
PicoRV32's lines. An RTOS port targets the PicoRV32 IRQ ABI (FreeRTOS/Zephyr both
have one). This is the single deliberate trade vs. the roadmap wording (D-015).

## Toolchain

A RISC-V bare-metal toolchain **is available** in-session via nix
(`riscv32-none-elf-gcc` 15.2.0 from `pkgsCross.riscv32-embedded`). The test
programs are **built from C/asm source** (`fw/`), and the resulting `$readmemh`
images are **committed** under `test/fw_hex/` so the cocotb gate runs **without**
the toolchain in CI. No fake tests.

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
    --run 'make -C designs/rv32_core/fw all'
```

## Definition of Done

*Local DoD (no hardware needed):*
- [x] `src/*.v` implement the spec; lint clean (`iverilog -Wall -g2012`; one scoped
      `verilator lint_off LATCH` on the intentional ICG latch in `clkgate.v`).
- [x] `test/test_rv32_core.py` covers the listed cases; **clean + all mutants pass**
      (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (268 passed, 5 skipped — no harness regression).

*Signoff DoD (hardened in-session):*
- [x] `mandalathread harden` → clean signoff: **DRC 0** (magic + klayout), **route-DRC 0**,
      **antenna 0** (nets/pins), **XOR 0**, **setup-WNS 0 ns** (positive slack all corners),
      **LVS clean** (netgen: 0 errors, 0 device/net/pin differences).
      *(Confirmed 2026-06-20 on the complete run `RUN_10-49-12` — the earlier foreground-timeout
      kill at klayout-DRC was an artifact, removed by re-running detached; the full Classic flow
      now runs clean through netgen LVS and all post-route checkers. One minor note: 8 non-critical
      disconnected pins, 0 critical.)*
- [x] tile-fit: measured **~181 tiles** (DIE 1700×1700 = 2.89e6 µm², 28.9% util) — large because the
      2 KiB flop RAM dominates; **D-014 (external QSPI memory) removes this on the silicon path
      (S-5)**, where the RAM is off-chip.

## Scope checklist (per docs/soc-roadmap.md Arcs S-2 + S-6)

- [x] **Vendor the core** (PicoRV32, RV32IM, ISC, provenance noted) and **wrap it as
      a Wishbone master** (`pico_wb_bridge.v` → `rv32_bus.v`); memory map extended
      for the new peripheral windows.
- [x] **CLINT** (`clint.v`): `mtime`/`mtimecmp` machine timer interrupt + `msip`
      machine software interrupt, SiFive register layout.
- [x] **Traps**: M-mode vectored interrupt entry (PicoRV32 IRQ ABI; `PROGADDR_IRQ`
      = the trap vector) — an RTOS-style trap handler (`fw/start.S` + the C `irq()`)
      installs and fires.
- [x] **Minimal PLIC** (`plic.v`): per-source priority + enable + a pending bitmap +
      claim/complete; wires UART / timer / GPIO IRQs into the core external line.
- [x] **GPIO** (`gpio.v`) + a system **timer** (`mtimer.v`) + **UART-RX**
      (`uart_rx.v`); all mapped into the memory map.
- [x] **S-6:** clock-gate the core on WFI / deep-sleep (`clkgate.v`, ICG latch),
      resume on a pending interrupt; per-peripheral clock-enable registers
      (`pwrmgt.v` CLKEN); a stopped-clock deep-sleep woken by a timer/GPIO IRQ.
- [x] **S-6 signoff:** OpenROAD handles the ICG latch cleanly — synthesis, CTS, and signoff DRC all
      pass with the gated clock present (DRC 0 / WNS 0 ns).

## Memory map

| Window | Base | Slave | Access |
|---|---|---|---|
| RAM (firmware) | `0x0000_0000` | `dp_ram` | r/w on-chip (no SRAM macro) |
| GPIO | `0x1000_0000` | `gpio` | r/w |
| System timer | `0x1001_0000` | `mtimer` | r/w |
| UART-RX | `0x1002_0000` | `uart_rx` | r/w |
| Power mgmt | `0x1003_0000` | `pwrmgt` | r/w (S-6) |
| PLIC | `0x0C00_0000` | `plic` | r/w |
| CLINT | `0x1100_0000` | `clint` | r/w |

Reset vector `0x0000_0000`, IRQ vector `0x0000_0010` (`PROGADDR_IRQ`). IRQ line
assignment into PicoRV32 `irq[31:0]`: `[3]`=CLINT timer, `[4]`=PLIC external,
`[5]`=CLINT software.

## The (clean, mutant) oracle — acceptance

Run with `FW={isa_test,timer_isr,uart_irq,two_irq,wfi_sleep}` and
`MUTANT={'',MTVEC,PLIC,WAKE_GATED,GATE_INVERT}`. Each (FW,MUTANT) gets its own
`SIM_BUILD`.

```bash
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/rv32_core/test SIM=icarus FW=isa_test
make -C designs/rv32_core/test SIM=icarus FW=timer_isr
make -C designs/rv32_core/test SIM=icarus FW=timer_isr MUTANT=MTVEC
make -C designs/rv32_core/test SIM=icarus FW=uart_irq
make -C designs/rv32_core/test SIM=icarus FW=two_irq
make -C designs/rv32_core/test SIM=icarus FW=two_irq   MUTANT=PLIC
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep MUTANT=WAKE_GATED
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep MUTANT=GATE_INVERT
```

- [x] **Clean — ISA:** `isa_test` exercises an RV32IM directed subset
      (add/sub/logic/shifts/branches/loads/stores + mul/mulh/div/divu/rem) → all
      pass (result 0). *(Stands in for the riscv-tests subset the roadmap names;
      Spike lockstep is S-4, out of scope.)*
- [x] **Clean — timer ISR:** the CLINT machine-timer ISR increments a counter and
      re-arms `mtimecmp`; the test confirms it reaches 5 ticks at the timer rate.
- [x] **Clean — UART IRQ:** a UART-RX byte (0x55) raises a PLIC external interrupt
      that wakes the handler; the byte is delivered through claim/complete.
- [x] **Clean — WFI (S-6):** the idle hook clock-gates the core (`core_asleep`
      asserts, observed for ~242 cycles) and a timer IRQ wakes it.
- [x] **Mutant A — wrong `mtvec` decode** (`MUTANT_MTVEC`): the IRQ vector points at
      a wrong address → the timer ISR never runs → caught as a no-DONE timeout.
- [x] **Mutant B — PLIC priority/claim bug** (`MUTANT_PLIC_BUG`): the claim arbiter
      picks the lowest source id instead of the highest priority → two simultaneous
      IRQs (timer prio 7 > uart prio 1) service the **UART (id 1)** instead of the
      **TIMER (id 2)** → the two-IRQ fixture catches it.
- [x] **Mutant (S-6) — wake gated off** (`MUTANT_WAKE_GATED`): the wake term is
      removed from the gate → the core sleeps forever → caught (timeout).
- [x] **Mutant (S-6) — gate inverted** (`MUTANT_GATE_INVERT`): the clock runs when
      it should stop → no power state / no progress → caught.

## Implementation tasks

- [x] Vendor `picorv32.v` (`src/picorv32/` + `PROVENANCE.md`); write ADR D-015.
- [x] `pico_wb_bridge.v` (native mem → WB master), `rv32_bus.v` (decode + map).
- [x] `dp_ram.v` (flop RAM, `$readmemh` firmware, no SRAM macro).
- [x] `clint.v`, `plic.v`, `gpio.v`, `mtimer.v`, `uart_rx.v`, `pwrmgt.v`,
      `clkgate.v` (ICG); `rv32_soc.v` + `tt_um_rv32_core.v` integration.
- [x] `fw/` test programs + `start.S` trap stub + `link.ld` + `bin2hex.py`; build
      via nix riscv toolchain → commit `test/fw_hex/*.hex`.
- [x] `test/test_rv32_core.py` + `test/Makefile` (FW/MUTANT flow).
- [x] iverilog lint clean; cocotb clean + 4 mutants pass; `mandalathread verify` pass.
- [x] `mandalathread harden` → clean signoff (DRC 0 / antenna 0 / route-DRC 0 / XOR 0 / WNS 0); tile-fit
      measured (~181 tiles). — _see Harden section_

## Harden (signoff)

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
mandalathread harden  designs/rv32_core/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/rv32_core --latest
mandalathread classify designs/rv32_core --latest
```

<!-- HARDEN_RESULTS -->
**Result (in-session host nix daemon, LibreLane Classic, sky130A, 2026-06-20):**
clean signoff — **magic DRC 0, klayout DRC 0, route-DRC 0, antenna 0 (0 net / 0 pin),
XOR difference 0, setup-WNS 0 ns** (positive slack every corner; worst +4.95 ns at
`ss_100C_1v60`). **58354 instances** (19141 sequential), **28.9% utilization**,
DIE 1700×1700 µm = 2.89e6 µm², wirelength ~3.99e6 µm.

The **2 KiB flop RAM dominates** the area (the 1024-word/4 KiB first cut overflowed
placement at 727% util on a 500×500 die; shrinking to **512 words / 2 KiB** — still
ample for the ≤0.8 KiB test images — plus a 1700×1700 die closes clean). Tile-fit:
2.89e6 µm² ÷ 16000 µm²/tile ≈ **181 tiles** — large *by design*: per **D-014** the
silicon-bound subsystem (S-5) puts RAM **off-chip on QSPI**, removing this flop array
entirely. This standalone S-2 block is the functional/signoff proof; it is not the
TT-tapeout form.

**S-6 confirmation:** the `clkgate.v` ICG latch survives synthesis → CTS → signoff
DRC cleanly (DRC 0, WNS 0) — OpenROAD's clock handling stays clean through the gated
design, as Arc S-6 requires.

**LVS confirmed (2026-06-20):** the first pass was killed by a *foreground timeout* at the
**klayout-DRC step** — *after* detailed routing, RCX, post-PnR STA, GDS streamout, XOR and
magic-DRC all completed clean — so **netgen LVS** had not yet run on that pass. Re-running the
flow detached (no foreground timeout) completed the full Classic flow through **netgen LVS
(step 70: 0 errors, 0 device/net/pin differences)** and all post-route checkers (step 76).
Signoff is clean end-to-end: DRC 0 / route-DRC 0 / antenna 0 / XOR 0 / **LVS 0** / setup-WNS 0 ns.
One minor note: 8 *non-critical* disconnected pins (0 critical) — typical unused-output stubs,
not an LVS/connectivity failure.

Durable evidence (runs/ is gitignored): `tests/fixtures/signoff/rv32_core/`
(`metrics.json`, `route_metrics.json`, `drc.magic.rpt`).

## Out of scope (TODO — later arcs)

- **Boot from QSPI** (the boot ROM flash→PSRAM copy loop, XIP) — Arc S-3.
- **Spike instruction-lockstep co-sim** (first-divergence ISA check) — Arc S-4.
- A full **RTOS port** (FreeRTOS/Zephyr against the PicoRV32 IRQ ABI) — Arc S-4.
- **Assembling** the core + the S-1 QSPI controllers into the TT silicon
  subsystem and the GL-sim boot — Arc S-5.
- Standard RISC-V **CSR-trap** path (would require VexRiscv) — revisit per D-015.

## References

- Roadmap: `docs/soc-roadmap.md` Arcs S-2 and S-6.
- Decision: `docs/decisions.md` D-015 (core choice), D-012/D-013/D-014 (vehicle/
  power/memory scope).
- Conventions / shared DoD: `docs/work/README.md`; vendoring precedent:
  `docs/work/08-serv-riscv.md`; fabric precedent: `docs/work/10-qspi-memory.md`.
- Provenance: `src/picorv32/PROVENANCE.md` (PicoRV32, ISC, pinned commit).
