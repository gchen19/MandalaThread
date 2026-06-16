# tt_um_spi

## How it works

A runtime-configurable 8-bit SPI block that can act as either a master or a slave,
MSB-first, in all four CPOL/CPHA modes. `ui_in[0]` picks the role, `ui_in[1:2]`
pick CPOL/CPHA.

A shared 8-bit shift register and a sample/shift edge selector do the work: the
sample edge is the SCLK rising edge when `cpol == cpha`, otherwise the falling
edge; data is shifted on the opposite edge. For CPHA=1 the first shift edge is
skipped so the MSB stays presented for the peer's first sample.

**Master** generates SCLK from an integer divider of `clk` and frames a byte with
`CS` (active-low): SCLK sits at the CPOL idle level, `CS` asserts, eight SCLK
periods clock the byte in/out, then `CS` deasserts. **Slave** is driven by the
external SCLK/CS/MOSI, which are 2-FF synchronized into the `clk` domain and
edge-detected (no second STA clock); it drives MISO only while `CS` is asserted
and releases it to high-Z otherwise. `done` (`uio_out[4]`) strobes once per byte;
the received byte appears on `uo_out`.

## How to test

Pick a role and mode on `ui_in`, put the byte to send on `ui_in[7:0]` (the whole
byte is latched at the latch point — `start` pulse for master, `CS` assert for
slave). In master mode, pulse `start` (`ui_in[3]`) and read the received byte on
`uo_out` when `done` (`uio_out[4]`) strobes. In slave mode, an external master
drives `SCLK`/`MOSI`/`CS` on `uio[0/1/3]` and reads `MISO` on `uio[2]`; the slave
releases `MISO` (high-Z) whenever `CS` is high. The cocotb suite exercises both
roles against behavioral counterparts in every CPOL/CPHA mode.

## External hardware

Any SPI peer (master or slave) at a compatible rate, or wire two tiles together.
In slave mode the host supplies `SCLK`; `MISO` is open only while `CS` is low.

## Pinout

| Bus | Bit | Function |
|---|---|---|
| ui_in | 0 | `role` (0=master, 1=slave) |
| ui_in | 1 | `cpol` |
| ui_in | 2 | `cpha` |
| ui_in | 3 | `start` (master strobe) |
| ui_in | [7:0] | also latched whole as `tx_byte` at the latch point |
| uo_out | [7:0] | `rx_byte` (last received byte) |
| uio | 0 | `SCLK` (master out / slave in) |
| uio | 1 | `MOSI` (master out / slave in) |
| uio | 2 | `MISO` (master in / slave out, driven only while `CS` low) |
| uio | 3 | `CS` (master out, active-low / slave in) |
| uio | 4 | `done` (transfer-complete strobe, output) |
| uio | 5–7 | unused |
