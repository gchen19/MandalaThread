#!/usr/bin/env bash
# Offline fixture capture for the Arc O-2 assertion/waveform-aware verify gate.
#
# Runs iverilog/vvp on the counter (clean + off-by-one mutant) and the 4-state
# FSM (3-state + all-states stimulus) and writes the artifacts the pytest gate
# parses: cocotb-shaped JUnit results.xml, a VCD waveform, and coverage JSON.
#
# CI does NOT run this (no iverilog at pytest time). The committed
# tests/fixtures/verify/*.xml / *.vcd / coverage_*.json are the gate inputs.
# Re-run this only to regenerate the fixtures (needs iverilog/vvp on PATH):
#
#   bash tests/fixtures/verify/capture/capture.sh
set -euo pipefail
cd "$(dirname "$0")"
OUTDIR="$(cd ../ && pwd)"          # tests/fixtures/verify
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# --- counter: clean (pass) + off-by-one mutant (fails at cycle 255) ---------
iverilog -g2012 -o "$WORK/clean.vvp"  counter_tb.v counter_clean.v
vvp "$WORK/clean.vvp" "+XML=$OUTDIR/counter_clean.results.xml" \
                      "+VCD=$OUTDIR/counter_clean.vcd" >/dev/null
echo "wrote counter_clean.results.xml + counter_clean.vcd"

iverilog -g2012 -o "$WORK/mutant.vvp" counter_tb.v counter_mutant.v
vvp "$WORK/mutant.vvp" "+XML=$OUTDIR/counter_mutant.results.xml" \
                       "+VCD=$OUTDIR/counter_mutant.vcd" >/dev/null
echo "wrote counter_mutant.results.xml + counter_mutant.vcd"

# --- FSM coverage: 3-state stimulus (misses DONE) + all-states --------------
iverilog -g2012 -Pfsm_tb.STOP=0 -o "$WORK/cov3.vvp" fsm_tb.v fsm.v
vvp "$WORK/cov3.vvp" "+COV=$OUTDIR/coverage_3state.json" >/dev/null
echo "wrote coverage_3state.json"

iverilog -g2012 -Pfsm_tb.STOP=1 -o "$WORK/cov4.vvp" fsm_tb.v fsm.v
vvp "$WORK/cov4.vvp" "+COV=$OUTDIR/coverage_allstates.json" >/dev/null
echo "wrote coverage_allstates.json"
