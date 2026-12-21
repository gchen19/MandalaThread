# cocotb classic flow for tt_um_rv32_core (SoC Arc S-2 + S-6).
#
# Runs real RV32IM firmware (committed under fw_hex/, built by the riscv32
# toolchain) on the core and checks the (clean, mutant) oracle. Run with Icarus
# in the sandbox (no nix needed at test time):
#   PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/rv32_core/test SIM=icarus FW=isa_test
#
# FW selects the firmware image; MUTANT selects the single-fault variant:
#   FW={isa_test,timer_isr,uart_irq,two_irq,wfi_sleep}
#   MUTANT={'',MTVEC,PLIC,WAKE_GATED,GATE_INVERT}
# Each (FW,MUTANT) gets its own SIM_BUILD so switching never reuses a stale build.
#
# Examples:
#   make SIM=icarus FW=isa_test
#   make SIM=icarus FW=timer_isr
#   make SIM=icarus FW=timer_isr MUTANT=MTVEC
#   make SIM=icarus FW=uart_irq
#   make SIM=icarus FW=two_irq
#   make SIM=icarus FW=two_irq  MUTANT=PLIC
#   make SIM=icarus FW=wfi_sleep
#   make SIM=icarus FW=wfi_sleep MUTANT=WAKE_GATED
#   make SIM=icarus FW=wfi_sleep MUTANT=GATE_INVERT
SIM ?= icarus
TOPLEVEL_LANG = verilog

SRC = $(shell pwd)/../src
VERILOG_SOURCES = \
	$(SRC)/tt_um_rv32_core.v \
	$(SRC)/rv32_soc.v \
	$(SRC)/rv32_bus.v \
	$(SRC)/pico_wb_bridge.v \
	$(SRC)/dp_ram.v \
	$(SRC)/clint.v \
	$(SRC)/plic.v \
	$(SRC)/gpio.v \
	$(SRC)/mtimer.v \
	$(SRC)/uart_rx.v \
	$(SRC)/pwrmgt.v \
	$(SRC)/clkgate.v \
	$(SRC)/picorv32/picorv32.v

TOPLEVEL = tt_um_rv32_core
MODULE = test_rv32_core

FW ?= isa_test
MUTANT ?=
export FW
export MUTANT

# preload the selected firmware hex into the on-chip RAM
HEX = $(shell pwd)/fw_hex/$(FW).hex

# mutant -> RTL +define
ifeq ($(MUTANT),MTVEC)
  DEFS = MUTANT_MTVEC
endif
ifeq ($(MUTANT),PLIC)
  DEFS = MUTANT_PLIC_BUG
endif
ifeq ($(MUTANT),WAKE_GATED)
  DEFS = MUTANT_WAKE_GATED
endif
ifeq ($(MUTANT),GATE_INVERT)
  DEFS = MUTANT_GATE_INVERT
endif

ifeq ($(SIM),icarus)
  # override the RAM_INIT string param + UART baud on the top module
  COMPILE_ARGS += -Ptt_um_rv32_core.RAM_INIT=\"$(HEX)\"
  COMPILE_ARGS += -Ptt_um_rv32_core.UART_BAUD_DIV=16
  ifneq ($(DEFS),)
    COMPILE_ARGS += -D$(DEFS)
  endif
else
  COMPILE_ARGS += -GRAM_INIT=\"$(HEX)\" -GUART_BAUD_DIV=16
  ifneq ($(DEFS),)
    COMPILE_ARGS += +define+$(DEFS)
  endif
endif

SIM_BUILD = sim_build_$(SIM)_$(FW)_$(if $(MUTANT),$(MUTANT),clean)

include $(shell cocotb-config --makefiles)/Makefile.sim
