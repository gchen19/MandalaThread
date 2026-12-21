# cocotb classic flow. Run inside the LibreLane nix-shell (verilator + cocotb):
#   nix-shell --run 'make -C designs/uart/test SIM=verilator'
# Produces results.xml (JUnit), which `mandalathread verify results.xml` ingests.
SIM ?= verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/../src/tt_um_uart.v
TOPLEVEL = tt_um_uart
MODULE = test_uart

include $(shell cocotb-config --makefiles)/Makefile.sim
