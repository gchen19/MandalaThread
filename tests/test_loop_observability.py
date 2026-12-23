"""Gate for observability arc O-8: loop self-observability.

The (clean, mutant) oracle (roadmap "Gate philosophy"), applied to the loop's own
audit surface — a detector that records nothing passes any happy-only test, so the
gate is a *pair*:

* **Happy path** — an iterate run produces one ``Decision`` per iteration (recipe,
  rationale, guard_result), per-step runtime is ingested with the slowest step
  identified, and ``mandalathread why`` reproduces the trail.
* **Falsifiability twin** — a run where the regression guard *reverts* a fix: the
  decision log must record the revert **and NAME the regressed metric**. A trail
  that omits the revert (or names no metric) fails this half.

CRITICAL CI CONSTRAINT: no EDA tool runs at pytest time. Decision data is produced
in-process from constructed ``IterateResult``/history objects; per-step timing
parses from **committed** ``*.process_stats.json`` fixtures under
``tests/fixtures/steptiming/`` (captured once from a real LibreLane run). No live
iterate/harden is required.
"""

from __future__ import annotations

import json
from pathlib import Path

from mandalathread import history
from mandalathread.flow import RunResult
from mandalathread.iterate import iterate
from mandalathread.models import (
    Area,
    OutcomeClass,
    Provenance,
    Routing,
    RunMetrics,
    Signoff,
    Timing,
)
from mandalathread import report, steptiming

FIX = Path(__file__).parent / "fixtures" / "steptiming" / "run_clean"


# --- constructed trajectories ----------------------------------------------
def _converge_run_fn():
    """Antenna violation → a wider repair fixes it (no regression) → clean."""
    def run_fn(config):
        if config.get("DRT_ANTENNA_REPAIR_ITERS"):
            # Antenna fixed; WNS unchanged (no guarded-metric regression) -> clean.
            m = RunMetrics(
                timing=Timing(wns_ns=0.120, setup_violations=0, hold_violations=0),
                signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
                area=Area(instance_count=1226),
                routing=Routing(antenna_violations=0),
            )
        else:
            m = RunMetrics(
                timing=Timing(wns_ns=0.120, setup_violations=0, hold_violations=0),
                signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=False),
                area=Area(instance_count=1226),
                routing=Routing(antenna_violations=2),
            )
        return RunResult(success=True, returncode=0, metrics=m)

    return run_fn


def _revert_run_fn():
    """A wider repair fixes the antenna but REGRESSES WNS → the guard reverts."""
    def run_fn(config):
        if config.get("DRT_ANTENNA_REPAIR_ITERS"):
            m = RunMetrics(
                timing=Timing(wns_ns=-0.250, setup_violations=3, hold_violations=0),
                signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
                area=Area(instance_count=1226),
                routing=Routing(antenna_violations=0),
            )
        else:
            m = RunMetrics(
                timing=Timing(wns_ns=0.120, setup_violations=0, hold_violations=0),
                signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=False),
                area=Area(instance_count=1226),
                routing=Routing(antenna_violations=2),
            )
        return RunResult(success=True, returncode=0, metrics=m)

    return run_fn


# --- happy path: one Decision per iteration --------------------------------
def test_happy_one_decision_per_iteration() -> None:
    result = iterate(_converge_run_fn(), {"DESIGN_NAME": "x"}, budget=5)
    assert result.converged is True
    trail = history.decisions(result)
    # One decision per iteration, in flow order.
    assert len(trail) == len(result.iterations)
    assert [d.index for d in trail] == list(range(len(trail)))
    # Each carries the chosen recipe, a rationale, and a guard outcome.
    first, last = trail[0], trail[-1]
    assert first.recipe == "antenna_repair_effort"
    assert first.rationale  # non-empty rationale
    assert first.alternatives["DRT_ANTENNA_REPAIR_ITERS"] == 10
    assert first.confidence == "high"  # an auto recipe that changed the config
    assert first.guard_result == "ok"  # no regression on the happy path
    assert last.recipe == "accepted"
    assert last.guard_result == "ok"


# --- falsifiability twin: the guard revert is logged + names the metric -----
def test_revert_is_logged_and_names_regressed_metric() -> None:
    result = iterate(_revert_run_fn(), {"DESIGN_NAME": "x"}, budget=5)
    assert result.final_outcome is OutcomeClass.NEEDS_JUDGMENT
    trail = history.decisions(result)
    reverts = [d for d in trail if d.recipe == "revert"]
    # The revert MUST be present (a trail that omits it fails this half).
    assert len(reverts) == 1, f"expected one revert decision, got {trail}"
    rev = reverts[0]
    # ...and it must NAME the regressed metric (WNS) with the before/after values.
    assert rev.guard_result != "ok"
    assert "revert" in rev.guard_result.lower()
    assert "WNS" in rev.guard_result
    assert "+0.120" in rev.guard_result and "-0.250" in rev.guard_result
    # The fix that was reverted is named so a reviewer can trace it.
    assert "antenna_repair_effort" in rev.guard_result


def test_clean_trail_records_no_revert() -> None:
    """The clean twin: a converging run logs ZERO reverts (no false positive)."""
    result = iterate(_converge_run_fn(), {"DESIGN_NAME": "x"}, budget=5)
    trail = history.decisions(result)
    assert all(d.guard_result == "ok" for d in trail)
    assert not any(d.recipe == "revert" for d in trail)


# --- mandalathread why reproduces the trail -----------------------------------
def test_why_reproduces_persisted_trail(tmp_path: Path) -> None:
    result = iterate(_revert_run_fn(), {"DESIGN_NAME": "x"}, budget=5)
    path = history.append_decisions(tmp_path, result, run_id="RUN_test")
    assert path.exists()
    records = history.load_decisions(tmp_path)
    assert len(records) == 1
    rec = records[0]
    assert rec["run_id"] == "RUN_test"
    assert rec["final_outcome"] == "needs_judgment"
    # The persisted trail carries the same revert + named metric the live run did.
    revert = [d for d in rec["decisions"] if d["recipe"] == "revert"]
    assert len(revert) == 1
    assert "WNS" in revert[0]["guard_result"]


def test_why_cli_prints_latest(tmp_path: Path, capsys) -> None:
    from mandalathread.cli import main

    result = iterate(_converge_run_fn(), {"DESIGN_NAME": "x"}, budget=5)
    history.append_decisions(tmp_path, result, run_id="RUN_a")
    rc = main(["why", str(tmp_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["run_id"] == "RUN_a"
    assert out["converged"] is True
    assert [d["recipe"] for d in out["decisions"]][-1] == "accepted"


def test_why_cli_missing_log_errors(tmp_path: Path) -> None:
    from mandalathread.cli import main

    assert main(["why", str(tmp_path)]) == 1  # no decisions.jsonl yet


# --- per-step runtime: slowest step is identified ---------------------------
def test_step_timings_parsed_from_committed_fixtures() -> None:
    runtimes, peaks = steptiming.step_timings_from_run(FIX)
    # All six committed steps parsed.
    assert "35-openroad-cts" in runtimes
    assert "44-openroad-detailedrouting" in runtimes
    # The slowest step is CTS at 6.441 s (localization is part of the oracle).
    slowest = steptiming.slowest_steps(runtimes)
    assert slowest[0][0] == "35-openroad-cts"
    assert abs(slowest[0][1] - 6.441) < 1e-3
    # The hungriest step (peak RSS) is detailed routing at 537 MiB.
    hungriest = steptiming.peak_mem_steps(peaks)
    assert hungriest[0][0] == "44-openroad-detailedrouting"
    assert abs(hungriest[0][1] - 537.0) < 1e-3


def test_runtime_parsing_units() -> None:
    assert abs(steptiming.parse_runtime("00:00:06.441") - 6.441) < 1e-9
    assert abs(steptiming.parse_runtime("00:01:06.441") - 66.441) < 1e-9
    assert abs(steptiming.parse_runtime("01:00:00") - 3600.0) < 1e-9
    assert steptiming.parse_runtime("garbage") is None
    assert abs(steptiming.parse_memory_mib("200MiB") - 200.0) < 1e-9
    assert abs(steptiming.parse_memory_mib("1.5GiB") - 1536.0) < 1e-9
    assert abs(steptiming.parse_memory_mib("512KiB") - 0.5) < 1e-9
    assert steptiming.parse_memory_mib("nope") is None


def test_provenance_surfaces_slowest_step() -> None:
    runtimes, peaks = steptiming.step_timings_from_run(FIX)
    prov = Provenance(per_step_runtime=runtimes, per_step_peak_mem=peaks)
    assert prov.slowest_step[0] == "35-openroad-cts"
    assert prov.total_runtime_s is not None and prov.total_runtime_s > 6.441
    # Empty provenance: no slowest step, no total (None is the honest "not timed").
    assert Provenance().slowest_step is None
    assert Provenance().total_runtime_s is None


def test_ingest_populates_per_step_timing() -> None:
    """ingest_run wires per-step timing onto Provenance from a real run dir."""
    from mandalathread import ingest

    rm = ingest.ingest_run(FIX)
    assert rm.provenance.slowest_step == ("35-openroad-cts", 6.441)
    assert rm.provenance.peak_mem_steps[0] == ("44-openroad-detailedrouting", 537.0)
    # The new fields round-trip through to_dict (serialisable provenance).
    prov_d = rm.to_dict()["provenance"]
    assert "35-openroad-cts" in prov_d["per_step_runtime"]
    assert "35-openroad-cts" in prov_d["per_step_peak_mem"]


def test_trajectory_card_shows_slowest_steps() -> None:
    """The slowest-steps section appears on the trajectory card when the final run
    carries per-step timing (the additive O-8 hook), and is silent without it."""
    runtimes, peaks = steptiming.step_timings_from_run(FIX)

    def run_fn(config):
        m = RunMetrics(
            timing=Timing(wns_ns=0.0, hold_violations=0),
            signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
            provenance=Provenance(
                per_step_runtime=runtimes, per_step_peak_mem=peaks
            ),
        )
        return RunResult(success=True, returncode=0, metrics=m)

    result = iterate(run_fn, {"DESIGN_NAME": "x"}, budget=2)
    md = report.render_trajectory(result, "x")
    assert "## Slowest steps (final run)" in md
    assert "`35-openroad-cts`" in md  # the named slowest step
    assert "6.441 s" in md

    # A run with no per-step timing: the section is silent (no false noise).
    def bare_run_fn(config):
        m = RunMetrics(
            timing=Timing(wns_ns=0.0, hold_violations=0),
            signoff=Signoff(drc_pass=True, lvs_pass=True, antenna_pass=True),
        )
        return RunResult(success=True, returncode=0, metrics=m)

    bare = iterate(bare_run_fn, {"DESIGN_NAME": "x"}, budget=2)
    assert "## Slowest steps" not in report.render_trajectory(bare, "x")
