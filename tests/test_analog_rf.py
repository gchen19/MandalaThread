"""S-parameters: the figures are checked on networks whose values are known (a series R-L,
an R-L in parallel with C, a matched line), so no field solver is needed."""

import math
import sys

import pytest

from mandalathread.analog import rf
from mandalathread.analog.models import AnalogSpec, Direction, MetricSpec

# --- captured fixtures (analytic; see the generator in spikes/analog-a5-em) --------------

# Series R=2 ohm, L=0.5 nH one-port -> exact L/Q recovery, no in-band SRF.
INDUCTOR_S1P = """\
! ideal series R-L: R=2 ohm, L=0.5 nH
# GHz S DB R 50
1      -0.692501 +172.7980
2      -0.684406 +165.6527
5      -0.632647 +145.0710
10     -0.498167 +115.6569
20     -0.269339 +76.9891
"""

# R-L (2 ohm / 0.5 nH) in parallel with C=0.2 pF -> self-resonates ~14.7 GHz.
INDUCTOR_SRF_S1P = """\
# GHz S RI R 50
1      -0.91547010 +0.11595950
2      -0.89233230 +0.23164840
5      -0.71737379 +0.56939876
10     +0.03494161 +0.89947136
12     +0.45745092 +0.77435489
14     +0.79639629 +0.43531723
16     +0.92370887 -0.02250963
18     +0.83348595 -0.44072642
20     +0.62182118 -0.73026358
25     +0.06625011 -0.98061885
"""

# Matched ~50 ohm low-loss 2-port line (S11 S21 S12 S22, reciprocal & symmetric).
MSL_S2P = """\
# GHz S DB R 50
1      -27.7000 +60.000 -0.0500 -20.000 -0.0500 -20.000 -27.7000 +60.000
5      -26.5000 +60.000 -0.2500 -100.000 -0.2500 -100.000 -26.5000 +60.000
10     -25.0000 +60.000 -0.5000 -200.000 -0.5000 -200.000 -25.0000 +60.000
15     -23.5000 +60.000 -0.7500 -300.000 -0.7500 -300.000 -23.5000 +60.000
20     -22.0000 +60.000 -1.0000 -400.000 -1.0000 -400.000 -22.0000 +60.000
"""


# --- parsing ------------------------------------------------------------------------------

def test_parse_one_port_db_units_and_freq_scaling():
    net = rf.parse_touchstone(INDUCTOR_S1P, ports=1)
    assert net.ports == 1
    assert net.z0 == 50.0
    assert len(net.freqs) == 5
    # GHz scaled to Hz, ascending.
    assert net.freqs[0] == 1e9 and net.freqs[-1] == 20e9


def test_parse_two_port_unwraps_s21_ordering():
    net = rf.parse_touchstone(MSL_S2P, ports=2)
    assert net.ports == 2
    # Touchstone lists S11 S21 S12 S22; s_db(2,1) must read the transmission term (-0.5 dB
    # at 10 GHz), NOT the (1,2) slot. If ordering were wrong this would read S12's value
    # (identical here by symmetry) — so also check the matrix is correctly transposed.
    assert math.isclose(net.s_db(2, 1, 10e9), -0.5, abs_tol=1e-3)
    assert math.isclose(net.s_db(1, 1, 10e9), -25.0, abs_tol=1e-3)


def test_ri_format_parses_complex_directly():
    net = rf.parse_touchstone(INDUCTOR_SRF_S1P, ports=1)
    s11_1ghz = net.s_param(1, 1, 1e9)
    assert math.isclose(s11_1ghz.real, -0.9154701, abs_tol=1e-6)
    assert math.isclose(s11_1ghz.imag, 0.1159595, abs_tol=1e-6)


# --- figure-of-merit derivations ----------------------------------------------------------

def test_inductor_L_and_Q_recovered_from_s11():
    net = rf.parse_touchstone(INDUCTOR_S1P, ports=1)
    # Known model: L=0.5 nH, R=2 ohm -> Q = wL/R = 7.854 at 5 GHz.
    assert math.isclose(net.inductance(5e9) * 1e9, 0.5, rel_tol=2e-3)
    assert math.isclose(net.quality_factor(5e9), 7.854, rel_tol=2e-3)


def test_pure_inductor_has_no_self_resonance():
    net = rf.parse_touchstone(INDUCTOR_S1P, ports=1)
    assert net.self_resonant_freq() is None  # stays inductive over the band


def test_self_resonant_frequency_interpolated():
    net = rf.parse_touchstone(INDUCTOR_SRF_S1P, ports=1)
    srf = net.self_resonant_freq()
    assert srf is not None
    assert math.isclose(srf / 1e9, 14.69, abs_tol=0.05)  # Im(Z) zero-crossing


def test_nearest_index_selects_closest_sample():
    net = rf.parse_touchstone(MSL_S2P, ports=2)
    assert net.freqs[net.nearest_index(11e9)] == 10e9  # 11 GHz closer to 10 than 15


# --- typed ingest + the AnalogSpec signoff oracle -----------------------------------------

def test_ingest_two_port_signs_off_clean():
    spec = AnalogSpec("msl_line", {
        "s21_db": MetricSpec("s21_db", Direction.MIN, limit=-1.0, unit="dB"),
        "s11_db": MetricSpec("s11_db", Direction.MAX, limit=-15.0, unit="dB"),
    })
    res = rf.ingest_touchstone(MSL_S2P, at_hz=10e9, spec=spec, kind="twoport")
    assert res.checks == {"s21_db": True, "s11_db": True}
    assert res.clean is True
    assert res.network.ports == 2
    assert res.to_dict()["measurements"]["s21_db"]["unit"] == "dB"


def test_ingest_flags_an_out_of_spec_line():
    # A tighter insertion-loss target the 20 GHz point (-1.0 dB) just misses.
    spec = AnalogSpec("msl_tight", {
        "s21_db": MetricSpec("s21_db", Direction.MIN, limit=-0.9, unit="dB"),
    })
    res = rf.ingest_touchstone(MSL_S2P, at_hz=20e9, spec=spec, kind="twoport")
    assert res.clean is False
    assert res.failures == ["s21_db"]


def test_ingest_inductor_auto_kind_by_port_count():
    spec = AnalogSpec("ind", {
        "q": MetricSpec("q", Direction.MIN, limit=5.0),
        "l_nh": MetricSpec("l_nh", Direction.RANGE, lo=0.4, hi=0.6, unit="nH"),
    })
    res = rf.ingest_touchstone(INDUCTOR_S1P, at_hz=5e9, spec=spec)  # kind="auto" -> 1-port
    assert res.clean is True
    assert "l_nh" in res.measurements and "q" in res.measurements


def test_rfresult_unjudged_without_spec():
    res = rf.ingest_touchstone(MSL_S2P, at_hz=10e9)
    assert res.clean is None
    assert res.checks == {}


# --- no result without a solve --------------------------------------------------------------

def test_a_file_that_is_missing_or_cut_off_is_an_error(tmp_path):
    for source in (tmp_path / "none.s1p", str(tmp_path / "none.s1p")):
        with pytest.raises(FileNotFoundError):
            rf.parse_touchstone(source)
    f = tmp_path / "x.s2p"
    for text in ("", "# GHz S DB R 50\n", MSL_S2P[:-30], MSL_S2P.replace(" S ", " Z "),
                 "# GHz S RI R 50\n1 nan 0 0 0 0 0 0 0\n"):
        f.write_text(text)
        with pytest.raises(ValueError):
            rf.parse_touchstone(f)


def test_a_frequency_outside_the_sweep_is_an_error():
    with pytest.raises(ValueError, match="outside the sweep"):
        rf.ingest_touchstone(MSL_S2P, at_hz=60e9)


def test_figures_belong_to_the_sampled_frequency():
    r = rf.ingest_touchstone(INDUCTOR_S1P, at_hz=6e9)
    assert r.at_hz == 5e9
    assert math.isclose(r.measurements["l_nh"].value, 0.5, rel_tol=2e-3)


def _solve(tmp_path, code):
    (tmp_path / "solve.py").write_text(code)
    return rf.EmRunner(tmp_path / "solve.py", tmp_path / "out.s1p", at_hz=5e9,
                       use_nix=False, driver=[sys.executable]).run()


def test_runner_reads_only_what_the_solver_wrote(tmp_path):
    out = tmp_path / "out.s1p"
    write = f"open('out.s1p', 'w').write({INDUCTOR_S1P!r})\n"
    with pytest.raises(RuntimeError, match="did not write"):
        _solve(tmp_path, "pass")
    out.write_text(INDUCTOR_SRF_S1P)  # left over from an earlier run
    with pytest.raises(RuntimeError, match="did not write"):
        _solve(tmp_path, "pass")
    with pytest.raises(RuntimeError, match="mesh too coarse"):
        _solve(tmp_path, write + "raise SystemExit('mesh too coarse')")
    assert math.isclose(_solve(tmp_path, write).measurements["l_nh"].value, 0.5,
                        rel_tol=2e-3)


def test_an_open_circuit_has_no_impedance_but_a_resonance_can_still_be_found():
    text = "# GHz S RI R 50\n1 0 0.5\n2 1 0\n3 0 -0.5\n"
    with pytest.raises(ValueError, match="open circuit"):
        rf.ingest_touchstone(text, at_hz=2e9)
    assert rf.parse_touchstone(text).self_resonant_freq() == pytest.approx(2e9)


def test_figures_that_do_not_fit_the_ports_are_an_error():
    for kind in ("twoport", "inducter"):
        with pytest.raises(ValueError, match=kind):
            rf.ingest_touchstone(INDUCTOR_S1P, at_hz=5e9, kind=kind)
