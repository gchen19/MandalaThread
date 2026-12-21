# MandalaThread — SoC Capability Roadmap (the penultimate conclusion)

> **Context (2026-06-17).** This is the roadmap toward MandalaThread's penultimate goal: an
> **RTOS-capable RISC-V SoC** — a PicoRV32/VexRiscv-class core + peripherals + clock-domain CPU
> power states + **external QSPI memory** (flash + PSRAM), that **boots and runs an RTOS**
> (FreeRTOS / Zephyr). **Two acceptance levels (D-012/D-014):** the **full RTOS SoC is validated in
> simulation (+ optional FPGA)** — that is sufficient for the goal — and a **TT-tapeable CPU
> subsystem with external QSPI memory** goes to **real silicon on Tiny Tapeout** to confirm the
> cores' **functional intent**. **Caravel / full-chip silicon is NO-GO for now** (D-012).
>
> It is the companion to [`observability-roadmap.md`](observability-roadmap.md) and
> [`backlog.md`](backlog.md), same house style (Goal → Why → Scope → Acceptance → Gate fixtures),
> each entry an independently selectable arc. Where observability arcs (O-*) make the harness
> *see and debug* a design, **these arcs (S-*) add the SoC *capabilities themselves*** — memory,
> core+interrupts, boot/flash, system verification, low-power.
>
> **Locked decisions feeding this roadmap:**
> - **Core = PicoRV32 / VexRiscv-class** (D-012). SERV (order 08) stays the tiny-core demo; it
>   can technically boot Zephyr but is ~kHz-effective — impractical for a usable RTOS.
> - **Vehicle = Tiny Tapeout for silicon; full SoC sim/FPGA-validated; Caravel NO-GO** (D-012,
>   **Accepted**). The ~$15k/run ChipFoundry Caravel path isn't justified when sim-tested output
>   meets the goal (data in D-012 + memory `chipfoundry-caravel-shuttle`, kept for a future
>   revisit). **What goes to silicon is a TT multi-tile CPU subsystem** (D-014), at TT cost.
> - **Memory = external QSPI, no on-chip SRAM macros on the silicon path** (D-014). **QSPI flash
>   for code + QSPI PSRAM for RAM** + small on-chip boot ROM/scratch. This is what shrinks the die
>   to TT-tapeable and is the direct enabler of the Caravel no-go. On-chip SRAM macro work
>   (`sram_demo` / O-0 multi-macro) is **demoted to optional/research — off the critical path.**
> - **Power = clock-domain CPU states in-flow; power-gating/retention is a research spike**
>   (D-013). Multi-rail / retention / isolation are out of scope for silicon in the open flow.
> - **Flash + RAM are off-chip** — no on-chip flash *or* (by choice, D-014) SRAM on the silicon
>   path. Honest caveat: **QSPI RAM is serial/slow; without a cache an RTOS runs sluggishly** —
>   fine for *functional intent*, not performance (that stays a sim/FPGA story).

## How these arcs relate to the observability roadmap

The S-arcs *build* the SoC; the O-arcs *instrument* it, and several O-arcs go from optional to
**mandatory at SoC scale**:

| Observability arc | Why it becomes essential for the SoC |
|---|---|
| **O-2 / O-3** (waveform/assertion + golden-model verify) | Full-chip sim debugging — "the RTOS hung" needs a failing cycle/signal, not pass/fail. The primary oracle now that the full SoC is sim-validated. |
| **O-7** (RTL↔netlist LEC) | The honest bridge between **FPGA-validated RTL** and the **TT-taped-out** CPU subsystem (S-4/S-5). |
| **O-4 / O-5** (timing paths + congestion localization) | The TT CPU subsystem is multi-tile with two QSPI controllers — real timing/congestion a 1×1 tile never shows. |
| **O-8** (decision log) | Long iterate runs on the subsystem need an auditable trail. |
| **O-0** (prove `sram_demo`) | **Demoted** — on-chip SRAM is off the critical path (D-014, external QSPI RAM). Keep only as a standalone capability demo. |

## Arc status

| Arc | Capability | Depends on | Vehicle stage | Loop/sandbox | Gating blocker |
|---|---|---|---|---|---|
| **S-1 — Memory: external QSPI** | QSPI PSRAM + flash controllers + bus fabric | — | **TT block ✅ hardened** | sandbox sim + harden | — (**DONE** 2026-06-20: `designs/qspi_mem/`, clean signoff, 8 tiles / 3×3) |
| **S-2 — Core + privileged infra** | PicoRV32/VexRiscv + CLINT + traps + minimal PLIC | S-1 (mem to fetch from) | **TT block — Local DoD ✅** | sandbox sim + harden | — (**Local DoD DONE** 2026-06-20: `designs/rv32_core/`, PicoRV32 RV32IM + CLINT + PLIC + GPIO/timer/UART, clean+4 mutants green; signoff in `docs/work/11-rv32-core.md`) |
| **S-3 — Boot from QSPI** | boot ROM + flash→PSRAM/XIP boot | S-1, S-2 | **TT block — Local DoD ✅** | sandbox sim | — (**Local DoD DONE** 2026-06-20: `designs/qspi_boot/`, copy-boot via on-chip bootloader ROM, clean banner + 2 mutants green; harden deferred to S-5; ADR D-016; `docs/work/12-qspi-boot.md`) |
| **S-4 — System verification** | full-chip sim boots RTOS + Spike co-sim + O-7 LEC (FPGA deferred/optional) | S-2, S-3 | **bench — Local DoD ✅** | sandbox sim | — (**Local DoD DONE** 2026-06-20: `designs/soc_rtos/`, FreeRTOS V11.1.0 + custom PicoRV32-IRQ-ABI port (ADR D-018); full-chip RTOS boot schedules 3 tasks, Spike lockstep clean, O-7 LEC equivalent; clean + Mutant A (sched) + Mutant B (LEC cex) + Spike-ISA mutant green; `docs/work/14-system-verification.md`. **FPGA leg deferred/optional per D-012**) |
| **S-5 — TT silicon: CPU subsystem** | harden core+QSPI subsystem to a TT multi-tile | S-1..S-3 | **TT block ✅ hardened + GL-boot ✅** | in-session harden + GL-sim | GL-sim boot ✅ (banner `TW-BOOT OK` cycle 17420; ROM-bake fix, D-017) |
| **S-6 — Low-power subset** | clock gating + WFI + CPU states | S-2 | **folded into S-2 ✅** | sandbox sim | — (**DONE** 2026-06-20: clock gating + WFI/deep-sleep in `designs/rv32_core/`, clean+2 S-6 mutants green; ICG signoff in `docs/work/11-rv32-core.md`) |

**Suggested order:** S-1 → S-2 → S-3 (build the computer) with **S-6 folded into S-2** (clock
gating + WFI alongside the core); **S-4 runs continuously** from the moment S-2 exists (the full
RTOS SoC's acceptance is sim/FPGA, so validate as you integrate); **S-5** hardens the CPU subsystem
to a TT multi-tile for the silicon functional-intent proof. **Caravel/full-chip is deferred (D-012
no-go)** — not in this roadmap's critical path.

---

## Arc S-1 — Memory: external QSPI (PSRAM + flash) controllers + a bus fabric

**Goal.** Build the **external-memory subsystem** (D-014): an on-chip **QSPI PSRAM controller** (RAM)
and **QSPI flash controller** (code), a small on-chip **boot ROM + scratch**, and a **Wishbone /
AXI-lite fabric** with a clean memory map — **no on-chip SRAM macros.**

**Why.** With RAM off-chip on QSPI PSRAM, the die shrinks to **TT-tapeable** (D-014) — that's the
whole reason the Caravel requirement (and its ~$15k) falls away (D-012). The core can't fetch or run
until there's a controller + bus to external memory, so this is still the first dependency — just
*external* now. Honest caveat: QSPI RAM is **serial/slow**; an I-cache is an optional later add.

**Scope (checklist).** *(Implemented in `designs/qspi_mem/`, work order
`docs/work/10-qspi-memory.md` — DONE 2026-06-20.)*
- [x] **QSPI PSRAM controller** + **QSPI flash controller** (single-lane SPI-mode;
      dual/quad later), each mapped into the memory map.
- [x] **Behavioral models** (cocotb) for an external QSPI PSRAM part and a SPI/QSPI NOR flash part.
- [x] Small on-chip **boot ROM + register-file scratch** (no SRAM macro).
- [x] A minimal **Wishbone (classic) fabric** + memory map (boot-ROM / scratch /
      flash-ctrl / PSRAM windows); map documented.
- [ ] *(Optional, deferred)* a small **I-cache / line buffer** for the slow QSPI path. **TODO.**

**Acceptance.** ✅ A **core-stub** host master reads/writes the **QSPI PSRAM model** and reads the
**QSPI flash model** through the fabric, with a documented memory map; the block **hardens clean to
a TT multi-tile** (8 tiles / declared 3×3, DRC 0 / LVS pass / antenna 0 / WNS 0 ns). The real
RISC-V master replaces the stub in S-2.

**Gate fixtures (the (clean, mutant) oracle).**
- *Clean:* a fabric round-trip cocotb test writes then reads every word of the **PSRAM model** → pass;
  a flash read returns the expected image bytes.
- *Mutant A (address-decode bug):* PSRAM/flash windows alias → the round-trip fails at the **first
  aliased address** (uses O-2's failing-cycle reporting).
- *Mutant B (QSPI command/timing bug):* controller issues the wrong opcode or mistimes the dummy
  cycles → the model returns garbage → **caught as a checked mismatch/timeout**, not a hang.

**Dependencies & blockers.** None upstream. Live harden runs in-session (host nix daemon). The new
risk is QSPI controller timing against the part models, not macro floorplanning.

**Ralph-loop framing.** `--completion-promise "QSPI PSRAM + flash controllers round-trip their part
models through a documented memory-mapped fabric and harden to a TT tile; clean/mutant gate pairs
green"`.

---

## Arc S-2 — Core + privileged infrastructure (the RTOS enabler)

**Goal.** Vendor a **PicoRV32 / VexRiscv-class** RV32IM core and add the **privileged
infrastructure an RTOS requires**: machine-mode traps/exceptions, the M-mode CSRs, a **CLINT**
(`mtime`/`mtimecmp` + software interrupt), and a **minimal PLIC** for peripheral interrupts.

**Why.** This is what makes "run an RTOS" *true*. Preemptive scheduling needs a timer interrupt
(`mtime`) and a trap path; peripheral-driven RTOS work needs external interrupts (PLIC). No
observability arc substitutes for this — it's missing capability, not missing visibility.

**Scope (checklist).** *(Implemented in `designs/rv32_core/`, work order
`docs/work/11-rv32-core.md` — Local DoD DONE 2026-06-20. Core = **PicoRV32**, ADR D-015.)*
- [x] Vendor the core (PicoRV32, RV32IM, **ISC**; provenance noted like the SERV order); wrap as a
      **Wishbone master** (`pico_wb_bridge` → `rv32_bus`) with an extended memory map.
- [x] **CLINT**: memory-mapped `mtime`/`mtimecmp`, machine timer + software interrupt.
- [x] **Traps**: M-mode vectored interrupt entry so the RTOS trap handler installs and fires. *(Via
      PicoRV32's IRQ ABI — `PROGADDR_IRQ` plays the role of `mtvec`; the standard CSR
      `mtvec/mepc/mcause/mstatus` path would require VexRiscv — see D-015's honest caveat.)*
- [x] **Minimal PLIC**: priority aggregator with claim/complete wiring peripheral IRQs (UART/timer/GPIO).
- [x] **GPIO** + a system **timer** + a **UART-RX**; all mapped into the memory map.
- [x] Fold in **S-6** clock gating + `WFI` (the core's idle path).

**Acceptance.** ✅ Bare-metal programs take a **timer interrupt** (CLINT) and an **external (UART)
interrupt** (PLIC) through the trap path; run from RAM; pass an **RV32IM directed ISA subset**
(riscv-tests subset / Spike lockstep is S-4). All clean + 4 mutant gate pairs green (SIM=icarus).

**Gate fixtures (the (clean, mutant) oracle).**
- *Clean:* `riscv-tests` (or the core's regression) pass; a timer-tick ISR increments a counter at
  the expected rate; a UART-RX IRQ wakes the handler.
- *Mutant A (wrong `mtvec` decode):* trap vectors to the wrong handler → ISR-counter test fails.
- *Mutant B (PLIC priority/claim bug):* two simultaneous IRQs → wrong one serviced; the
  two-IRQ fixture catches it.
- *ISA sub-gate:* run against **Spike lockstep** (S-4) — any architectural divergence is a
  first-divergence instruction, not a vague fail.

**Dependencies & blockers.** S-1 (memory to fetch/run from). Core choice locked (D-012).

**Ralph-loop framing.** `--completion-promise "PicoRV32/VexRiscv-class core takes timer + external
interrupts through traps/CLINT/PLIC, passes RV32IM ISA tests; clean/mutant gate pairs green"`.

---

## Arc S-3 — Boot from QSPI (flash → PSRAM, on-chip boot ROM)

**Goal.** Boot the SoC from **external QSPI flash into external QSPI PSRAM**: an on-chip **boot ROM**
copies the firmware image from QSPI flash to QSPI PSRAM (and jumps to it), with **XIP** (execute-in-
place from flash via a small cache) as a later option.

**Why.** There is **no on-chip flash or SRAM on the silicon path** (D-014) — code lives in external
QSPI flash, RAM in external QSPI PSRAM. Without a boot ROM + the S-1 controllers the chip has nothing
to run after reset. Copy-flash-to-PSRAM is the simplest correct first step; XIP is an optimization.

**Scope (checklist).** *(Implemented in `designs/qspi_boot/`, work order
`docs/work/12-qspi-boot.md` — Local DoD DONE 2026-06-20. Copy-boot via an on-chip
bootloader ROM in a new subsystem, ADR D-016.)*
- [x] **Boot ROM**: reset vector → read flash header → copy `.text`/`.data` from QSPI flash to QSPI
      PSRAM via the S-1 controllers → jump. *(`src/boot_rom.v` + bootloader `boot/boot.S`.)*
- [x] A linker script + image-builder so a firmware `.bin` lands in the flash model (S-1).
      *(`fw/app.ld`, `boot/bin2img.py`; committed boot-ROM hex + flash image under `test/`.)*
- [ ] (Later) **XIP** path + a tiny I-cache over the slow QSPI flash; defer until copy-boot is proven.
      **TODO — deferred; copy-boot proven first.**

**Acceptance.** ✅ From reset, the boot ROM copies a firmware image out of the **QSPI flash model**
into the **QSPI PSRAM model** and executes it (the banner `TW-BOOT OK\n` appears on UART-TX at the
expected cycle, GPIO DONE raised); the image flow is reproducible (committed hex/bin). Clean + both
mutants green (SIM=icarus). The TT-silicon harden is **Arc S-5** (S-3's bar is "boots in sim", D-012).

**Gate fixtures (the (clean, mutant) oracle).**
- *Clean:* a "hello" image in the flash model boots → UART banner appears at the expected cycle
  (O-2 waveform check).
- *Mutant A (copy length/offset bug):* boot ROM copies the wrong region → the banner is garbled /
  the jump faults; the boot test fails at the first wrong byte.
- *Mutant B (QSPI read mismatch):* controller issues the wrong opcode/dummy-cycle count → the flash
  model returns nothing; **timeout caught**, not a hang.

**Dependencies & blockers.** S-1 (both controllers), S-2. Behavioral flash + PSRAM models now; real
part choice at board time (D-014).

**Ralph-loop framing.** `--completion-promise "boot ROM copies firmware from the QSPI flash model to
the QSPI PSRAM model and runs it (UART banner); reproducible image flow; clean/mutant gate pairs
green"`.

---

## Arc S-4 — System verification: full-chip sim + Spike co-sim + FPGA prototype

**Goal.** Prove the *integrated system* runs an RTOS, with three complementary oracles:
**(a) full-chip RTL sim** booting a minimal RTOS, **(b) Spike instruction-lockstep co-sim** for ISA
correctness, and **(c) an FPGA prototype** that boots the RTOS at MHz — bridged to the ASIC netlist
by **LEC (O-7)**.

**Why.** Unit cocotb tests cannot catch integration, memory-map, interrupt-wiring, driver, or
firmware bugs — only a full-system boot does. And RTL-simulating an RTOS boot is *minutes of sim per
millisecond of boot*, so **FPGA is the practical way to iterate firmware/drivers/boot at speed**
(your instinct — correct).

**FPGA — what it buys and what it does NOT (kept honest).**
- ✅ Validates **function + firmware + integration + toolchain** at MHz; cheap, re-spinnable.
- ⚠️ Does **not** validate the ASIC physical implementation: timing closure at the ASIC clock,
  **SRAM-macro** real behavior/timing, clock-tree/CDC physical effects, DRC/LVS/antenna, power,
  IO/analog, real flash timing.
- ⚠️ **FPGA memory ≠ ASIC memory** — RAM maps to BRAM, "flash" to FPGA memory, so the exact memory
  subsystem you prove on FPGA is *not* the one you tape out (still needs gate-level sim + macro
  integration on the ASIC side).
- ⚠️ Different toolchain (Vivado/Quartus, or yosys+nextpnr for ECP5/iCE40) — MandalaThread is an
  ASIC-flow harness, so **FPGA is an adjacent, complementary tool**, not part of the closure loop.
- 🔗 **LEC (O-7) is the bridge**: it guarantees the RTL you proved on FPGA is logically the netlist
  you hand to the ASIC flow. *FPGA-green is not silicon-confidence on its own.*

**Scope (checklist).** *(Implemented in `designs/soc_rtos/`, work order
`docs/work/14-system-verification.md` — Local DoD DONE 2026-06-20. RTOS = FreeRTOS, ADR D-018.)*
- [x] A minimal **RTOS port** (FreeRTOS V11.1.0+, MIT; custom PicoRV32-IRQ-ABI port — D-018): linker
      script, board/portmacro, a **periodic timer task** (toggles GPIO at the tick rate) + a **UART
      task** (banner/console) + an **interrupt-driven task** (woken via a task notification).
- [x] A **full-chip cocotb bench** (`test_soc_rtos.py`) that loads the RTOS image and boots it via the
      S-3 QSPI flash→PSRAM copy flow to a known print + scheduled tasks.
- [x] **Spike lockstep co-sim** (`spike/`, `test_lockstep.py`): a standard-RV32IM program run on the
      core (PicoRV32 retire stream) and Spike, compared retire-by-retire; first-divergence instruction
      reported (O-3's first-divergence pattern at ISA granularity).
- [x] Wire **O-7 LEC** as the RTL↔netlist gate (`mandalathread lec` on `soc_rtos_bus`; committed yosys
      fixtures + pure-Python pytest in `tests/test_soc_rtos_lec.py`) so the sim-proven RTL == the
      synthesized netlist.
- [ ] *(Optional, deferred per D-012)* an **FPGA target** (recommended: ECP5 via yosys+nextpnr):
      core + fabric + BRAM-as-RAM + a flash image; boot the RTOS on hardware. **TODO — optional.**

**Acceptance (reconciled with D-012 — FPGA is optional).** D-012 accepts the full RTOS SoC as
*validated in **simulation** (+ **optional** FPGA)*, so the **required** S-4 acceptance is the three
sim/LEC oracles; FPGA is an explicit optional follow-on, **not** a gate:
- **Required:** the RTOS **boots and schedules ≥2 tasks** in **(a) full-chip RTL sim**; **(b) Spike
  instruction-lockstep** shows zero divergence over the boot+scheduler trace; and **(O-7) LEC** proves
  the sim-validated RTL == the synthesized netlist.
- **Optional follow-on (deferred):** **(c) an FPGA prototype** that boots the RTOS at MHz. Recommended
  path if pursued: an **ECP5** board via **yosys + nextpnr** (open toolchain, matches the harness
  ethos); LEC (O-7) remains the bridge from the FPGA-proven RTL to the TT netlist. *(FPGA does not
  validate the ASIC physical implementation — see the "FPGA — what it buys" note above; per D-012 it
  is not required for the goal.)*

**Status (2026-06-20): the required acceptance is met** — `designs/soc_rtos/` boots FreeRTOS from QSPI
flash→PSRAM and schedules 3 tasks in full-chip sim, Spike lockstep is clean over 1305 instructions,
and O-7 LEC proves `soc_rtos_bus` RTL == netlist. The FPGA leg is **deferred/optional** (D-012).

**Gate fixtures (the (clean, mutant) oracle).** *(All green 2026-06-20; observed in **sim** — FPGA is
the optional follow-on, D-012.)*
- *Clean:* RTOS boots, the periodic task toggles a GPIO at the timer rate, the UART task prints, the
  worker task wakes via a notification → all observed in full-chip sim; Spike lockstep zero divergence
  over 1305 instructions; O-7 LEC `soc_rtos_bus` RTL == netlist.
- *Mutant A (scheduler/timer wiring bug — `MUTANT_SCHED`):* the CLINT machine-timer interrupt is
  dropped from the core's irq bus → the periodic task never preempts → the GPIO-toggle gate fails
  (catches a CLINT/interrupt integration bug a unit test poking the CLINT regs would miss).
- *Mutant B (RTL≠netlist):* a swapped decode gate in the netlist → **O-7 LEC returns a distinguishing
  counterexample** (proves the RTL↔netlist bridge actually guards).
- *Spike sub-gate (ISA mutant):* the core's hardware divider is removed (`ENABLE_DIV=0`) → it traps on
  the first `divu` → the lockstep reports the **first-divergence instruction** (not a vague fail).

**Dependencies & blockers.** S-2, S-3. **FPGA toolchain + a board are a new capability** (separate
from the ASIC flow); pick the board early. This is the arc most worth front-loading.

**Ralph-loop framing.** Loop the sim + Spike + LEC halves (the FPGA leg is deferred/optional, D-012).
`--completion-promise "RTOS boots + schedules ≥2 tasks in full-chip sim; Spike lockstep clean; O-7 LEC
equivalent RTL↔netlist; clean/mutant gate pairs green (FPGA leg deferred/optional per D-012)"`.

---

## Arc S-5 — TT silicon: harden the CPU subsystem to a Tiny Tapeout multi-tile

**Goal.** Harden the **core + QSPI flash/PSRAM controllers + minimal peripherals** subsystem to a
**Tiny Tapeout multi-tile** and submit it — the **real-silicon proof of the cores' functional
intent** (D-012/D-014), at TT cost.

**Why.** With RAM/flash off-chip on QSPI (D-014), the silicon-bound design is just a core + two QSPI
controllers + UART/GPIO — small enough for a **TT multi-tile**, no full-chip harness, no on-chip SRAM
macros. **Caravel/full-chip is deferred (D-012 no-go)** — sim+FPGA (S-4) already validate the full
RTOS SoC; TT silicon only has to prove the *core* runs from external memory in real silicon.

**Scope (checklist).** *(S-5 — work order `docs/work/13-tt-silicon-subsystem.md`. Signoff DONE +
**GL-boot DONE**, 2026-06-20 — the ROM-bake GL-boot blocker is closed, see D-017.)*
- [x] Assemble the subsystem (S-1 controllers + S-2 core + S-3 boot ROM + UART/GPIO) on the
      `tt_um_*` interface; route QSPI flash/PSRAM signals to the TT `uio` pins. *(The S-3 top
      `tt_um_qspi_boot` is the assembly target per D-016; pin-mux documented in work order 13.)*
- [x] Harden to a **TT multi-tile** clean signoff (DRC0/LVS/antenna0/WNS 0); measure the tile count.
      **MEASURED: 25 tiles (5×5), DIE 800×500 µm, 52.75% util, 73 084 inst, 0 macros (D-014)**
      (boot-fixed re-harden, 2026-06-20).
- [x] Tile-fit check at the measured tile count (`fits_tt_tile(400000, 25)` True; tile-overflow
      Mutant A fails loudly at <25). **GL-sim boot of the QSPI-flash image: ✅ DONE** — the hardened
      netlist boots in gate-level sim (Verilator `--x-initial 0`), emitting the UART banner
      `TW-BOOT OK` at cycle 17420 with GPIO DONE raised — the **same oracle** that gates the RTL
      run. The earlier "traps immediately" blocker was a synthesized-ROM-bake bug (the zero-init loop
      overrode `$readmemh`, baking an all-zero ROM → illegal first instruction); fixed in
      `src/boot_rom.v`, see D-017.
- [x] `mandalathread tt-submit` the subsystem → bundle produced (no warnings). **Precheck green on
      GitHub-hosted CI is the outward-facing human follow-up** (no external push without authz).

**Acceptance.** The CPU subsystem hardens clean to a TT multi-tile, **boots the QSPI-flash image in
gate-level sim**, fits the measured tiles, and produces a TT-submission bundle (precheck green).
(Physical bring-up of that tile on returned silicon is the functional-intent proof.)

**Gate fixtures (the (clean, mutant) oracle).**
- *Clean:* GL-sim boots the same image as S-4 (UART banner); DRC0/LVS/antenna0; precheck green.
- *Mutant A (tile overflow):* the subsystem exceeds the declared tiles → **`fits_tt_tile` fails
  loudly**, not a late placement abort.
- *Mutant B (QSPI pin-mux misroute):* a flash/PSRAM signal mis-mapped to the wrong `uio` pin → GL sim
  fails to fetch from flash; caught before submission.

**Dependencies & blockers.** S-1..S-3 (and ideally S-4 sim-green first). Live TT-multi-tile harden
runs in-session (host nix daemon); the only spend is the TT tile (~$150–300), not a full-chip run.

**Ralph-loop framing.** Loop assemble + harden + GL-sim + tt-submit; the physical submission is a
human step. `--completion-promise "CPU subsystem hardens clean to a TT multi-tile, boots the QSPI
image in GL sim, fits its tiles, tt-submit bundle precheck-green; clean/mutant gate pairs green"`.

---

## Arc S-6 — Low-power subset: clock gating + WFI + CPU states *(fold into S-2)*

**Goal.** Implement the **clock-domain CPU power states** the open flow supports (D-013): clock
gating, **`WFI`/sleep as an architectural clock gate**, per-peripheral clock enables, and a
**stopped-clock deep-sleep with wake-on-interrupt** — software-visible to the RTOS idle hook.

**Why.** This is the *achievable, honest* version of "power handling / CPU states." It gives a
legitimate RTOS power story (*active → clock-gated idle → deep sleep → wake on timer*) without
promising the multi-rail power-gating/retention the open flow can't deliver (D-013, out of scope).

**Scope (checklist).** *(Folded into S-2; implemented in `designs/rv32_core/`
(`clkgate.v`, `pwrmgt.v`), work order `docs/work/11-rv32-core.md` — DONE 2026-06-20.)*
- [x] Clock-gate the core on `WFI`; resume on any pending interrupt. *(`clkgate.v` ICG latch; the WFI
      doorbell is the `pwrmgt` SLEEP write so the vendored core stays unmodified.)*
- [x] Per-peripheral **clock-enable** registers (`pwrmgt` CLKEN, software gates idle blocks).
- [x] A **deep-sleep** state that stops the core clock entirely, woken by a timer/GPIO interrupt
      (observed on `core_asleep` — ~242 cycles gated, then wake).
- [ ] Confirm OpenROAD **ICG insertion** keeps the gated design clean through signoff. *(In the
      harden run — see `docs/work/11-rv32-core.md`.)*

**Acceptance (mirrors D-013).** ✅ The idle hook drives WFI → a **clock-gated state** (`core_asleep`
asserted in RTL sim), with observable active↔sleep transitions and correct wake on a timer interrupt;
two S-6 mutants (wake-gated-off, gate-inverted) caught. Gate-level confirmation rides the harden run.

**Gate fixtures (the (clean, mutant) oracle).**
- *Clean:* idle hook → core clock toggles cease in the gated region (GL-sim/VCD shows the gate);
  timer IRQ wakes within spec.
- *Mutant A (wake path gated off):* the wake interrupt is also gated → the core never wakes; the
  wake-latency gate fails (catches a fatal "sleep forever" bug).
- *Mutant B (gate enable inverted):* clock runs when it should stop → no power state; the
  toggle-ceases assertion fails.

**Dependencies & blockers.** S-2 (the core's idle path). None beyond D-013's scope.

**Ralph-loop framing.** `--completion-promise "WFI/clock-gating CPU states (active/idle/deep-sleep)
with correct wake-on-interrupt, clean through signoff; clean/mutant gate pairs green"`.

---

## Sequencing, scope honesty & the final test

- **Build the computer first:** S-1 (external QSPI memory) → S-2 (core + interrupts, with S-6 folded
  in) → S-3 (QSPI boot). These run in-session (host nix daemon) on TT-scale blocks.
- **Validate the *full* SoC in sim/FPGA:** S-4 starts the moment S-2 exists — full-chip sim + Spike +
  FPGA in parallel with integration. **The full RTOS SoC's acceptance is sim/FPGA, not silicon**
  (D-012). FPGA is high-leverage but functional-only — LEC (O-7) is the bridge to the TT netlist.
- **Prove the core in TT silicon:** S-5 hardens the **core + QSPI subsystem to a TT multi-tile**
  (~$150–300). **Caravel/full-chip is deferred (D-012 no-go)** — revisit only if budget/goal change
  (ChipFoundry data in D-012 + memory `chipfoundry-caravel-shuttle`).
- **Honest scope boundaries:** **both flash and RAM are off-chip on QSPI** (D-014) — no on-chip SRAM
  macros on the silicon path; **QSPI RAM is slow, so RTOS-at-speed is a sim/FPGA story**, not the TT
  proof. Power is the **clock-domain subset** only (D-013 — no power-gating/retention).
- **Two acceptance levels (D-012):** the **full RTOS SoC** is *accepted in simulation (+FPGA)*; the
  **silicon proof** is a *TT CPU-subsystem tile that boots from external QSPI in real silicon*,
  confirming the cores' functional intent. Neither requires a full-chip tapeout.

All arcs honor the standing invariants (structured surfaces over log-scraping, conservative
guard-checked changes, branch → PR → human merge, declare — don't fake — any verified blocker) and
the **(clean, mutant) oracle** gate discipline from
[`observability-roadmap.md`](observability-roadmap.md).
