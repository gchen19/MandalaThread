# cocotb classic flow. LibreLane nix-shell: SIM=verilator.
# Sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
# Compiles the wrapper + the BEHAVIORAL sim model of the macro (not the blackbox).
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_sram_demo.v \
  $(shell pwd)/../src/sky130_sram_1kbyte_1rw1r_8x1024_8.v
TOPLEVEL = tt_um_sram_demo
MODULE = test_sram_demo

include $(shell cocotb-config --makefiles)/Makefile.sim
