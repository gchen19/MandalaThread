# SPI (master + slave) — scoped work order

**Status:** SIGNOFF COMPLETE (hardened clean in-session, O-0, 2026-06-20: DRC 0 / LVS pass / antenna 0 / WNS 0 ns; 1×1 tile, 2601 inst, 33.4% util) · **Design dir:** designs/spi/ · **Depends on:** none · **Tiles:** 1×1 (measured) · **Loop:** ralph

## Goal

A mode-configurable 8-bit SPI block supporting **both** roles, MSB-first:

- **Master:** generates `SCLK` (from an internal clock divider) and `CS`, drives `MOSI`, samples
  `MISO`. Frames one byte per transfer between `CS` assert/deassert.
- **Slave:** clocked by an **external `SCLK`** (a second clock domain — not `clk`), samples `MOSI`,
  shifts out `MISO`, and **tristates `MISO`** whenever `CS` is high.

All four CPOL/CPHA modes are selectable at runtime via `ui_in`. Correctness is verified by cocotb
against a behavioral SPI counterpart (master tested against a behavioral slave and vice-versa, plus a
real master↔slave loopback). Hardened clean on a single 1×1 TT tile.

The exercised harness capability is the **dynamic `uio_oe`** path: the same physical `uio` pins are
inputs or outputs depending on the selected role, and `MISO` is output-enabled only while `CS` is
asserted in slave mode.

## Definition of Done

*Local DoD (no hardware needed):*
- [x] `src/tt_um_spi.v` implements the spec; lint clean (`iverilog -Wall -g2012`; `verilator --lint-only` DEFERRED: runner).
- [x] `test/test_spi.py` covers the listed cases; all 4 pass (SIM=icarus); `mandalathread verify` → pass.
- [x] `config.yaml` + `info.yaml` present and TT-shaped (yaml_version 6, top module matches).
- [x] `README.md` + `docs/info.md` written.
- [x] `.venv/bin/pytest -q` still green (no harness regression).

*Signoff DoD (hardened in-session, O-0 2026-06-20):*
- [x] `mandalathread harden` → clean signoff: **DRC 0, LVS pass, antenna 0, WNS 0 ns**. — fixture `tests/fixtures/signoff/spi/`
- [x] tile-fit: `fits_tt_tile` true at **1×1** (die 16000 µm² = 1 tile; 2601 inst, 33.4% util).

*Component specifics:*
- [x] All 4 CPOL/CPHA modes (0,0 / 0,1 / 1,0 / 1,1) shift the correct byte in **both** directions. — `test_master_modes` + `test_slave_modes`
- [x] Master `CS` framing correct: `CS` asserts with idle `SCLK` already at `CPOL` (no glitch) and
      deasserts after the 8th bit. (Fixed a real glitch: idle SCLK now tracks current CPOL.)
- [x] Master `SCLK` divider produces a stable, integer-divided clock from `clk` (`SCLK_DIV=8`).
- [x] Slave samples on the **externally-supplied `SCLK`** edge selected by CPOL/CPHA (2-FF sync + edge detect, not on `clk`).
- [x] Slave **tristates `MISO`** (`uio_oe`=0 for the MISO bit) when `CS` is high; drives it only while
      selected. `uio_oe` is driven dynamically per role. — `test_slave_tristate`
- [x] A master↔slave **full-duplex** transfer (DUT + behavioral counterpart) works in **every** mode;
      both sides' received bytes are checked. — `test_master_modes`/`test_slave_modes`

## Interface (TT pinout)

`role` selects master vs slave; `cpol`/`cpha` select the SPI mode. The four protocol signals live on
fixed `uio` pins; their direction (and thus `uio_oe`) flips with `role`.

| Pin | Name | Dir | Meaning |
|---|---|---|---|
| `ui_in[0]` | `role` | in | 0 = master, 1 = slave |
| `ui_in[1]` | `cpol` | in | clock idle polarity |
| `ui_in[2]` | `cpha` | in | clock phase |
| `ui_in[3]` | `start` | in | master: pulse to begin a transfer (ignored in slave) |
| `ui_in[7:4]` | — | in | unused (tie off) |
| *tx byte* | `tx_byte[7:0]` | in | byte to transmit — reuse `ui_in[7:0]` latched on `start` (master) / on `CS` assert (slave); document the latch point |
| `uo_out[7:0]` | `rx_byte[7:0]` | out | last received byte (shift-in result) |
| `uo_out` aux | `done`/`valid` | out | transfer-complete strobe — **map onto a free `uio` or steal `uo_out` MSBs**; pick one and document it (e.g. expose `rx_byte` on `uo_out` and `done` on `uio[?]`, or `rx_byte[6:0]`+`done` on `uo_out[7]`) |

**uio pin map (shared pins, direction set by `role`):**

| `uio` bit | Signal | Master `uio_oe` | Slave `uio_oe` |
|---|---|---|---|
| `uio[0]` | `SCLK` | 1 (drive) | 0 (input — external clock domain) |
| `uio[1]` | `MOSI` | 1 (drive) | 0 (input) |
| `uio[2]` | `MISO` | 0 (input) | **1 only while `CS` asserted, else 0** |
| `uio[3]` | `CS`   | 1 (drive, active-low) | 0 (input) |
| `uio[7:4]` | — | 0 | 0 |

`uio_oe` is **combinational on `role` and (for MISO) on `CS`** — this dynamic output-enable is the
capability under test. In master mode the block owns `SCLK`/`MOSI`/`CS` and reads `MISO`; in slave
mode it reads `SCLK`/`MOSI`/`CS` and drives `MISO`, releasing it to high-Z the moment `CS` deasserts.

## Implementation tasks

- [x] Scaffold `designs/spi/` from the PWM template (copy layout: `src/`, `test/Makefile`,
      `config.yaml`, `info.yaml`, `README.md`, `docs/info.md`); rename PWM → SPI throughout.
- [x] Write `src/tt_um_spi.v`:
  - [x] 8-bit shift register (MSB-first), shared shift/capture logic.
  - [x] Mode decode: from `{cpol,cpha}` derive which `SCLK` edge **samples** and which **shifts**
        (`sample_on_rising = (cpol==cpha)`).
  - [x] **Master** datapath: `SCLK` generator with an integer clock divider; `CS` framing FSM
        (assert → 8 bits → deassert → `done`); drive `MOSI` on the shift edge, sample `MISO` on the
        capture edge.
  - [x] **Slave** datapath: shift register clocked/sampled by the **external `SCLK`** (2-FF sync +
        edge detect in `clk` domain); drive `MISO` with `uio_oe` gated by `CS`; high-Z when deselected.
  - [x] Dynamic `uio_oe`/`uio_out` muxing per `role`; tie off unused inputs with `_unused`.
- [x] `config.yaml`: `DESIGN_NAME: tt_um_spi`, `VERILOG_FILES: dir::src/tt_um_spi.v`,
      `DIE_AREA: [0,0,160,100]`, `CLOCK_PORT: clk`, `CLOCK_PERIOD: 20`, `PDK: sky130A`.
- [x] `info.yaml`: `yaml_version: 6`, `top_module: tt_um_spi`, `tiles: "1x1"`, flat `ui/uo/uio` pinout
      matching the table above.
- [x] `test/test_spi.py` + `test/Makefile` (copy PWM's Makefile, swap `TOPLEVEL`/`MODULE`/sources).
- [x] Lint clean — `iverilog -Wall -g2012` (verilator unavailable in sandbox; `verilator --lint-only` DEFERRED: runner).
- [x] cocotb: run the suite → `results.xml`; all 4 cases pass (SIM=icarus).
- [x] `mandalathread verify designs/spi/test/results.xml` → pass.
- [x] `mandalathread harden designs/spi/config.yaml` → clean signoff (O-0, 2026-06-20).
- [x] tile-fit: `fits_tt_tile` true at 1×1 via `mandalathread metrics`/`classify` (`clean`; DRC 0 / LVS pass / antenna 0).
- [x] `README.md` + `docs/info.md` (TT-style how-it-works / how-to-test).

## Test plan

cocotb (`SIM=verilator`), parametrized over the **4 modes** `(cpol,cpha) ∈ {00,01,10,11}`:

- [x] **Master drives, behavioral slave receives:** set `role=master`, drive a known `tx_byte`, pulse
      `start`; a behavioral SPI slave in the testbench clocks off the DUT's `SCLK`/`CS`, captures
      `MOSI`, returns a byte on `MISO`; assert DUT `rx_byte` and the behavioral capture both match. — `test_master_modes`
- [x] **Slave receives, behavioral master drives:** set `role=slave`, have the testbench generate
      `SCLK`/`CS`/`MOSI` (the external clock domain); assert the DUT shifts in the correct byte and
      shifts out its `tx_byte` on `MISO`. — `test_slave_modes`
- [x] **Full-duplex master↔slave:** one DUT + behavioral counterpart; assert each side receives the
      other's `tx_byte` exactly, in every mode. (Both directions checked in the two tests above.)
- [x] **High-Z check:** in slave mode with `CS` deasserted, assert `uio_oe[MISO]==0` (released); after
      `CS` asserts, assert it drives. — `test_slave_tristate`
- [x] `done` strobes exactly once per byte; `rx_byte` stable after `done`. — `test_done_strobe`

## Out of scope

- Quad/dual SPI lanes — that's **QSPI**, arriving with the SERV work order (08).
- Multi-byte / DMA / FIFO bursts (single-byte framing only here).
- Configurable bit-order (MSB-first only) — *future*.
- Word widths > 8 bits — *future*.

## References

- Pattern / template to copy: `designs/tt_um_tapewright_pwm/` (config.yaml, info.yaml, src interface,
  test/test_pwm.py + Makefile).
- Runbook & shared DoD/commands: `docs/work/README.md` (this order inherits its conventions).
- The SPI slave's **dynamic-tristate** `uio_oe` pattern is the same one I²C (order **03**) generalizes
  to full open-drain bidirectional I/O — getting it right here de-risks 03.
