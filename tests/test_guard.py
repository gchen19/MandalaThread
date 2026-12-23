from mandalathread.guard import check_regression
from mandalathread.models import Area, Routing, RunMetrics, Signoff, Timing


def _m(wns=0.0, drc=0, antenna=0, lvs=True, area=1000.0):
    return RunMetrics(
        timing=Timing(wns_ns=wns),
        signoff=Signoff(
            drc_pass=(drc == 0), lvs_pass=lvs, antenna_pass=(antenna == 0),
            drc_violation_count=drc,
        ),
        routing=Routing(antenna_violations=antenna),
        area=Area(die_area_um2=area),
    )


def test_no_regression_when_unchanged_or_better():
    assert check_regression(_m(wns=-0.5, drc=3), _m(wns=0.0, drc=0)) == []  # improved
    assert check_regression(_m(), _m()) == []  # identical


def test_wns_regression_detected():
    assert any("WNS" in r for r in check_regression(_m(wns=0.0), _m(wns=-0.5)))


def test_wns_noise_within_eps_is_not_a_regression():
    assert check_regression(_m(wns=0.0), _m(wns=-0.005)) == []  # below the 0.01 ns eps


def test_drc_regression_detected():
    assert any("DRC" in r for r in check_regression(_m(drc=0), _m(drc=5)))


def test_antenna_regression_detected():
    assert any("antenna" in r for r in check_regression(_m(antenna=0), _m(antenna=2)))


def test_lvs_pass_to_fail_detected():
    assert any("LVS" in r for r in check_regression(_m(lvs=True), _m(lvs=False)))


def test_area_increase_is_not_guarded():
    # Lowering util to fix congestion deliberately grows area — not a regression.
    assert check_regression(_m(area=1000.0), _m(area=5000.0)) == []


def test_losing_positive_margin_is_not_a_regression():
    assert check_regression(_m(wns=3.0), _m(wns=1.0)) == []


def test_new_hold_violation_is_a_regression():
    def run(hold):
        return RunMetrics(raw={"timing__hold__ws": hold, "timing__setup__ws": 1.0})

    assert check_regression(run(0.1), run(-0.2)) == ["hold slack +0.100 → -0.200 ns"]
