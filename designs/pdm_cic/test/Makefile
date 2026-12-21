# cocotb classic flow. LibreLane nix-shell: SIM=verilator.
# Sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
# Compiles BOTH source files (wrapper + reusable cic_decimator).
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_pdm_cic.v $(shell pwd)/../src/cic_decimator.v
TOPLEVEL = tt_um_pdm_cic
MODULE = test_pdm_cic

include $(shell cocotb-config --makefiles)/Makefile.sim
