# cocotb classic flow for tt_um_qspi_mem (SoC Arc S-1).
# Run inside the LibreLane nix-shell (verilator + cocotb):
#   nix-shell --run 'make -C designs/qspi_mem/test SIM=verilator'
# In the Claude Code sandbox (no nix) run with Icarus instead:
#   PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_mem/test SIM=icarus
#
# The (clean, mutant) oracle is selected by MUTANT={'',A,B}, which both compiles
# the matching +define+ into the RTL and tells the testbench to flip its
# expectations:
#   make SIM=icarus            # CLEAN
#   make SIM=icarus MUTANT=A   # address-decode alias bug
#   make SIM=icarus MUTANT=B   # QSPI command/timing bug
# Each run writes results.xml (JUnit), which `mandalathread verify` ingests.
SIM ?= verilator
TOPLEVEL_LANG = verilog

SRC = $(shell pwd)/../src
VERILOG_SOURCES = \
	$(SRC)/tt_um_qspi_mem.v \
	$(SRC)/wb_fabric.v \
	$(SRC)/qspi_psram_ctrl.v \
	$(SRC)/qspi_flash_ctrl.v \
	$(SRC)/boot_rom.v \
	$(SRC)/scratch_rf.v \
	$(SRC)/host_port.v

TOPLEVEL = tt_um_qspi_mem
MODULE = test_qspi_mem

MUTANT ?=
export MUTANT

ifeq ($(MUTANT),A)
  DEFS = MUTANT_ADDR_DECODE
endif
ifeq ($(MUTANT),B)
  DEFS = MUTANT_QSPI_TIMING
endif

ifneq ($(DEFS),)
  ifeq ($(SIM),icarus)
    COMPILE_ARGS += -D$(DEFS)
  else
    COMPILE_ARGS += +define+$(DEFS)
  endif
endif

# Per-mutant build dir so switching MUTANT never reuses a stale compiled binary
# (the +define+ alone does not invalidate cocotb's sim_build cache).
SIM_BUILD = sim_build_$(SIM)_$(if $(MUTANT),$(MUTANT),clean)

include $(shell cocotb-config --makefiles)/Makefile.sim
