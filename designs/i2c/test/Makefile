# cocotb classic flow. In the LibreLane nix-shell: SIM=verilator.
# In the Claude Code sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_i2c.v
TOPLEVEL = tt_um_i2c
MODULE = test_i2c

include $(shell cocotb-config --makefiles)/Makefile.sim
