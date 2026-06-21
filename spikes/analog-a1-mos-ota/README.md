# Arc 4 / A1 — real MOS sizing (IHP PSP-103 5T OTA, live)

**Status: ✅ real-MOS analog close, across corners (2026-06-21).** The MOS counterpart to
the HBT demo — unblocked by provisioning **OpenVAF**. Every simulation is a live ngspice run
of a real `sg13_lv_nmos`/`sg13_lv_pmos` **5T OTA**, and the sizing loop drives it to a gain
spec in the worst MOS corner.

## What was unblocked: OpenVAF → OSDI

IHP's MOS is the **PSP-103** compact model, shipped as Verilog-A. ngspice can't use it until
it's compiled to **OSDI** with **OpenVAF** (unlike the HBT's built-in VBIC). With OpenVAF
provisioned (`~/.local/bin/openvaf`, v23.5.0), the PDK's four models compile in seconds:

```bash
cd $PDK_ROOT/ihp-sg13g2/libs.tech/verilog-a
PATH=~/.local/bin:$PATH ./openvaf-compile-va.sh   # -> ../ngspice/osdi/{psp103,psp103_nqs,r3_cmc,mosvar}.osdi
```

The driver writes a `.spiceinit` (in an isolated workdir) that `osdi`-loads those models, and
`SpiceRunner` runs ngspice from that dir so they load at startup.

## What it shows — the full A1 stack on real MOS

`SpiceRunner` (live ngspice) → typed `AnalogResult` → `size_analog` → `make_corner_run_fn`
worst-corner signoff, with the `lengthen_for_gain` recipe growing the device channel length
`l_dev`. Captured trajectory (`result.json`) — worst-corner gain across `mos_ss/tt/ff`:

| step | l_dev (µm) | worst-corner gain | decision |
|---|---|---|---|
| 0 | 0.500 | 25.29 | `lengthen_for_gain (advisory)` |
| 1 | 0.750 | 26.32 | `lengthen_for_gain (advisory)` |
| 2 | 1.125 | 27.32 | `lengthen_for_gain (advisory)` |
| 3 | 1.688 | 28.28 | **accepted** (≥ 28 dB in every corner) |

The knob is **channel length**: intrinsic gain gm/gds rises with L (gds ∝ 1/L), so lengthening
the devices raises gain — a real analog sizing move. Each advisory step carries the
unproven-tuning caveat (D-010/D-011); the result is a proposal for human sign-off.

## The circuit (and an honest scope note)

A single-stage **5T OTA**: NMOS input pair + PMOS current-mirror load + an ideal 20 µA tail
source, on a 1.2 V supply. It is **not** a two-stage Miller-compensated OTA — Miller comp is a
second-stage + `Cc` elaboration of the *netlist*, not of the harness (the loop/corner/recipe
machinery is identical). With an ideal tail the 5T gain is corner-robust (~0.1 dB spread), so
all three corners track closely — an honest property of a well-biased OTA, not a bug; the
corner fan-out still runs three live sims per step and signs off on the worst.

## Run it

```bash
bash spikes/analog-a1-mos-ota/run.sh   # needs the OSDI models compiled (above); ngspice via nix
```

The loop/fan-out/recipe logic is CI-locked ngspice-free in `tests/test_analog_*`; this demo
is the live real-MOS proof.
