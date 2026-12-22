from mandalathread.judgment import Candidate, JudgmentContext, build_context, heuristic_judge
from mandalathread.models import Area, RunMetrics, Signoff, Timing


def _large_setup() -> RunMetrics:
    return RunMetrics(
        timing=Timing(wns_ns=-2.0, clock_period_ns=10.0, hold_violations=0),
        signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
    )


def test_build_context_collects_non_auto_candidates():
    ctx = build_context("escalate", _large_setup(), {"wns_ns": -2.0}, {"CLOCK_PERIOD": 10.0})
    cand = next(c for c in ctx.candidates if c.name == "relax_clock")
    assert cand.proposes == {"CLOCK_PERIOD": 12.6}  # non-auto recipe + its proposal


def test_heuristic_judge_applies_first_actionable_candidate():
    ctx = build_context("escalate", _large_setup(), {}, {"CLOCK_PERIOD": 10.0})
    assert heuristic_judge(ctx) == {"CLOCK_PERIOD": 12.6}


def test_heuristic_judge_declines_when_no_actionable_candidate():
    # near_zero_cells matches but proposes {} (a design bug, not a knob) -> decline.
    ctx = build_context("escalate", RunMetrics(area=Area(instance_count=1)), {}, {})
    assert heuristic_judge(ctx) is None


def test_judgment_context_to_dict_is_serialisable():
    ctx = JudgmentContext(
        reason="x", metrics_summary={"a": 1},
        candidates=[Candidate("r", {"K": 1}, "why")], config={}, history=[],
    )
    d = ctx.to_dict()
    assert d["reason"] == "x" and d["candidates"][0]["name"] == "r"
