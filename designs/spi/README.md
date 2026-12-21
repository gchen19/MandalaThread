# tt_um_spi — dual-role SPI, all 4 CPOL/CPHA modes (work order 02)

A runtime-configurable 8-bit SPI block that is **both** a master and a slave,
MSB-first, driven RTL→GDSII by MandalaThread.

- **Master:** generates `SCLK` from an integer clock divider and frames one byte
  per transfer with `CS` (active-low) — `CS` asserts with `SCLK` already at its
  CPOL idle level, eight `SCLK` periods, then `CS` deasserts and `done` strobes.
- **Slave:** clocked by the **external `SCLK`** (a second clock domain), handled
  entirely in the `clk` domain via a 2-FF synchronizer + edge detect, so there is
  no second STA clock. It **tristates `MISO`** whenever `CS` is high and drives it
  only while selected — this dynamic `uio_oe` is the capability under test.
- **Modes:** `role`/`cpol`/`cpha` are selected at runtime on `ui_in`. The sample
  edge is `rising` when `cpol == cpha`, else `falling`; data shifts on the other
  edge (CPHA=1 holds the MSB across the first shift edge).

## tx_byte latch point

There is no register bus on this tile, so the **whole `ui_in[7:0]` byte is latched
as the byte to transmit** — at the `start` pulse (master) or at `CS` assert
(slave). Its low bits therefore carry the `role`/`cpol`/`cpha`/`start` config; that
overlap is intentional and the testbench compares against the exact latched value.
`rx_byte` (the received byte) appears on `uo_out[7:0]`; `done` (`uio_out[4]`)
strobes for one cycle per completed byte. See `info.yaml` for the full pinout.

## Testbench

`test/test_spi.py` is a cocotb suite (run in a verilator+cocotb env):

```bash
cd ~/librelane && nix-shell --run 'make -C ~/MandalaThread/designs/spi/test SIM=verilator'
mandalathread verify designs/spi/test/results.xml
```

Cases (all parametrized over the four `(cpol,cpha)` modes): **DUT master vs
behavioral slave**, **DUT slave vs behavioral master** (both full-duplex — each
side's received byte is checked), **dynamic tristate** (`uio_oe[MISO]` released
when `CS` high, driven when low), and **`done` strobes once / `rx_byte` stable**.

## Harden (signoff)

```bash
mandalathread harden  designs/spi/config.yaml --librelane-repo ~/librelane --pdk-root ~/.ciel
mandalathread metrics designs/spi --latest
mandalathread classify designs/spi --latest
```

Target: clean signoff (DRC 0, LVS pass, antenna 0) fitting a single TT 1×1 tile.

## Out of scope

Quad/dual SPI lanes (QSPI arrives with the SERV order 08), multi-byte/DMA/FIFO
bursts, configurable bit-order (MSB-first only), and word widths > 8 bits — future.
