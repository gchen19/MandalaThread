# tt_um_uart

## How it works

A configurable-baud 8N1 UART with independent transmit and receive paths.

A baud generator divides `clk` by `BAUD_DIV` (a `localparam`, default 27) to a 16×
oversample tick — 432 clocks per bit, ≈115200 baud from a 50 MHz clock.

**Transmit:** a `tx_start` strobe latches `tx_data` into a 10-bit shift register
holding `{stop=1, data[7:0], start=0}` and shifts it out LSB-first on `uart_tx`,
one bit per 16 oversample ticks. `uart_tx` idles high; `tx_busy` is high for the
whole frame.

**Receive:** the input is double-flop synchronized, then a 16×-oversampling FSM
detects the start bit (line low), waits 8 oversample ticks to land mid-bit,
samples each of 8 data bits every 16 ticks (LSB-first), and checks the stop bit.
At end of frame `rx_valid` pulses for one cycle, `rx_data` latches the byte, and
`frame_err` is set if the stop bit was not high.

## How to test

Loopback is the quickest check: externally wire `uart_rx` (`uio_in[1]`) to
`uart_tx` (`uo_out[0]`). Put a byte on `ui_in`, pulse `tx_start` (`uio_in[0]`) for
one cycle, and watch `rx_valid` (`uo_out[1]`) pulse with the same byte on
`rx_data`. Or drive `uart_rx` from a host UART at the matching baud (~115200) and
read the recovered byte. Hold the stop bit low to see `frame_err` (`uo_out[2]`).

## External hardware

A loopback wire (`uo_out[0]` → `uio_in[1]`), or any 3.3 V UART peer / USB-UART
adapter at ~115200 baud 8N1.

## Pinout

| Bus | Bit | Function |
|---|---|---|
| ui_in | [7:0] | `tx_data` (byte loaded on `tx_start`) |
| uio_in | 0 | `tx_start` (strobe) |
| uio_in | 1 | `uart_rx` (serial in) |
| uo_out | 0 | `uart_tx` (serial out, idle high) |
| uo_out | 1 | `rx_valid` (1-cycle pulse) |
| uo_out | 2 | `frame_err` |
| uo_out | [7:3] | `rx_data[4:0]` |
| uio_out | 2 | `tx_busy` |
| uio_out | [5:3] | `rx_data[7:5]` |
| uio | 6,7 | unused |
