# cocotb classic flow. Run inside the LibreLane nix-shell (verilator + cocotb):
#   nix-shell --run 'make -C designs/spi/test SIM=verilator'
# In the Claude Code sandbox (no nix) run with Icarus instead:
#   PATH=~/TapeWright/.venv/bin:$PATH make -C designs/spi/test SIM=icarus
# Produces results.xml (JUnit), which `tapewright verify results.xml` ingests.
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_spi.v
TOPLEVEL = tt_um_spi
MODULE = test_spi

include $(shell cocotb-config --makefiles)/Makefile.sim
