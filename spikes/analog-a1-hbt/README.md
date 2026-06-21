# Arc 4 / A1 — real IHP-device sizing (SiGe HBT amplifier, live)

**Status: ✅ real-device analog close, across corners (2026-06-21).** The first sizing run
on an **actual IHP PDK device** — not a behavioral stand-in. Every simulation is a live
ngspice run of IHP's flagship **SiGe HBT** (`npn13G2`), and the sizing loop drives it to a
gain spec in the **worst process corner**.

## Why the HBT (and not a MOS Miller OTA)

A MOS Miller OTA would need IHP's **PSP-103** MOS models, which are Verilog-A compiled to
**OSDI via OpenVAF** — and OpenVAF isn't in nixpkgs/the host, so it can't be fetched in this
sandbox (the documented A1 blocker). IHP's **HBT is VBIC level=9, built into ngspice**, so it
runs with just `.lib` — no Verilog-A compilation. The HBT is also IHP's *whole reason for
being the open RF process*, so it's the most representative real device to prove A1 on. The
MOS Miller OTA remains open, gated only on OpenVAF/OSDI.

## What it shows — the full A1 stack on a real device

`SpiceRunner` (live ngspice) → typed `AnalogResult` → `size_analog` closed loop →
`make_corner_run_fn` worst-corner signoff, with the `boost_device_size` recipe growing the
emitter-finger count `nx`. Captured trajectory (`result.json`) — worst-corner gain across
`hbt_wcs / hbt_typ / hbt_bcs` (3 live sims per step):

| step | Nx | worst-corner gain | decision |
|---|---|---|---|
| 0 | 1.000 | 17.49 | `boost_device_size (advisory)` |
| 1 | 1.500 | 20.82 | `boost_device_size (advisory)` |
| 2 | 2.250 | 24.38 | `boost_device_size (advisory)` |
| 3 | 3.375 | 28.35 | **accepted** (≥ 28 dB in every corner) |

Each advisory move carries the unproven-tuning caveat (D-010/D-011): the result is a
**proposal** — a human owns analog sign-off.

## The circuit

A Vbe-biased (0.84 V) common-emitter stage: `npn13G2` with a 1 kΩ collector load on a 3.3 V
supply. Because it's Vbe-biased, the collector current — and thus gm and the gain gm·Rc —
tracks the device corner, so `hbt_wcs` genuinely gates convergence (~6 dB below `hbt_bcs`).
The sizing knob `nx` is the emitter-finger count (the model's `Nx`, valid 1–10).

## Run it

```bash
bash spikes/analog-a1-hbt/run.sh     # needs the IHP PDK under $PDK_ROOT (~/.ciel); ngspice via nix
```

Install the PDK if needed:
`ciel enable --pdk-family ihp-sg13g2 c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c`.

The loop/fan-out logic is CI-locked ngspice-free in `tests/test_analog_{loop,corners,sizing}.py`;
this demo is the live real-device proof.
