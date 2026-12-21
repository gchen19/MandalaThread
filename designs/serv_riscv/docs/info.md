# tt_um_serv

## How it works

This tile is the **SERV** bit-serial RV32I core (Olof Kindgren, ISC) vendored and
wrapped for Tiny Tapeout. SERV executes one bit per clock, so each instruction
takes tens of cycles — tiny area, modest throughput. The wrapper instantiates
`serv_rf_top`, which bundles SERV's **latch/flop register file**, so the design
needs **no SRAM macro**.

SERV has separate instruction and data buses. The wrapper attaches:

- an **on-chip ROM** to the instruction bus, holding a small hand-encoded RV32I
  firmware (reset PC = 0, no external loader), and
- a tiny **GPIO MMIO** to the data bus: a store to `0x8000_0000` latches the low
  byte onto `uo_out`; a load from `0x8000_0004` returns `ui_in`.

The firmware is an infinite counter — it writes an incrementing register to the
GPIO output — so `uo_out` steps `0,1,2,3,…`. That visible count is the proof the
vendored core fetches and executes correctly.

## How to test

Hold `rst_n` low for several cycles, release it, and clock the core. Because SERV
is bit-serial, allow tens of cycles per instruction (the cocotb suite runs ~12k
cycles). Watch `uo_out`: it should step `0,1,2,3,…`, one increment per loop
iteration. Optionally drive `ui_in` and have firmware echo it (a load from
`GPIO_BASE+4`) — the read path. The suite also checks the core stays at 0 while
held in reset and advances only after release (not wedged at PC 0).

## External hardware

None. The firmware lives in on-chip ROM; `uo_out` drives a counter (scope it or
wire LEDs). `uio` is reserved for a future QSPI program loader.

## Pinout

| Bus | Bit(s) | Function |
|---|---|---|
| ui_in | [7:0] | GPIO input byte (firmware reads via load from `GPIO_BASE+4`) |
| uo_out | [7:0] | GPIO output byte — the firmware counter (the observable) |
| uio | [7:0] | reserved for a future QSPI program loader (ROM cut: inputs, oe=0) |

## Tile count (measured on the runner)

SERV is the likely first multi-tile MandalaThread design. `tiles:` in `info.yaml` is
a **placeholder (1×1)**; the actual die area / tile count is measured with
`mandalathread metrics designs/serv_riscv --latest` on the self-hosted runner and
recorded there and in the order header. If the 1×1 die overflows, the design is
re-hardened at a 2-tile `DIE_AREA` (e.g. `320×100`).
