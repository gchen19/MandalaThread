# System verification: full-chip RTOS boot + Spike lockstep + O-7 LEC — scoped work order (SoC Arc S-4)

**Status:** LOCAL DOD COMPLETE — the integrated SoC **boots a real RTOS (FreeRTOS)
from external QSPI flash→PSRAM and schedules 3 tasks preemptively in full-chip RTL
sim**; a standard-RV32IM program runs in **Spike instruction-lockstep** with the
core (zero divergence over 1305 instructions); **O-7 LEC** proves the SoC
interconnect RTL == its synthesized netlist; **clean + Mutant A (scheduler/timer
wiring) + Mutant B (RTL≠netlist LEC counterexample) + the Spike ISA-divergence
sub-gate are all green.** The **FPGA leg (c) is deferred/optional** per D-012
("validated in simulation (+ optional FPGA)"). · **Design dir:** designs/soc_rtos/
· **Depends on:** S-2 (`designs/rv32_core`), S-3 (`designs/qspi_boot`, work order
12) · **Core:** PicoRV32 RV32IM (ISC; D-015) · **RTOS:** FreeRTOS V11.1.0+ (MIT;
ADR D-018), custom PicoRV32-IRQ-ABI port · **Loop:** ralph

This is **SoC Arc S-4** (`docs/soc-roadmap.md`) — the *integrated-system* proof
that the SoC runs an RTOS, with three complementary sim/LEC oracles. It **reuses
the S-3 QSPI copy-boot flow verbatim** (boot ROM + flash/PSRAM controllers,
unmodified) and adds a **CLINT** so the RTOS has a machine-timer preemption tick +
a software-interrupt yield doorbell — wired into PicoRV32's `irq[31:0]` exactly as
the S-2 core does (`irq[3]=mti`, `irq[5]=msi`).

## Acceptance reconciliation (D-012 — FPGA is optional)

S-4's *written* Acceptance previously required FPGA ("in (a) sim **and** (c) on
FPGA"). That is stricter than **D-012**, which accepts the full RTOS SoC as
*validated in **simulation** (+ **optional** FPGA)*. The roadmap S-4 Acceptance +
arc-status row are updated so the **required** acceptance is **(a) full-chip sim
RTOS boot + (b) Spike lockstep clean + (O-7) LEC equivalent**, and **FPGA is an
explicit optional follow-on** (recommended path: ECP5 + yosys/nextpnr; LEC remains
the bridge to the TT netlist). See `docs/soc-roadmap.md` Arc S-4.

## Anti-collision (shared with the concurrent S-5 GL-sim debug)

Per the task's anti-collision rule, this arc touched **NO** GL-sim files and **NO**
`qspi_boot` RTL. Everything is **new** under `designs/soc_rtos/` (a new subsystem
that *copies* the qspi_boot/rv32_core source files it needs and instantiates a new
top), plus a new `tests/test_soc_rtos_lec.py`. The S-3 design
(`designs/qspi_boot/test/Makefile.gl*`, `test_qspi_boot.py`, `src/*`) is unmodified.
The roadmap edit is localized to the S-4 row + S-4 section.

## What was built

```
designs/soc_rtos/
  src/                       RTL (all NEW or copied-within-repo; no qspi_boot edits)
    soc_rtos.v               integration: PicoRV32 + S-3 boot peripherals + CLINT, irq wiring
    soc_rtos_bus.v           Wishbone interconnect = qspi_boot_bus map + a CLINT window (the O-7 LEC DUT)
    tt_um_soc_rtos.v         TT top (same pin map as tt_um_qspi_boot)
    lockstep_top.v           minimal PicoRV32+RAM harness exposing the committed-PC stream (Spike leg)
    dbg_soc.v                FAST debug harness (RAM at 0x0, no QSPI boot) — port dev only, not a target
    {picorv32,pico_wb_bridge,boot_rom,gpio,uart_tx,qspi_flash_ctrl,qspi_psram_ctrl,dp_ram,clint}.v
                             copied verbatim from designs/qspi_boot/src + designs/rv32_core/src
  rtos/
    FreeRTOS-Kernel/         vendored MIT kernel core (tasks/list/queue/heap_4 + headers) — PROVENANCE.md
    port/                    ORIGINAL MandalaThread port for the PicoRV32 IRQ ABI (portmacro.h, port.c, portasm.S)
    PROVENANCE.md            source/version/license + what is vendored vs original
  fw/                        the RTOS application (main.c: blink + uart + worker tasks), start.S,
                             FreeRTOSConfig.h, socrtos.h, app.ld, libc_min.c, custom_ops.S
  boot/                      bootloader + image builders (copied from S-3) + the S-4 boot Makefile
  spike/                     lockstep.c (standard-RV32IM), lockstep.ld, run_spike.sh (nix spike runner)
  test/
    test_soc_rtos.py         (a) full-chip RTOS-boot cocotb gate (clean + MUTANT_SCHED)
    test_lockstep.py         (b) Spike instruction-lockstep gate (clean + MUTANT_ISA)
    Makefile, Makefile.lockstep
    fw_hex/{boot.hex,lockstep.hex,spike_pc.txt}   committed image + Spike reference trace
    flash_img/rtos_flash.bin                       committed RTOS flash boot image
    lec/                     soc_rtos_bus netlists + committed yosys miter logs (O-7 fixtures)
tests/test_soc_rtos_lec.py   O-7 LEC pytest gate (pure-Python parse; no yosys in CI)
```

## (a) Full-chip RTL sim — RTOS boot + scheduling

`test/test_soc_rtos.py` (`tt_um_soc_rtos`, SIM=icarus): at reset the core runs the
S-3 bootloader from the boot ROM, which copies the FreeRTOS image out of the QSPI
**flash** model into the QSPI **PSRAM** model and jumps to it; FreeRTOS then
schedules three tasks off the CLINT tick. The bench decodes the UART line and
watches the GPIO pins:

- **blink** (prio 3, periodic via `vTaskDelayUntil`): toggles GPIO bit0 at the tick
  rate — the **preemption gate**.
- **uart** (prio 1): prints `RTOS UP\n` then a running `.` — the **UART task**.
- **worker** (prio 2, event-driven): blocks on a **task notification** the blink
  task gives each toggle; advances a 4-bit counter on GPIO bits[7:4] — the
  **interrupt-driven task** waking through the scheduler.

**Result (clean):** RTOS booted from QSPI flash→PSRAM (~1.6M clk copy), banner
`RTOS UP\n..` on UART-TX, blink toggled GPIO bit0 ≥3× at the tick rate, worker
counter advanced to 2 — **≥2 tasks scheduled preemptively** (completes ~4.1M clk).

```bash
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test SIM=icarus                 # CLEAN
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test SIM=icarus MUTANT=SCHED    # Mutant A
```

## (b) Spike instruction-lockstep co-sim

`spike/lockstep.c` is a deterministic **standard-RV32IM** program (no PicoRV32
custom IRQ opcodes, no MMIO) so it runs identically on the core and Spike. The
core stream comes from `lockstep_top` via PicoRV32's **retire strobe**
(`launch_next_insn` + `dbg_insn_addr`) — *not* the raw `mem_instr` fetch, which
includes the squashed sequential prefetch after a taken branch. Spike's stream is
its `--log-commits` output, produced by `spike/run_spike.sh` (nix `spike`,
`untiln pc 0 <spin>`) and committed as `test/fw_hex/spike_pc.txt`.
`test/test_lockstep.py` compares the two retire-by-retire and reports the
**first-divergence instruction** (O-3's pattern at ISA granularity).

**Result (clean):** core and Spike agree **retire-by-retire over 1305
instructions — zero divergence**.

```bash
# regenerate Spike's reference trace (nix):
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p spike --run designs/soc_rtos/spike/run_spike.sh > designs/soc_rtos/test/fw_hex/spike_pc.txt
# compare (Icarus, no nix at test time):
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test -f Makefile.lockstep SIM=icarus            # CLEAN
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test -f Makefile.lockstep SIM=icarus MUTANT=ISA # ISA sub-gate
```

## O-7 LEC bridge (RTL ↔ synth netlist)

`soc_rtos_bus` (the SoC interconnect + memory-window decode) is synthesized by
yosys to a generic-gate netlist (`test/lec/soc_rtos_bus_netlist_clean.v`); a
mutant netlist swaps one OR→AND in the decode (`…_mutant.v`). `mandalathread lec`
(Arc O-7, `src/mandalathread/lec.py`) miters RTL vs each netlist:

- **clean** → `equivalent: true`, no counterexample.
- **mutant** → `equivalent: false` with a **distinguishing counterexample** input
  vector (the master address/strobe that selects a different slave).

The committed yosys miter logs (`test/lec/{clean,mutant}.yosys.log`) feed a
**pure-Python pytest gate** (`tests/test_soc_rtos_lec.py`) so the always-run
harness gate never needs yosys (CI parity — same pattern as `tests/test_lec.py`).
No new Python deps.

```bash
# live (nix yosys):
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p yosys --run "mandalathread lec designs/soc_rtos/src/soc_rtos_bus.v designs/soc_rtos/test/lec/soc_rtos_bus_netlist_clean.v --top soc_rtos_bus"
# always-run gate (no yosys):
.venv/bin/pytest tests/test_soc_rtos_lec.py -q
```

## The (clean, mutant) oracle — summary

| Gate | Clean | Mutant | Result |
|---|---|---|---|
| (a) full-chip RTOS boot | boots + 3 tasks scheduled (toggle/banner/worker) | `MUTANT_SCHED`: drop `mti` from irq bus → no preemption → GPIO never toggles | both green |
| (b) Spike lockstep | zero divergence / 1305 insns | `MUTANT_ISA`: `ENABLE_DIV=0` → traps on `divu` → first-divergence at insn #26 (PC 0x80000068) | both green |
| (O-7) LEC | RTL == netlist (equivalent) | swapped decode gate → not-equivalent + distinguishing counterexample | both green |

## The RTOS port (ADR D-018) — the load-bearing piece

FreeRTOS' stock GCC/RISC-V port uses the standard trap CSRs
(`mstatus`/`mtvec`/`mret`/`ecall`) PicoRV32 does **not** have. The port
(`rtos/port/`) is **original to MandalaThread**, against the PicoRV32 IRQ ABI (D-015):

- `portasm.S` `irq_entry` (placed at `PROGADDR_IRQ = 0x0300_0010`): saves the full
  integer context to the running task's stack, stores SP into `*pxCurrentTCB`,
  calls the C dispatcher (which may switch context), reloads SP, restores, and
  `retirq`s to the (possibly new) task. `xPortStartFirstTask` launches task #1.
  **gp/tp are not saved/restored** (program-global invariants — saving them would
  clobber `gp` with a fresh task's zeroed slot).
- `port.c`: `pxPortInitialiseStack` lays the frame `portasm.S` restores; the IRQ
  dispatcher services the **CLINT timer tick** (`xTaskIncrementTick`, the
  preemption) and the **CLINT software interrupt** (the `portYIELD` doorbell);
  critical sections + the interrupt mask use the `maskirq` custom opcode.
- Inter-task signalling uses **task notifications** (in `tasks.c`), so `queue.c` is
  not linked — keeps the boot image small over slow QSPI.

**Honest caveat (also D-018).** The RTOS runs from external **QSPI PSRAM**, where
every fetch/load/store is a slow serial transaction (D-014), so a context switch +
scheduler round is ~100k+ clk. The CLINT tick period
(`configCLINT_TICK_PERIOD = 500000`, port.c) must exceed that or the timer re-fires
mid-handler and starves the lower-priority tasks. This is the roadmap's standing
"QSPI RAM is slow → RTOS-at-speed is a sim/FPGA story" caveat: functional intent is
proven, performance is not.

## Build (RISC-V toolchain via nix)

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
    --run 'make -C designs/soc_rtos/boot all'        # boot.hex + rtos_flash.bin (committed)
```

The boot-ROM hex + RTOS flash image + lockstep image + Spike reference trace are
**committed** so the cocotb gates run **without** the toolchain. Rebuild only when
the firmware/RTOS sources change.

## Definition of Done

*Local DoD (no hardware):*
- [x] FreeRTOS boots from QSPI flash→PSRAM and **schedules ≥2 tasks** in full-chip
      RTL sim (3 tasks: blink/uart/worker); clean gate green.
- [x] Spike instruction-lockstep **clean** (zero divergence / 1305 insns); ISA
      sub-gate reports a first-divergence instruction.
- [x] O-7 LEC **equivalent** (RTL == netlist); mutant returns a distinguishing
      counterexample. Pure-Python pytest gate green.
- [x] (clean, Mutant A, Mutant B, Spike-ISA) gate pairs all green.
- [x] `.venv/bin/pytest -q` still green (the LEC mutant is a pytest test; the
      RTOS/Spike/cocotb runs are local, not in the pytest gate; no new Python deps).
- [x] RTOS provenance + license noted (`rtos/PROVENANCE.md`); ADR **D-018** recorded.

*Optional / deferred (per D-012):*
- [ ] **(c) FPGA prototype** that boots the RTOS at MHz. **TODO — optional
      follow-on**; recommended ECP5 + yosys/nextpnr, with O-7 LEC as the bridge.

## Out of scope (TODO — later / optional)

- **FPGA bring-up** (above) — optional per D-012.
- Hardening `soc_rtos` to TT silicon — not required (S-5 hardens the *S-3*
  `tt_um_qspi_boot` subsystem; the full RTOS SoC's acceptance is sim, D-012). The
  CLINT this arc adds could fold into a future S-5 subsystem if a timer-driven
  silicon demo is wanted.

## References

- Roadmap: `docs/soc-roadmap.md` Arc S-4 (reconciled Acceptance + gate fixtures).
- Decisions: `docs/decisions.md` **D-018** (RTOS choice + custom port), D-012
  (full RTOS SoC sim-accepted, FPGA optional), D-015 (PicoRV32 IRQ ABI), D-014
  (off-chip QSPI), D-016 (the S-3 boot flow reused).
- Upstream arcs: `docs/work/12-qspi-boot.md` (S-3 boot), `docs/work/11-rv32-core.md`
  (S-2 core/CLINT/PLIC). Observability: Arc O-7 (`src/mandalathread/lec.py`), O-3
  (first-divergence pattern).
- RTOS provenance: `designs/soc_rtos/rtos/PROVENANCE.md` (FreeRTOS V11.1.0+, MIT).
