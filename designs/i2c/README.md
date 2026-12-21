# tt_um_i2c — 7-bit I²C master + slave, true open-drain (work order 03)

A 7-bit-address I²C block implementing **both** master and slave roles with
**true open-drain** SDA and SCL on the Tiny Tapeout `uio` pins — the single
biggest previously-untested I/O path in the harness.

## Open-drain contract (the point of this order)

The RTL **never drives a bus line high**. Each line is only ever:

- **driven low** — `uio_oe[line] = 1`, `uio_out[line] = 0` (actively pulls to 0), or
- **released** — `uio_oe[line] = 0` (high-Z; the testbench's modeled pull-up makes it high).

`uio_out[1:0]` are hardwired `0`; the line is steered entirely by `uio_oe`, driven
*dynamically per line, per bit-phase*. The RTL senses the **resolved** bus from
`uio_in[1:0]` (not its own output) — that is what makes clock-stretch and ACK
sensing work. The testbench asserts this contract on every clock.

## Function

- **Master:** generates START (SDA↓ while SCL high), shifts `addr+R/W` MSB-first,
  samples the slave ACK on the 9th SCL, shifts a data byte, and generates STOP
  (SDA↑ while SCL high). It **senses SCL after releasing it and stalls the bit
  clock while a slave holds SCL low** (clock-stretch handling).
- **Slave:** detects START/STOP, shifts in the address, compares it to its own
  7-bit address, drives ACK (pulls SDA low) on match / leaves it released (NACK)
  on mismatch, and shifts a data byte in (write) or out (read).

The 7-bit address is the localparam `I2C_ADDR = 0x42` (no address pins on this
tile — the master targets it, the slave answers to it). `tx_byte` is the whole
`ui_in` latched at `start` (master) / address-match (slave); `rx_byte` is on
`uo_out`. `done`/`ack`/`bus_busy` are push-pull status outputs on `uio[2:4]`, so
the open-drain contract applies only to the bus lines `uio[1:0]`. See `info.yaml`.

## Testbench

`test/test_i2c.py` is a cocotb suite with a **wired-AND open-drain bus model**
(a line is high only if every driver has released it) and behavioral I²C master
and slave counterparts:

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/i2c/test SIM=verilator'
mandalathread verify designs/i2c/test/results.xml
```

Cases: bus-resolution sanity; master write/read/round-trip; address NACK (both
roles); clock stretch honored; slave receive/transmit; and the **open-drain
contract assertion** (whenever a line resolves high the DUT has released it)
running throughout every test.

## Harden (signoff)

```bash
mandalathread harden  designs/i2c/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/i2c --latest
mandalathread classify designs/i2c --latest
```

Target: clean signoff (DRC 0, LVS pass, antenna 0) fitting a single TT 1×1 tile.

## Out of scope

10-bit addressing, multi-master arbitration, repeated-START beyond the single
read-after-write, and SMBus extensions (PEC, timeouts, alert, ARP) — future work.
