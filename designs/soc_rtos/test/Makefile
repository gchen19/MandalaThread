# cocotb full-chip flow for tt_um_soc_rtos (SoC Arc S-4 (a): RTOS boot in sim).
#
# At reset the core runs the S-3 bootloader from the on-chip boot ROM (boot.hex),
# which copies the FreeRTOS image from the QSPI FLASH model into the QSPI PSRAM
# model and jumps to it; FreeRTOS then schedules >=2 tasks off the CLINT tick.
# Run with Icarus in the sandbox (no nix needed at test time):
#   PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/soc_rtos/test SIM=icarus
#
# MUTANT selects the single-fault variant:
#   (clean)        : correct CLINT timer-IRQ wiring -> tasks preempt + toggle GPIO
#   MUTANT=SCHED   : the timer interrupt is dropped from the core's irq bus -> the
#                    periodic task never preempts -> the GPIO-toggle gate fails
# Each MUTANT gets its own SIM_BUILD so switching never reuses a stale build.
SIM ?= icarus
TOPLEVEL_LANG = verilog

SRC = $(shell pwd)/../src
VERILOG_SOURCES = \
	$(SRC)/tt_um_soc_rtos.v \
	$(SRC)/soc_rtos.v \
	$(SRC)/soc_rtos_bus.v \
	$(SRC)/pico_wb_bridge.v \
	$(SRC)/boot_rom.v \
	$(SRC)/qspi_flash_ctrl.v \
	$(SRC)/qspi_psram_ctrl.v \
	$(SRC)/gpio.v \
	$(SRC)/uart_tx.v \
	$(SRC)/clint.v \
	$(SRC)/picorv32.v

TOPLEVEL = tt_um_soc_rtos
MODULE = test_soc_rtos

MUTANT ?=
export MUTANT

BOOTHEX = $(shell pwd)/fw_hex/boot.hex

ifeq ($(SIM),icarus)
  COMPILE_ARGS += -Ptt_um_soc_rtos.ROM_INIT=\"$(BOOTHEX)\"
  COMPILE_ARGS += -Ptt_um_soc_rtos.UART_BAUD_DIV=16
  ifeq ($(MUTANT),SCHED)
    COMPILE_ARGS += -DMUTANT_SCHED
  endif
else
  COMPILE_ARGS += -GROM_INIT=\"$(BOOTHEX)\" -GUART_BAUD_DIV=16
  ifeq ($(MUTANT),SCHED)
    COMPILE_ARGS += +define+MUTANT_SCHED
  endif
endif

SIM_BUILD = sim_build_$(SIM)_$(if $(MUTANT),$(MUTANT),clean)

include $(shell cocotb-config --makefiles)/Makefile.sim
