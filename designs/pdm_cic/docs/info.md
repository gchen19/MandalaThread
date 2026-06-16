# tt_um_pdm_cic

## How it works

A PDM microphone front-end. The block generates the PDM clock, samples the 1-bit
PDM data stream, and decimates it to a multi-bit PCM sample with a CIC filter.

**PDM clocking (single clock domain).** `pdm_clk` is produced by dividing the
50 MHz system clock with a counter and is emitted as an output waveform, but no
flop is clocked by it — a one-cycle `pdm_sample_en` enable (aligned to the
`pdm_clk` rising edge) gates the sampler and the filter, all on `clk`. `pdm_data`
is latched on that rising edge.

**CIC decimator.** The reusable `cic_decimator` submodule runs `N` integrator
stages at the PDM rate, a 1-in-`R` decimation strobe, then `N` comb stages (each
with an `M`-deep differential delay) at the decimated rate. With `R=32, N=2,
M=1` the DC gain is `(R·M)^N = 1024`. Every register is `ACC_W = 11` bits
(`IN_W + ceil(N·log2(R·M))`), the Hogenauer bit-growth bound, so the output
cannot overflow — the integrators may wrap internally in two's complement, which
is harmless at this width.

**Readback.** The latest 11-bit PCM sample is held and read over `uo_out` in two
bytes selected by `byte_sel` (`ui_in[0]`): the low 8 bits when 0, and
`{5'b0, sample[10:8]}` when 1.

## How to test

Drive a 1-bit PDM stream on `pdm_data` (`uio_in[1]`) synchronized to the generated
`pdm_clk` (`uio_out[0]`). A constant density `d` decimates to `d·1024` after the
pipeline settles (allow ≳ `N·M·R` input samples of group delay): all-ones → 1024,
half-density → 512, all-zeros → 0. Read the result by toggling `byte_sel` and
reading the low then high byte on `uo_out`. The cocotb suite drives constant and
time-varying densities and checks the decimated codes.

## External hardware

A PDM MEMS microphone clocked by `pdm_clk`, driving `pdm_data`. (For bench tests
the stream is generated in the testbench.)

## Pinout

| Bus | Bit | Function |
|---|---|---|
| ui_in | 0 | `byte_sel` (0=low byte, 1=high byte of last PCM sample) |
| ui_in | [7:1] | unused |
| uio_in | 1 | `pdm_data` (1-bit PDM input, sampled on `pdm_clk` rising edge) |
| uio_out | 0 | `pdm_clk` (generated clock output) |
| uo_out | [7:0] | `pcm_byte` (low or high byte of last decimated sample) |
