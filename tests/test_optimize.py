from mandalathread.flow import RunResult
from mandalathread.models import Area, Power, RunMetrics, Signoff, Timing
from mandalathread.optimize import (
    PPAPoint, dominates, optimize, pareto_front, sweep_configs,
)


def _metrics(area, wns, power=1e-4, util=50.0, drc=0):
    return RunMetrics(
        timing=Timing(wns_ns=wns, hold_violations=0),
        area=Area(die_area_um2=area, utilization_pct=util, instance_count=100),
        power=Power(total_w=power),
        signoff=Signoff(drc_pass=(drc == 0), lvs_pass=True, antenna_pass=True,
                        drc_violation_count=drc),
    )


def _ok(m):
    return RunResult(success=True, returncode=0, metrics=m)


def test_sweep_configs_per_axis_and_dedup():
    cfgs = sweep_configs({"FP_CORE_UTIL": 50}, {"FP_CORE_UTIL": [50, 60, 70]})
    assert sorted(c["FP_CORE_UTIL"] for c in cfgs) == [50, 60, 70]  # base 50 deduped


def test_dominates_and_pareto_front():
    objs = [("area_um2", "min"), ("wns_ns", "max")]
    a = PPAPoint(config={}, area_um2=100, wns_ns=0.5, clean=True)  # small + slack
    b = PPAPoint(config={}, area_um2=200, wns_ns=0.3, clean=True)  # dominated by a
    c = PPAPoint(config={}, area_um2=80, wns_ns=0.2, clean=True)   # smaller, less slack
    assert dominates(a, b, objs) is True
    assert dominates(a, c, objs) is False  # trade-off, neither dominates
    front = pareto_front([a, b, c], objs)
    assert a in front and c in front and b not in front


def test_unclean_points_excluded_from_frontier():
    objs = [("area_um2", "min")]
    clean = PPAPoint(config={}, area_um2=100, clean=True)
    dirty = PPAPoint(config={}, area_um2=50, clean=False)  # smaller but not clean
    assert pareto_front([clean, dirty], objs) == [clean]


def test_optimize_reports_tradeoff_frontier():
    # Higher util -> smaller die but tighter timing (a real PPA trade-off); util > 80
    # over-packs and isn't clean.
    def run_fn(config):
        u = config.get("FP_CORE_UTIL", 50)
        if u > 80:
            return _ok(_metrics(area=10000 - u * 40, wns=0.1, drc=5))  # not clean
        return _ok(_metrics(area=10000 - u * 40, wns=1.0 - u * 0.008, util=float(u)))

    result = optimize(run_fn, {"FP_CORE_UTIL": 50},
                      {"FP_CORE_UTIL": [50, 60, 70, 80, 90]})

    assert all(p.clean for p in result.frontier)
    assert len(result.frontier) == 4  # 90 unclean; 50..80 are a trade-off
    assert result.best["area_um2"].config["FP_CORE_UTIL"] == 80  # densest clean
    assert result.best["wns_ns"].config["FP_CORE_UTIL"] == 50    # most slack
