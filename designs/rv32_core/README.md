# tt_um_rv32_core — RV32 core + privileged infra (SoC Arc S-2 + S-6)

The RTOS-enabling core arc (`docs/soc-roadmap.md` Arcs **S-2** and **S-6**, work
order `docs/work/11-rv32-core.md`): a **PicoRV32 RV32IM** core wrapped as a
Wishbone master, surrounded by the **privileged interrupt infrastructure an RTOS
needs** — a **CLINT** (machine timer + software interrupt), a **minimal PLIC**
(priority aggregator with claim/complete) for peripheral IRQs, **GPIO**, a
**system timer**, and a **UART receiver** — plus **WFI / deep-sleep clock gating**
(S-6). Firmware runs from an on-chip flop RAM (no SRAM macro, D-014; on the
silicon path code/RAM move to external QSPI, Arc S-3/S-5).

Core choice (PicoRV32 vs VexRiscv) and the trap-model trade-off are recorded in
**ADR D-015** (`docs/decisions.md`); vendored-core provenance/license in
`src/picorv32/PROVENANCE.md`.

## Blocks

- **`picorv32`** (vendored, ISC) — the RV32IM core, configured `ENABLE_MUL`/
  `ENABLE_DIV` (M extension) + `ENABLE_IRQ` (vectored traps). Unmodified.
- **`pico_wb_bridge`** — adapts PicoRV32's native valid/ready memory interface to
  a Wishbone B4 (classic) master: one native access → one single-cycle WB access.
- **`rv32_bus`** — single-master WB interconnect + the SoC memory map (below).
- **`dp_ram`** — on-chip 4 KiB flop RAM holding the firmware (`$readmemh`, no SRAM
  macro). Byte-enabled, single-cycle ack.
- **`clint`** — Core-Local Interruptor, SiFive layout: `mtime`/`mtimecmp` (machine
  timer interrupt) + `msip` (machine software interrupt).
- **`plic`** — minimal Platform-Level Interrupt Controller: per-source priority +
  enable, a pending bitmap, and a claim/complete register that returns the
  highest-priority pending+enabled source. Aggregates UART/timer/GPIO IRQs into the
  core's external-interrupt line.
- **`gpio`** — 8-bit GPIO with per-pin direction, input-change interrupt.
- **`mtimer`** — general-purpose system timer (down-counter, terminal-count IRQ).
- **`uart_rx`** — 8N1 UART receiver with an RX-ready interrupt.
- **`pwrmgt`** — power-management registers: per-peripheral clock enables + the
  deep-sleep (WFI) request (S-6 software side).
- **`clkgate`** — the WFI / deep-sleep **clock gate**: an ICG latch that stops the
  core clock on a sleep request and reopens it on any pending interrupt. OpenROAD
  maps it to a sky130 ICG cell at signoff.

## Memory map

| Window | Base | Slave | Notes |
|---|---|---|---|
| RAM | `0x0000_0000` | `dp_ram` | firmware code+data; reset @ 0x0, IRQ vector @ 0x10 |
| GPIO | `0x1000_0000` | `gpio` | DIR/OUT/IN/IEN/ISTAT |
| Timer | `0x1001_0000` | `mtimer` | CTRL/RELOAD/COUNT/STATUS |
| UART-RX | `0x1002_0000` | `uart_rx` | DATA/STATUS/CTRL |
| PwrMgt | `0x1003_0000` | `pwrmgt` | CLKEN / SLEEP (S-6) |
| PLIC | `0x0C00_0000` | `plic` | priority / pending / enable / claim |
| CLINT | `0x1100_0000` | `clint` | msip / mtimecmp / mtime |

## Interrupts

The CLINT machine-timer (`mti`), the PLIC external line (`eip`), and the CLINT
software interrupt (`msi`) are routed to PicoRV32 `irq[3]`, `irq[4]`, `irq[5]`
respectively. PicoRV32 vectors to `PROGADDR_IRQ` (0x10) with the pending-IRQ
bitmap in custom q-register `q1`; the firmware trap stub (`fw/start.S`) saves
context, calls `irq(regs, irqs)`, and `retirq`s. **Note (ADR D-015):** PicoRV32
uses its own IRQ ABI, not the standard RISC-V CSR `mtvec`/`mcause` path — the
CLINT/PLIC are standard memory-mapped blocks, only the delivery to the core uses
PicoRV32's lines.

## Firmware

`fw/` holds the bare-metal test programs (C + a small `start.S`), built by the
RISC-V toolchain into `$readmemh` hex committed under `test/fw_hex/`, so the cocotb
gate runs **without** a toolchain:

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
    --run 'make -C designs/rv32_core/fw all'
```

Each program surfaces its result on the GPIO output pins (`uo_out`): bit7 = DONE,
bits[6:0] = result. Programs: `isa_test` (RV32IM subset), `timer_isr` (CLINT
tick ISR), `uart_irq` (UART-RX IRQ), `two_irq` (PLIC priority), `wfi_sleep` (S-6).

## Testbench — the (clean, mutant) oracle

`test/test_rv32_core.py` runs real firmware on the core. `FW` selects the program,
`MUTANT` the single-fault variant:

```bash
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/rv32_core/test SIM=icarus FW=isa_test
make -C designs/rv32_core/test SIM=icarus FW=timer_isr
make -C designs/rv32_core/test SIM=icarus FW=timer_isr MUTANT=MTVEC      # wrong vector
make -C designs/rv32_core/test SIM=icarus FW=uart_irq
make -C designs/rv32_core/test SIM=icarus FW=two_irq
make -C designs/rv32_core/test SIM=icarus FW=two_irq   MUTANT=PLIC       # priority bug
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep MUTANT=WAKE_GATED  # sleep forever
make -C designs/rv32_core/test SIM=icarus FW=wfi_sleep MUTANT=GATE_INVERT # gate inverted
mandalathread verify designs/rv32_core/test/results.xml
```

- **Clean:** isa_test passes the RV32IM subset; the timer ISR counts 5 ticks; a
  UART byte raises a PLIC IRQ that wakes the handler; two simultaneous IRQs service
  the higher-priority TIMER first; WFI clock-gates the core (observed on
  `core_asleep`) and a timer IRQ wakes it.
- **Mutant MTVEC** (wrong IRQ vector): the timer ISR never runs → no-DONE timeout.
- **Mutant PLIC** (claim picks lowest id, not highest priority): two_irq services
  the UART (id 1) instead of the TIMER (id 2) — caught.
- **Mutant WAKE_GATED / GATE_INVERT** (S-6): the core never wakes / never sleeps —
  caught as a timeout.

## Harden (signoff)

```bash
mandalathread harden  designs/rv32_core/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/rv32_core --latest
mandalathread classify designs/rv32_core --latest
```

See `docs/work/11-rv32-core.md` for the measured tile count and signoff results.

## Out of scope (TODO, later arcs)

- Boot from QSPI flash (the boot ROM copy loop) — Arc S-3.
- Spike instruction-lockstep co-sim — Arc S-4.
- A full RTOS port (FreeRTOS/Zephyr against the PicoRV32 IRQ ABI) — Arc S-4.
- Assembling the core + QSPI controllers (S-1) into the TT silicon subsystem — S-5.
