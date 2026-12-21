"""numpy golden model for ``tt_um_pdm_cic`` (observability Arc O-3).

The PDM front-end is: divide the clock to make a sample enable, sample the 1-bit
PDM data on the pdm_clk rising edge, and run it through the CIC decimator
(``R=32, N=2, M=1`` -> ACC_W=11, DC gain 1024). The numerically interesting part
is the CIC, which is the *shared* reference in :mod:`designs._common.cic`; this
module is the design-specific entry point + parameters so the co-sim harness and
the cocotb testbench agree on one source of truth.

Usage (co-sim): drive the same PDM bit stream into the DUT and into
``pdm_cic_model(bits)``, then ``mandalathread.verify.diff_streams`` the two output
sample streams.
"""

from __future__ import annotations

import numpy as np

from designs._common.cic import cic_decimate

# RTL localparams (must match designs/pdm_cic/src/*.v).
R, N, M = 32, 2, 1
IN_W = 1
DC_GAIN = (R * M) ** N        # 1024 — full-scale code for an all-ones PDM stream


def pdm_cic_model(bits, *, r: int = R, n: int = N, m: int = M) -> np.ndarray:
    """Decimated PCM samples for a 1-bit PDM stream ``bits`` (one per pdm sample).

    Returns one output code per R input bits, bit-exact to the RTL ``cic_decimator``
    (two's-complement accumulators sized to ACC_W). The stimulus convention is the
    same as ``test/test_pdm_cic.py``: ``bits[k]`` is the PDM data sampled on the
    k-th pdm_clk rising edge.
    """
    return cic_decimate(bits, n=n, r=r, m=m, in_w=IN_W)
