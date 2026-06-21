"""cocotb bench for the S-4 (b) Spike instruction-lockstep co-sim.

Runs the standard-RV32IM lockstep program on the PicoRV32 core (lockstep_top,
flop RAM windowed at 0x8000_0000) and records the core's committed instruction-PC
stream (each cycle pc_valid pulses). It then loads Spike's commit-PC trace
(produced offline by spike/run_spike.sh and committed under fw_hex/spike_pc.txt)
and compares the two retire-by-retire — the lockstep oracle. On a mismatch it
reports the FIRST-DIVERGENCE instruction index + the two PCs (Arc O-3's
first-divergence pattern, at ISA granularity), not a vague pass/fail.

  CLEAN
    * The core's executed-PC stream matches Spike's commit trace instruction-for-
      instruction up to the program's spin loop. Zero divergence.

  MUTANT_ISA  (-DMUTANT_ISA: ENABLE_DIV=0, the core drops hardware M-extension
               multiply)
    * The lockstep program divides, so dropping DIV traps (CATCH_ILLINSN): the
      core's PC stream diverges from Spike's. Caught + LOCALIZED as the first
      instruction index where the two PCs differ — a first-divergence report, not
      a vague fail. (Proves the Spike sub-gate actually guards.)

The committed spike_pc.txt makes the clean comparison reproducible WITHOUT spike
on PATH (CI parity); the live spike run is spike/run_spike.sh under nix.
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles

MUTANT = os.environ.get("MUTANT", "")

# the program reaches its spin loop here (lockstep.c run() for(;;)); stop the
# core trace when the PC enters the spin so it is bounded like Spike's.
SPIN_PC = 0x800000CC
MAX_RETIRE = 4000          # plenty for the ~1305-instruction program
RESET_CYCLES = 6


def _spike_trace():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "fw_hex", "spike_pc.txt")
    with open(path) as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, RESET_CYCLES)
    dut.rst.value = 0
    await RisingEdge(dut.clk)


async def core_pc_trace(dut, max_retire, budget=2_000_000):
    """Record the core's COMMITTED instruction PCs until the spin loop / budget.

    Uses PicoRV32's retire strobe (launch_next_insn) and the committed PC
    (dbg_insn_addr, registered on the launch), NOT the raw mem_instr fetch — the
    fetch stream includes the squashed sequential prefetch after a taken branch,
    which never retires and must not appear in the lockstep comparison.
    """
    pcs = []
    cyc = 0
    launched = False
    while cyc < budget and len(pcs) < max_retire:
        await RisingEdge(dut.clk)
        cyc += 1
        try:
            # dbg_insn_addr is registered on launch_next_insn, so the committed PC
            # is valid the cycle AFTER the strobe.
            if launched:
                pc = int(dut.u_cpu.dbg_insn_addr.value)
                pcs.append(pc)
                if pc == SPIN_PC:
                    break
            launched = int(dut.u_cpu.launch_next_insn.value) == 1
            # a trap (e.g. illegal divu under the mutant) halts retirement — stop
            # promptly; the short trace is itself the divergence.
            if int(dut.trap.value) == 1:
                break
        except ValueError:
            launched = False
            continue
    return pcs


def first_divergence(core, spike):
    """Return (index, core_pc, spike_pc) of the first differing PC, or None."""
    n = min(len(core), len(spike))
    for i in range(n):
        if core[i] != spike[i]:
            return (i, core[i], spike[i])
    if len(core) != len(spike):
        # one ran longer — the first "extra" step is the divergence point
        i = n
        c = core[i] if i < len(core) else None
        s = spike[i] if i < len(spike) else None
        return (i, c, s)
    return None


# ===========================================================================
@cocotb.test()
async def test_spike_lockstep(dut):
    await reset(dut)
    # the ISA mutant traps on the first divu and stops launching instructions, so
    # cap its trace short (the trap IS the divergence); the clean run reaches the
    # spin loop. core_pc_trace stops at SPIN_PC or when no more instructions retire.
    core = await core_pc_trace(dut, MAX_RETIRE,
                               budget=(200_000 if MUTANT == "ISA" else 2_000_000))
    spike = _spike_trace()

    # align both to the program window (drop any pre-program reset/ROM PCs)
    core = [p for p in core if p >= 0x80000000]
    # the core trace ends AT the spin PC; Spike's ends just before it. Compare the
    # common prefix up to (but not including) the spin entry.
    if core and core[-1] == SPIN_PC:
        core = core[:-1]

    div = first_divergence(core, spike)

    if MUTANT == "ISA":
        # the mutant traps on divu -> its committed stream stops far short of
        # Spike's; first_divergence flags the first PC that differs (or the point
        # the core stopped retiring). A trap that halts the core is exactly the
        # divergence we want to localize.
        assert div is not None, (
            f"MUTANT_ISA not caught — the core's {len(core)}-PC stream matched "
            f"Spike's {len(spike)}-PC trace despite ENABLE_DIV=0")
        idx, cpc, spc = div
        cps = f"0x{cpc:08x}" if cpc is not None else "<end>"
        sps = f"0x{spc:08x}" if spc is not None else "<end>"
        dut._log.info(
            f"MUTANT_ISA: caught — FIRST DIVERGENCE at retired instruction "
            f"#{idx}: core PC {cps} vs Spike PC {sps}")
        return

    # ---- CLEAN ----
    assert len(core) > 100, f"core produced too few PCs ({len(core)}) — did it run?"
    assert div is None, (
        f"core diverged from Spike at retired instruction #{div[0]}: "
        f"core PC 0x{div[1]:08x} vs Spike PC 0x{div[2]:08x}")
    assert len(core) == len(spike), (
        f"trace lengths differ: core {len(core)} vs Spike {len(spike)} "
        f"(no PC divergence, but a different retire count)")

    dut._log.info(
        f"CLEAN: PicoRV32 core and Spike agree retire-by-retire over "
        f"{len(core)} instructions — ZERO divergence (instruction lockstep)")
