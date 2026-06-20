"""Bit-exact numpy reference model of ``designs/*/src/cic_decimator.v``.

This is the *golden model* for Arc O-3: a CIC (cascaded integrator-comb)
decimation filter that reproduces the RTL **sample-for-sample**, including the
two's-complement wrap of the internal accumulators (Hogenauer's classic result
is that a CIC with the registers sized to ``ACC_W`` may wrap internally yet the
output is always correct — so we model the wrap rather than saturate).

Why bit-exact and not "roughly right": the gate this model backs has to
distinguish a *1-LSB rounding* mutant from a clean run. A float reference can't
do that; an integer model that mirrors the RTL's modular arithmetic can.

RTL timing being reproduced (see ``cic_decimator.v``):
  * N integrators update on every ``in_valid`` input sample.
  * a decimation counter strobes on every R-th ``in_valid`` sample.
  * on a strobe, the combinational comb cascade
    ``cx[0]=integ[N-1]; cx[i+1]=cx[i]-comb_delay[i][M-1]`` is captured and
    one output sample is emitted; the M-deep comb delay lines then advance.

The model returns one output value per strobe, in order — the same stream the
DUT presents on ``sample_out`` qualified by ``sample_out_valid``.
"""

from __future__ import annotations

import numpy as np


def cic_acc_width(n: int, r: int, m: int, in_w: int = 1) -> int:
    """ACC_W = IN_W + ceil(N*log2(R*M)) == IN_W + clog2((R*M)**N) (matches RTL)."""
    rm_n = (r * m) ** n
    return in_w + int((rm_n - 1).bit_length())  # $clog2(x) == bit_length(x-1)


def cic_decimate(
    bits,
    *,
    n: int = 2,
    r: int = 32,
    m: int = 1,
    in_w: int = 1,
    acc_width: int | None = None,
    saturate: bool = False,
) -> np.ndarray:
    """Decimate a 1-bit (or IN_W-bit unsigned) stream ``bits`` by R.

    Parameters mirror the RTL ``cic_decimator`` localparams. ``acc_width`` lets a
    *mutant* model pretend the registers are mis-sized; ``saturate`` lets a
    mutant model clamp instead of wrap (the missing-saturation gate inverts the
    usual roles — see the design model wrappers). With the defaults the result is
    bit-exact to the clean RTL.

    Returns the decimated output samples (one per R input samples), as a numpy
    int64 array of the unsigned ACC_W-bit codes the DUT would present.
    """
    bits = np.asarray(bits, dtype=np.int64)
    if acc_width is None:
        acc_width = cic_acc_width(n, r, m, in_w)
    mask = (1 << acc_width) - 1

    integ = [0] * n
    comb_delay = [[0] * m for _ in range(n)]
    out: list[int] = []
    dcnt = 0

    # The RTL is a single clocked block where every RHS reads the *old* register
    # value: the combinational comb cascade ``cx`` is taken from ``integ`` and
    # ``comb_delay`` as they stand *before* this cycle's integrator update. We
    # mirror that — compute the strobe + comb cascade from the pre-update state,
    # then apply the integrator update — so the warm-up transient matches the DUT
    # sample-for-sample (a naive "integrate then strobe" model is off by one).
    for x in bits:
        strobe = dcnt == r - 1
        dcnt = 0 if strobe else dcnt + 1

        if strobe:
            # ---- combinational comb cascade off the pre-update state ----
            cx = integ[n - 1]
            stage_in = [0] * n
            for i in range(n):
                stage_in[i] = cx
                cx = (cx - comb_delay[i][m - 1]) & mask
            # ---- advance the M-deep comb delay lines ----
            for i in range(n):
                for j in range(m - 1, 0, -1):
                    comb_delay[i][j] = comb_delay[i][j - 1]
                comb_delay[i][0] = stage_in[i]
            out.append(cx)

        # ---- integrator cascade (input rate), wrapping mod 2^ACC_W ----
        new0 = (integ[0] + int(x)) & mask
        for i in range(n - 1, 0, -1):
            integ[i] = (integ[i] + integ[i - 1]) & mask
        integ[0] = new0

    res = np.array(out, dtype=np.int64)
    if saturate:
        full = (r * m) ** n  # DC gain == full-scale code for a 1-bit input
        res = np.clip(res, 0, full)
    return res
