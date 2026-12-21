# cocotb classic flow. LibreLane nix-shell: SIM=verilator.
# Sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_i2s.v
TOPLEVEL = tt_um_i2s
MODULE = test_i2s

include $(shell cocotb-config --makefiles)/Makefile.sim
