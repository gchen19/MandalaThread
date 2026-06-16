# tt_um_i2c

## How it works

A 7-bit-address I²C block that is both a master and a slave, with **true
open-drain** SDA and SCL. The defining property: the RTL never drives a bus line
high. A line is either **driven low** (`uio_oe=1`, `uio_out=0`) or **released**
(`uio_oe=0`, high-Z — an external pull-up makes it high). `uio_out[1:0]` are
hardwired 0, so each line is steered entirely by its `uio_oe`, set dynamically
per line and per bit-phase. The RTL reads the *resolved* bus back from `uio_in` so
it can sense ACKs and clock stretching.

As **master** (`ui[0]=1`): generate START (SDA↓ while SCL high), clock out the
`address+R/W` byte MSB-first, sample the slave's ACK on the 9th clock, clock a
data byte (out for write, in for read), then generate STOP (SDA↑ while SCL high).
The master releases SCL each bit and waits for it to actually go high — if a slave
holds SCL low (clock stretch), the master stalls until it is released.

As **slave** (`ui[0]=0`): detect START/STOP, shift in the address, compare it to
the localparam own-address `I2C_ADDR=0x42`, then ACK by pulling SDA low on the 9th
bit (or leave it released to NACK a mismatch), and shift the data byte in (write)
or out (read).

## How to test

Set `ui[0]` to pick master/slave and `ui[2]` for read/write. The byte to send is
the whole `ui_in`, latched at `start` (`ui[1]`, master) or at address-match
(slave); the received byte appears on `uo_out`. `done`/`ack`/`bus_busy` are on
`uio[2]`/`uio[3]`/`uio[4]`. SDA and SCL are open-drain on `uio[1]`/`uio[0]` and
need external pull-ups. The cocotb suite drives the DUT against a behavioral I²C
counterpart over a wired-AND bus and checks, on every clock, that the DUT never
forces a line high.

## External hardware

Pull-up resistors on SDA (`uio[1]`) and SCL (`uio[0]`), and any 7-bit I²C peer at
address 0x42.

## Pinout

| Bus | Bit | Function |
|---|---|---|
| ui_in | 0 | `role` (1=master, 0=slave) |
| ui_in | 1 | `start` (master strobe) |
| ui_in | 2 | `rw` (0=write, 1=read) |
| ui_in | [7:0] | latched whole as `tx_byte` at start / address-match |
| uo_out | [7:0] | `rx_byte` (last received byte) |
| uio | 0 | `SCL` (open-drain) |
| uio | 1 | `SDA` (open-drain) |
| uio | 2 | `done` (push-pull output) |
| uio | 3 | `ack` (push-pull output) |
| uio | 4 | `bus_busy` (push-pull output) |
| uio | 5–7 | unused |
