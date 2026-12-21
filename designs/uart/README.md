# tt_um_uart — configurable-baud 8N1 UART (work order 01)

An 8N1 UART with independent TX and RX paths on the Tiny Tapeout tile interface,
driven RTL→GDSII by MandalaThread. TX serializes a loaded byte LSB-first (start, 8
data, stop) at a compile-time baud divisor; RX recovers bytes from an incoming
8N1 waveform using 16× oversampling with start-bit detection, mid-bit sampling,
and stop-bit/framing-error checking.

- **Baud:** `BAUD_DIV` is a `localparam` (no register bus on this tile). It divides
  the 50 MHz clock to a 16× oversample tick: `BAUD_DIV = 50_000_000/(115200*16) ≈ 27`
  → 432 clk/bit → ~115740 baud (≈115200 8N1).
- **TX:** strobe `tx_start` (`uio_in[0]`) with `tx_data` on `ui_in`; the byte is
  shifted out on `uart_tx` (`uo_out[0]`, idle high), `tx_busy` (`uio_out[2]`) high
  while in flight.
- **RX:** drive `uart_rx` (`uio_in[1]`) with an 8N1 waveform; `rx_valid`
  (`uo_out[1]`) pulses for one cycle when a byte lands, `frame_err` (`uo_out[2]`)
  flags a bad stop bit. `rx_data[7:0]` is packed across `uo_out[7:3]` (low 5) and
  `uio_out[5:3]` (high 3). See `info.yaml` for the full pinout.

## Testbench

`test/test_uart.py` is a cocotb suite (run in a verilator+cocotb env):

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/uart/test SIM=verilator'
mandalathread verify designs/uart/test/results.xml
```

Cases: **TX frame timing** (exact 8N1 waveform + `tx_busy` envelope), **RX of a
host waveform** (`rx_valid`/`rx_data`, `frame_err` low), **loopback**
(`uart_rx ← uart_tx`, byte stream incl. `0x00`/`0xFF`/random), and **framing-error
injection** (low stop bit raises `frame_err`, byte still surfaced).

## Harden (signoff)

```bash
mandalathread harden  designs/uart/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/uart --latest
mandalathread classify designs/uart --latest
```

Target: clean signoff (DRC 0, LVS pass, antenna 0) fitting a single TT 1×1 tile.

## Out of scope

Parity, hardware flow control (RTS/CTS), TX/RX FIFOs, and runtime-configurable
baud (the divisor is a `localparam` — no register bus on this tile). Future work.
