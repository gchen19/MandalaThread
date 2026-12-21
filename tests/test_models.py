from mandalathread.models import (
    OutcomeClass,
    RunMetrics,
    Signoff,
    Timing,
    Violation,
)


def test_signoff_clean_requires_all_known_and_passing():
    assert Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True).clean is True
    assert Signoff(drc_pass=True, lvs_pass=False, antenna_pass=True).clean is False
    # Unknown (None) anywhere => clean is unknown (None), not False.
    assert Signoff(drc_pass=True, lvs_pass=True, antenna_pass=None).clean is None


def test_timing_setup_met():
    assert Timing(wns_ns=0.0).setup_met is True
    assert Timing(wns_ns=1.5).setup_met is True
    assert Timing(wns_ns=-0.1).setup_met is False
    assert Timing(wns_ns=None).setup_met is None


def test_runmetrics_roundtrips_to_plain_dict():
    rm = RunMetrics()
    rm.signoff.violations.append(Violation(kind="drc", source="magic", count=2))
    d = rm.to_dict()
    assert set(d) >= {"timing", "area", "routing", "signoff", "power", "provenance"}
    assert d["signoff"]["violations"][0]["kind"] == "drc"


def test_outcome_class_values():
    assert OutcomeClass.CLEAN.value == "clean"
    assert OutcomeClass.PATTERN_KNOWN.value == "pattern_known"
