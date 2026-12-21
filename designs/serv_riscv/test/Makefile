# cocotb classic flow. LibreLane nix-shell: SIM=verilator.
# Sandbox (no nix): PATH=~/MandalaThread/.venv/bin:$PATH ... SIM=icarus
SIM ?= verilator
TOPLEVEL_LANG = verilog

SERV = $(shell pwd)/../src/serv
VERILOG_SOURCES = $(shell pwd)/../src/tt_um_serv.v \
  $(SERV)/serv_rf_top.v $(SERV)/serv_top.v $(SERV)/serv_rf_if.v \
  $(SERV)/serv_rf_ram.v $(SERV)/serv_rf_ram_if.v $(SERV)/serv_state.v \
  $(SERV)/serv_decode.v $(SERV)/serv_immdec.v $(SERV)/serv_bufreg.v \
  $(SERV)/serv_bufreg2.v $(SERV)/serv_ctrl.v $(SERV)/serv_alu.v \
  $(SERV)/serv_csr.v $(SERV)/serv_mem_if.v $(SERV)/serv_aligner.v \
  $(SERV)/serv_compdec.v

TOPLEVEL = tt_um_serv
MODULE = test_serv

include $(shell cocotb-config --makefiles)/Makefile.sim
