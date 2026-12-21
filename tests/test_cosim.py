"""Golden-model co-simulation gate for the DSP designs (observability Arc O-3).

This is the (clean, mutant) oracle the roadmap requires. The RTL output streams
were captured **offline** with iverilog (``tests/fixtures/cosim/capture/``) and
committed under ``tests/fixtures/cosim/``; CI has no simulator at pytest time, so
these tests only run numpy golden models against the committed streams via
``mandalathread.verify.diff_streams``. They never shell out to iverilog/cocotb.

The gate proves *sample-accuracy*, not "roughly right":
  * clean twins (pdm tone, pdm full-scale, ds_adc) match the model bit-exact ->
    ``CosimResult.matched`` and **no** ``first_divergence`` (no false positive);
  * three single-fault CIC mutants are each caught **and localized** to the first
    diverging sample with the right error magnitude (a no-op detector fails here).

Localization (the exact ``first_divergence`` sample) is part of the oracle.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from designs._common.cic import cic_decimate
from designs.ds_adc.model import ds_adc_model, ds_modulator
from designs.pdm_cic.model import pdm_cic_model
from mandalathread.models import CosimResult
from mandalathread.verify import diff_streams, format_cosim_result, load_stream

FIX = Path(__file__).parent / "fixtures" / "cosim"


def _stim(period: int, ones: int, n: int):
    """bit[k] == 1 iff (k % period) < ones — the same convention as stimulus.json."""
    return [1 if (k % period) < ones else 0 for k in range(n)]


@pytest.fixture(scope="module")
def stim_params():
    return json.loads((FIX / "stimulus.json").read_text())


# --- stimulus streams, regenerated from the recorded parameters --------------
TONE = _stim(4, 3, 4000)   # density 3/4 -> settles ~768 (within 11-bit range)
FULL = _stim(1, 1, 4000)   # density 1.0 -> reaches full-scale 1024 (needs 11 bits)


# ===========================================================================
# Clean half of the oracle — must be SILENT (no false positives).
# ===========================================================================

def test_pdm_clean_tone_bit_exact():
    rtl = load_stream(FIX / "clean.stream.txt")
    model = pdm_cic_model(TONE)
    res = diff_streams(rtl, model, label="pdm_cic")
    assert res.matched is True
    assert res.first_divergence is None
    assert res.max_abs_error == 0
    assert res.length_mismatch is None


def test_pdm_clean_full_scale_bit_exact():
    rtl = load_stream(FIX / "clean_full.stream.txt")
    model = pdm_cic_model(FULL)
    res = diff_streams(rtl, model, label="pdm_cic_full")
    assert res.matched is True
    assert res.first_divergence is None
    # the clean full-scale design holds DC gain 1024 and never wraps
    assert max(model) == 1024


def test_ds_adc_clean_bit_exact():
    """ds_adc decimator is bit-exact to the RTL for a real modulator stream."""
    bits = ds_modulator(0.7, 4000)
    model = ds_adc_model(bits, osr_sel=1)   # R=32 preset
    rtl = load_stream(FIX / "ds_adc_clean.stream.txt")
    res = diff_streams(rtl, model, label="ds_adc")
    assert res.matched is True
    assert res.first_divergence is None
    # codes track the 0.7 input level (~717) once settled
    assert abs(int(model[-1]) - round(0.7 * 1024)) <= 2


# ===========================================================================
# Mutant half — each must be CAUGHT and LOCALIZED to the first sample.
# ===========================================================================

def test_mutant_a_wrong_decimation_factor():
    """R -> R/2: emits the wrong number of samples and diverges at sample 0."""
    rtl = load_stream(FIX / "mutant_a_decim.stream.txt")
    model = pdm_cic_model(TONE)
    res = diff_streams(rtl, model, label="pdm_cic")
    assert res.matched is False
    # twice as many output samples (decimating by 16 instead of 32)
    assert res.length_mismatch == (len(rtl), len(model))
    assert len(rtl) == 2 * len(model)
    # localization: first window already wrong (half the integration time)
    assert res.first_divergence == 0
    assert res.rtl_value != res.model_value


def test_mutant_b_one_lsb_rounding():
    """+1 LSB on every output: the bug a tolerance-based test would miss."""
    rtl = load_stream(FIX / "mutant_b_lsb.stream.txt")
    model = pdm_cic_model(TONE)
    res = diff_streams(rtl, model, label="pdm_cic")
    assert res.matched is False
    assert res.first_divergence == 0
    assert res.error_at_divergence == 1   # exactly one LSB high
    assert res.max_abs_error == 1
    # a 1-LSB tolerance would hide it; bit-exact (tolerance=0) catches it
    lenient = diff_streams(rtl, model, tolerance=1)
    assert lenient.matched is True


def test_mutant_c_missing_saturation():
    """ACC_W one bit short: overflowing sample wraps to 0 instead of full-scale."""
    rtl = load_stream(FIX / "mutant_c_sat.stream.txt")
    model = pdm_cic_model(FULL)   # clean full-width reference holds 1024
    res = diff_streams(rtl, model, label="pdm_cic")
    assert res.matched is False
    # first two windows are still ramping (<= 1023, fit in 10 bits); the third
    # output is the first to need 1024 -> the undersized DUT wraps to 0 there.
    assert res.first_divergence == 2
    assert res.rtl_value == 0
    assert res.model_value == 1024
    assert res.error_at_divergence == -1024


# ===========================================================================
# diff_streams unit behavior (the helper verify ingests).
# ===========================================================================

def test_diff_streams_equal_is_matched():
    res = diff_streams([1, 2, 3], [1, 2, 3])
    assert res.matched is True
    assert res.first_divergence is None
    assert isinstance(res, CosimResult)
    assert res.to_dict()["matched"] is True


def test_diff_streams_localizes_first_divergence():
    res = diff_streams([1, 2, 9, 4], [1, 2, 3, 4])
    assert res.first_divergence == 2
    assert res.error_at_divergence == 6
    assert res.max_abs_error == 6
    assert res.matched is False


def test_diff_streams_length_mismatch_localized():
    res = diff_streams([1, 2, 3, 4, 5], [1, 2, 3])
    assert res.length_mismatch == (5, 3)
    assert res.first_divergence == 3      # first index the model lacks
    assert res.matched is False


def test_diff_streams_tolerance_band():
    res = diff_streams([10, 11, 12], [10, 10, 10], tolerance=1)
    # |11-10|=1 within tol; |12-10|=2 exceeds -> diverges at sample 2
    assert res.first_divergence == 2
    assert res.matched is False


def test_format_cosim_result_pass_and_fail():
    ok = format_cosim_result(diff_streams([1, 2, 3], [1, 2, 3], label="pdm_cic"))
    assert "PASS" in ok and "pdm_cic" in ok
    bad = format_cosim_result(diff_streams([1, 9, 3], [1, 2, 3], label="pdm_cic"))
    assert "FAIL" in bad and "sample 1" in bad and "err=7" in bad


def test_cic_model_dc_gain_matches_spec():
    """Sanity: the shared CIC reference reproduces the documented DC behavior."""
    assert int(cic_decimate([1] * 300, n=2, r=32, m=1)[-1]) == 1024
    assert int(cic_decimate([0] * 300, n=2, r=32, m=1)[-1]) == 0
    half = cic_decimate(_stim(2, 1, 300), n=2, r=32, m=1)
    assert int(half[-1]) == 512
