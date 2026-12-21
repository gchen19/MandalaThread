# cocotb classic flow. LibreLane nix-shell: SIM=verilator.
# Sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
# Compiles BOTH source files (top + reused cic_decimator).
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_ds_adc.v $(shell pwd)/../src/cic_decimator.v
TOPLEVEL = tt_um_ds_adc
MODULE = test_ds_adc

include $(shell cocotb-config --makefiles)/Makefile.sim
