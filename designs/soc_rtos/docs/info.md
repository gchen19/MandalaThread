# tt_um_soc_rtos — SoC Arc S-4 system verification

## How it works

`tt_um_soc_rtos` is the integrated-system proof that the PicoRV32 SoC runs an RTOS.
At reset the core runs the S-3 first-stage bootloader from the on-chip boot ROM,
which copies a **FreeRTOS** image out of the external **QSPI flash** model into the
external **QSPI PSRAM** model and jumps to it (the S-3 copy-boot flow, reused
verbatim — D-016). The SoC adds a **CLINT** (machine timer + software interrupt)
beyond the S-3 peripherals, wired into PicoRV32's IRQ lines (`irq[3]=mti` timer
tick, `irq[5]=msi` yield doorbell — the same assembly as the S-2 core).

FreeRTOS (V11.1.0+, MIT) runs on a **custom PicoRV32-IRQ-ABI port** (ADR D-018):
the stock RISC-V port uses standard trap CSRs (`mstatus`/`mtvec`/`mret`) PicoRV32
does not implement (D-015), so the context-switch trampoline, tick handler and
critical sections are written against PicoRV32's `maskirq`/`setq`/`getq`/`retirq`
custom opcodes + the CLINT.

The booted RTOS schedules three tasks:
- **blink** (highest priority, periodic on the timer tick): toggles `uo[0]` at the
  tick rate — the preemption heartbeat.
- **uart**: prints `RTOS UP\n` then a running `.` on `uio[5]` — the console task.
- **worker** (event-driven): blocks on a task notification the blink task gives
  each toggle and advances a counter on `uo[7:4]` — an interrupt-driven task.

## How to test

This is a **simulation/verification** subsystem (D-012: the full RTOS SoC is
accepted in sim). Three gates (Icarus, no nix at test time):

```bash
# (a) full-chip RTOS boot + scheduling (clean + the timer-wiring mutant)
make -C designs/soc_rtos/test SIM=icarus
make -C designs/soc_rtos/test SIM=icarus MUTANT=SCHED
# (b) Spike instruction-lockstep (clean + the ISA-divergence sub-gate)
make -C designs/soc_rtos/test -f Makefile.lockstep SIM=icarus
make -C designs/soc_rtos/test -f Makefile.lockstep SIM=icarus MUTANT=ISA
# (O-7) RTL<->netlist LEC, always-run pytest gate
pytest tests/test_soc_rtos_lec.py -q
```

See `docs/work/14-system-verification.md` for the full work order.

## External hardware

Behavioral cocotb models of an external **QSPI NOR flash** (the RTOS image) and an
external **QSPI PSRAM** (the RTOS's RAM) on the shared QSPI bus (`uio[4:0]`). On a
real board these are off-chip QSPI parts (D-014 — no on-chip SRAM macro). The FPGA
prototype (boots the RTOS at MHz) is an **optional follow-on** (D-012), not built
here.
