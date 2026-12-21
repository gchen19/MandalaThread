# soc_rtos — SoC Arc S-4 system verification (RTOS boot + Spike lockstep + O-7 LEC)

The integrated-system proof that the PicoRV32 SoC **runs an RTOS**, with three
complementary sim/LEC oracles (FPGA is an optional follow-on per D-012):

- **(a) full-chip RTL sim** — boots **FreeRTOS** (V11.1.0+, MIT) from external QSPI
  flash→PSRAM (the S-3 copy-boot flow, reused) and **schedules 3 tasks** off the
  on-chip CLINT timer tick: a periodic GPIO-blink task (preemption), a UART task
  (banner/console), and an event-driven worker task (woken via a task
  notification).
- **(b) Spike instruction-lockstep** — a standard-RV32IM program run on the core
  and on Spike, compared retire-by-retire, reporting the first divergence.
- **(O-7) LEC** — `mandalathread lec` proves the SoC interconnect RTL == its
  synthesized netlist (committed yosys fixtures + a pure-Python pytest gate).

The RTOS runs on a **custom PicoRV32-IRQ-ABI port** (ADR D-018) because the stock
FreeRTOS RISC-V port assumes standard trap CSRs PicoRV32 lacks (D-015). See
`docs/work/14-system-verification.md` for the full work order and
`rtos/PROVENANCE.md` for the vendored-kernel provenance/license.

## Run the gates (Icarus, no nix at test time)

```bash
# (a) full-chip RTOS boot + scheduling
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test SIM=icarus                 # CLEAN
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test SIM=icarus MUTANT=SCHED    # Mutant A

# (b) Spike instruction-lockstep
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test -f Makefile.lockstep SIM=icarus            # CLEAN
PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test -f Makefile.lockstep SIM=icarus MUTANT=ISA # ISA sub-gate

# (O-7) LEC — always-run pytest gate (no yosys needed)
.venv/bin/pytest tests/test_soc_rtos_lec.py -q
```

## Rebuild the firmware / Spike trace (RISC-V toolchain + Spike via nix)

```bash
source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc --run 'make -C designs/soc_rtos/boot all'
nix-shell -p spike --run designs/soc_rtos/spike/run_spike.sh > designs/soc_rtos/test/fw_hex/spike_pc.txt
```

The boot hex, RTOS flash image, lockstep image and Spike reference trace are
**committed** so the cocotb gates run without the toolchain.

> **Note.** `soc_rtos` is a **sim/verification subsystem** (D-012: the full RTOS
> SoC is accepted in simulation). It is not a TT-silicon target — S-5 hardens the
> S-3 `tt_um_qspi_boot` subsystem. `src/dbg_soc.v` is a fast port-development
> harness (RAM at 0x0, no QSPI boot), not a silicon target.
