"""numpy golden model for ``tt_um_ds_adc`` (observability Arc O-3).

The on-chip part is 100% digital: a 1-bit feedback flop (sampling COMPARATOR_IN
and re-driving FEEDBACK_OUT) plus the CIC decimator reused verbatim from order 06
(``designs/pdm_cic``). The analog loop filter (RC integrator + comparator) is
OFF-CHIP. So the golden model has two layers:

  1. ``ds_modulator`` — a first-order delta-sigma *modulator* that emulates the
     off-chip RC loop in software: ``acc += x - fb; bit = (acc >= 0); fb = bit``.
     Given a constant input level x in [0, 1] it yields the same 1-bit density the
     external loop would feed back into ``COMPARATOR_IN``. This lets the co-sim
     drive a *realistic* modulator stream rather than a canned pattern.
  2. ``ds_adc_model`` — that bit stream through the shared CIC decimator at the
     OSR/decimation preset selected by ``osr_sel`` (00=16, 01=32, 10=64, 11=128).

The decimator path is bit-exact to the RTL; the modulator is a behavioral model
of the off-chip analog and is compared at a tolerance (its quantization noise is
real, not a bug). The co-sim drives the *same* modulator bit stream into the DUT
and the model so the CIC comparison stays bit-exact.
"""

from __future__ import annotations

import numpy as np

from designs._common.cic import cic_decimate

N, M = 2, 1
# OSR/decimation presets selected by osr_sel[1:0] (see tt_um_ds_adc.v).
OSR_PRESETS = {0: 16, 1: 32, 2: 64, 3: 128}


def ds_modulator(level: float, n_samples: int) -> np.ndarray:
    """First-order delta-sigma modulator for a constant input ``level`` in [0, 1].

    Emulates the off-chip RC integrator + comparator loop in software:
    ``acc += level - fb; bit = (acc >= 0.5); fb = bit``. Returns ``n_samples``
    1-bit values whose running density tracks ``level``.
    """
    bits = np.empty(n_samples, dtype=np.int64)
    acc = 0.0
    fb = 0
    for i in range(n_samples):
        acc += level - fb
        bit = 1 if acc >= 0.5 else 0
        bits[i] = bit
        fb = bit
    return bits


def ds_adc_model(bits, *, osr_sel: int = 1, n: int = N, m: int = M) -> np.ndarray:
    """Decimated code stream for a 1-bit modulator stream ``bits``.

    ``osr_sel`` picks the decimation ratio R (00=16, 01=32, 10=64, 11=128),
    matching the per-preset ``cic_decimator`` instances in the RTL. Bit-exact to
    the RTL decimator for the same input stream.
    """
    r = OSR_PRESETS[osr_sel]
    return cic_decimate(bits, n=n, r=r, m=m, in_w=1)
