# cocotb classic flow. LibreLane nix-shell: SIM=verilator.
# Sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
# NUM_SLOTS overrides the design parameter (also exported to the test) so the
# same suite re-runs at a 2nd slot count: `make SIM=icarus NUM_SLOTS=2`.
SIM ?= verilator
TOPLEVEL_LANG = verilog
NUM_SLOTS ?= 4
export NUM_SLOTS

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_tdm.v
TOPLEVEL = tt_um_tdm
MODULE = test_tdm

ifeq ($(SIM),icarus)
COMPILE_ARGS += -Ptt_um_tdm.NUM_SLOTS=$(NUM_SLOTS)
else
COMPILE_ARGS += -GNUM_SLOTS=$(NUM_SLOTS)
endif

include $(shell cocotb-config --makefiles)/Makefile.sim
