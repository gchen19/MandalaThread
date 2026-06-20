<!--- # SoC Arc S-2 + S-6: RV32 core + privileged interrupt infrastructure --->

## How it works

A **PicoRV32 RV32IM** core is wrapped as a Wishbone master and given the
privileged infrastructure an RTOS needs:

- a **CLINT** (`mtime`/`mtimecmp` machine timer + `msip` software interrupt) — the
  preemption tick;
- a **minimal PLIC** that aggregates the UART / system-timer / GPIO interrupt lines
  into the core's external-interrupt line, with per-source priority and a
  claim/complete handshake so an ISR learns which source fired;
- **GPIO**, a **system timer**, and a **UART receiver** peripheral;
- **WFI / deep-sleep clock gating** (S-6): the firmware idle hook writes a sleep
  request and the core's clock is gated off until an interrupt wakes it.

The core runs firmware preloaded into an on-chip flop RAM (no SRAM macro — D-014;
on the silicon path code/RAM move to external QSPI). The interrupts reach the core
over PicoRV32's IRQ lines (`irq[3]`=timer, `irq[4]`=PLIC external, `irq[5]`=soft);
PicoRV32 vectors to its IRQ entry with the pending bitmap in a custom q-register
(ADR D-015 — this is PicoRV32's IRQ ABI, not the standard RISC-V CSR trap path).

## How to test

Build the firmware (RISC-V toolchain via nix) into hex, then run the cocotb gate:

```
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
    --run 'make -C designs/rv32_core/fw all'
make -C designs/rv32_core/test SIM=icarus FW=isa_test     # RV32IM ISA subset
make -C designs/rv32_core/test SIM=icarus FW=timer_isr    # CLINT timer-tick ISR
make -C designs/rv32_core/test SIM=icarus FW=uart_irq     # UART-RX IRQ wakes handler
make -C designs/rv32_core/test SIM=icarus FW=two_irq      # PLIC priority arbitration
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep    # WFI clock gating + wake
```

Each program reports on the GPIO output pins (`uo_out`): bit 7 = DONE, bits[6:0] =
result. Mutant variants (`MUTANT=MTVEC|PLIC|WAKE_GATED|GATE_INVERT`) inject a
single fault and the testbench asserts it is caught.

## Pinout

- `ui[0]` = UART RX; `ui[7:1]` = GPIO inputs `[6:0]`.
- `uo[7:0]` = GPIO outputs (firmware results).
- `uio[0]` = `core_asleep` (S-6 clock-gated status), `uio[1]` = `trap`,
  `uio[2]` = GPIO input `[7]`, `uio[7:3]` = `gpio_oe[4:0]` mirror.
