"""SoC Arc S-4 — O-7 LEC bridge gate for the RTOS SoC bus (soc_rtos_bus).

The S-4 acceptance includes an O-7 logical-equivalence check that the sim-proven
RTL == the synthesized netlist (the honest bridge between the RTL we validate in
full-chip sim and the gate-level netlist S-5 hardens). This is the (clean, mutant)
LEC oracle for the RTOS SoC's interconnect:

* **clean**  — soc_rtos_bus RTL vs a faithful yosys netlist proves *equivalent*,
  with no counterexample.
* **mutant** — the same RTL vs a netlist with one swapped decode gate (an OR
  flipped to AND in the memory-window decode) proves *not equivalent* AND returns
  a **distinguishing counterexample** input vector.

Like tests/test_lec.py, this parses yosys miter+SAT output captured offline and
committed under designs/soc_rtos/test/lec/*.yosys.log, so the always-run pytest
gate never needs yosys/SBY on PATH (CI parity). The live end-to-end run is
``mandalathread lec`` under nix (see docs/work/14-system-verification.md). No new
Python deps — lec.py parsing is pure-Python.
"""

from __future__ import annotations

from pathlib import Path

from mandalathread.lec import parse_lec_log

FIX = Path(__file__).parent.parent / "designs" / "soc_rtos" / "test" / "lec"
TOP = "soc_rtos_bus"


def test_soc_rtos_bus_clean_proves_equivalent():
    """RTL vs the faithful netlist must prove equivalent, with no counterexample."""
    log = (FIX / "clean.yosys.log").read_text()
    result = parse_lec_log(log, top=TOP)
    assert result.conclusive
    assert result.equivalent is True
    assert result.counterexample is None
    assert result.error == ""


def test_soc_rtos_bus_mutant_reports_not_equivalent_with_counterexample():
    """RTL vs the swapped-gate netlist must prove NOT equivalent AND return a
    distinguishing counterexample (an input vector), not a bare verdict."""
    log = (FIX / "mutant.yosys.log").read_text()
    result = parse_lec_log(log, top=TOP)
    assert result.conclusive
    assert result.equivalent is False
    assert result.counterexample is not None
    # the counterexample is design inputs only — the miter `trigger` is stripped.
    assert "trigger" not in result.counterexample
    assert len(result.counterexample) > 0
    assert all(v in (0, 1) for v in result.counterexample.values())


def test_soc_rtos_bus_counterexample_drives_the_decode():
    """The mutant flips a gate in the memory-window address decode, so the
    distinguishing counterexample must constrain the master address / strobe — the
    inputs that select a slave. (A counterexample that didn't touch the decode
    would not distinguish the two models.)"""
    log = (FIX / "mutant.yosys.log").read_text()
    cex = parse_lec_log(log, top=TOP).counterexample
    assert cex is not None
    # the address bus and strobe are the decode inputs; at least one must appear.
    decode_inputs = [k for k in cex if k.startswith("in_m_adr") or k == "in_m_stb"]
    assert decode_inputs, (
        f"counterexample {sorted(cex)} does not constrain any decode input "
        f"(m_adr*/m_stb) — it would not distinguish the swapped decode gate"
    )
