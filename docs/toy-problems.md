# Toy Problems, Peripherals, RISC-V, and ADC — capability backlog

**Status:** review draft (2026-06-15). A menu of candidate next designs, ranked by what
each one *teaches the harness*, not by how hard the RTL is. MandalaThread already drives the
digital flow to clean signoff; the value of a new design is the **flow capability it
forces** (tristate/bidir, multi-clock, macros, multi-tile, real firmware in sim).

## What's already covered

| Existing design | Class | Flow capability proven |
|---|---|---|
| `tt_um_tapewright_pwm` | small sequential, 1×1 tile | end-to-end harden → signoff, tile-fit, cocotb gate |
| `congestion_demo/dotprod4` | dense MAC | placement-overflow recovery, congestion recipe |
| `gf180_demo/gf180_counter` | tiny counter | 2nd PDK (GF180MCU) through the loop |

So we've exercised: combinational + small sequential logic, congestion recovery, and a
second PDK. The **gaps** worth targeting next: tristate/bidir I/O, multiple clock domains,
SRAM **macro** integration, **multi-tile** floorplans, and **real firmware** running in sim.

## Peripherals catalogue

All of these are pure standard-cell digital — MandalaThread can harden them **today**, no new
flow features required except where noted. They're ranked roughly by harness value.

| Peripheral | Fits | New thing it exercises | Notes |
|---|---|---|---|
| **UART (TX+RX)** | 1×1 | full `verify`→`harden`→`iterate` on a recognizable protocol | baud divider, framing, oversampling RX. Best cheap first win. |
| **I²C (master + slave)** | 1×1 | **open-drain / tristate on bidir pins**, clock stretching, ACK | The bidir/output-enable path is TT-specific and **untested** in the harness. High value. |
| **SPI (master + slave)** | 1×1 | clocked serial, CPOL/CPHA matrix, chip-select | slave mode adds an input-clocked domain. |
| **QSPI (controller)** | 1×1 | quad bidir data lines, command/address/data phases | This is *the* memory interface SERV would use — natural pairing with the CPU work. |
| **I²S (TX/RX)** | 1×1 | **multi-clock**: BCLK/LRCLK generation + word framing | audio serial; pairs with the ADC/PDM work below. |
| **TDM (n-slot)** | 1×1 | frame-sync + per-slot muxing, parameterized slot count | generalization of I²S; good `--sweep` candidate (slot count vs area). |
| **PDM mic interface + CIC decimator** | 1×1 | 1-bit input + **decimation filter** (sinc/CIC) | direct on-ramp to the delta-sigma ADC below — same decimator. |
| **GPIO / PWM bank + APB/Wishbone glue** | 1×1 | a real **bus interface** (register file over a standard bus) | the integration substrate once there's a CPU. |

**Recommended peripheral arc:** UART (cheap full-loop win) → I²C (unlocks tristate/bidir,
the biggest untested I/O path) → I²S/TDM (multi-clock) → QSPI (sets up the CPU's memory).

## RISC-V — three tiers

"RISC-V" spans 1000× in area. The easy end is genuinely easy **because the RTL already
exists and is silicon-proven on SKY130/Tiny Tapeout** — we're proving the *harness* drives a
known-good core, not designing a CPU.

| Tier | Core | Size (SKY130) | TT tiles | Effort |
|---|---|---|---|---|
| **Easy** | **SERV** — bit-serial RV32I (Olof Kindgren) | ~1k cells | 1–2 | **Integration only.** Permissive license, "smallest RISC-V," taped out on TT repeatedly. A latch-based regfile + program memory streamed over pins sidesteps SRAM macros. |
| **Medium** | **PicoRV32** — multicycle RV32I/E | ~8–15k cells | 4–8 | First time the iterate loop meets real timing-closure depth + **multi-tile** floorplan. |
| **Hard** | **Ibex / VexRiscv** — pipelined RV32IM[C] | 20–40k+ cells, **needs SRAM macro** | many tiles / full user area | macro placement + PDN-around-macro, multiplier congestion, deep-pipeline timing. A frontier capability, not a toy. |

**The real difficulty is memory + I/O, not logic.** A CPU needs instruction/data memory, and
SKY130 **SRAM macros are the single biggest untested gap** (everything so far is
standard-cell-only). SERV is the gentle on-ramp precisely because it avoids on-chip SRAM.
The jump to Ibex is where MandalaThread earns a new capability (macro integration), so treat
that as its own arc.

**Recommendation:** SERV as the flagship "MandalaThread drives a RISC-V CPU to GDS" headline;
it gives the RISC-V story without forcing the macro problem. Tackle SRAM macros as a
deliberate, separate step when committing to a serious core.

## ADC — yes, with a precise boundary

The honest answer has two halves, because MandalaThread wraps the **digital** flow
(LibreLane/OpenROAD), and an ADC is fundamentally analog.

### ✅ What *is* doable in the pure digital flow today

A **first-order delta-sigma ADC** where 100% of the on-chip logic is standard-cell digital
and the only analog is a few **off-chip passives**:

- **Comparator** = a digital **input pin** used as a 1-bit slicer (its logic threshold ≈
  V<sub>DD</sub>/2 does the comparison). No analog cell on-chip.
- **DAC / feedback** = a 1-bit **output pin** driving the delta-sigma bitstream (or a PWM),
  smoothed by an external **RC integrator** that sums the feedback against V<sub>in</sub>
  through resistors.
- **Loop filter** = the external **RC** (off-chip, on the test board).
- **On-chip digital** = the modulator control + a **CIC/sinc decimation filter** (a counter
  that integrates the 1s over N cycles → an 8–10-bit code). This is *exactly* the PDM
  decimator from the peripherals table — the work composes.

This is a well-known Tiny-Tapeout-friendly trick. Resolution/bandwidth are modest (≈8–10
bits, low-kHz), but it is a **real ADC** and MandalaThread can harden it **right now** — to the
flow it's just logic. It also produces a great demo: a CPU (SERV) reading a sensor through
an ADC the harness built, all in the digital flow.

### ❌ What is *out of scope* for MandalaThread's current flow

A **true on-chip analog ADC** — SAR, pipelined, or a delta-sigma with an *on-chip*
comparator/integrator — needs transistor-level analog design (xschem/magic, analog
extraction/LVS). Tiny Tapeout *does* offer a separate **analog flow** (analog tiles with a
handful of routed analog pins) for this, but that is a **different toolchain**, not
LibreLane/OpenROAD, so it sits outside what MandalaThread drives today. Supporting it would be a
distinct "analog/mixed-signal" capability arc, not an extension of the digital loop.

**Bottom line on ADC:** "Can we do an ADC?" → **Yes — a delta-sigma ADC with external RC,
entirely in the digital flow, today.** "Can we do an on-chip SAR/analog ADC?" → not in this
flow; that needs the analog toolchain (possible future arc).

## Suggested sequencing

1. **UART** — cheap, recognizable, exercises the whole loop. (1×1, days.)
2. **I²C** — unlocks tristate/bidir, the biggest untested I/O path. (1×1.)
3. **PDM mic + CIC decimator** — builds the decimation filter…
4. **Delta-sigma ADC** — …which it reuses; first mixed-signal-*adjacent* design, still pure digital.
5. **SERV RV32I** — the RISC-V flagship; likely first multi-tile design. Pair with QSPI for program memory.
6. *(Capability arc)* **SRAM macro integration** → unlocks Ibex/VexRiscv and any "serious" accelerator.

Items 1–5 need **no new harness features** — they're integration + cocotb + harden. Item 6
is the one deliberate capability investment, and it's the gate to everything bigger.
