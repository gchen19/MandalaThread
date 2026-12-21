# cocotb classic flow for tt_um_qspi_boot (SoC Arc S-3: boot from QSPI).
#
# At reset the core runs the first-stage bootloader from the on-chip boot ROM
# (boot.hex, $readmemh'd in), which copies the application from the QSPI FLASH
# model into the QSPI PSRAM model and jumps to it; the app prints a UART banner.
# Run with Icarus in the sandbox (no nix needed at test time):
#   PATH=~/MandalaThread/.venv/bin:$PATH make -C designs/qspi_boot/test SIM=icarus
#
# MUTANT selects the single-fault variant:
#   (clean)            : boot.hex bootloader + correct flash dummy cycles
#   MUTANT=BOOT_COPY   : boot_copybug.hex (bootloader copies the wrong region)
#   MUTANT=QSPI_TIMING : flash controller drops its dummy cycles (returns nothing)
#   MUTANT=PINMUX      : QSPI MISO mis-routed to the wrong uio pin (S-5 Mutant B)
# Each MUTANT gets its own SIM_BUILD so switching never reuses a stale build.
#
# Examples:
#   make SIM=icarus
#   make SIM=icarus MUTANT=BOOT_COPY
#   make SIM=icarus MUTANT=QSPI_TIMING
#   make SIM=icarus MUTANT=PINMUX
SIM ?= icarus
TOPLEVEL_LANG = verilog

SRC = $(shell pwd)/../src
VERILOG_SOURCES = \
	$(SRC)/tt_um_qspi_boot.v \
	$(SRC)/qspi_boot_soc.v \
	$(SRC)/qspi_boot_bus.v \
	$(SRC)/pico_wb_bridge.v \
	$(SRC)/boot_rom.v \
	$(SRC)/qspi_flash_ctrl.v \
	$(SRC)/qspi_psram_ctrl.v \
	$(SRC)/gpio.v \
	$(SRC)/uart_tx.v \
	$(SRC)/picorv32.v

TOPLEVEL = tt_um_qspi_boot
MODULE = test_qspi_boot

MUTANT ?=
export MUTANT

# select the bootloader ROM image: clean vs the copy-bug mutant
ifeq ($(MUTANT),BOOT_COPY)
  BOOTHEX = $(shell pwd)/fw_hex/boot_copybug.hex
else
  BOOTHEX = $(shell pwd)/fw_hex/boot.hex
endif

ifeq ($(SIM),icarus)
  COMPILE_ARGS += -Ptt_um_qspi_boot.ROM_INIT=\"$(BOOTHEX)\"
  COMPILE_ARGS += -Ptt_um_qspi_boot.UART_BAUD_DIV=16
  ifeq ($(MUTANT),QSPI_TIMING)
    COMPILE_ARGS += -DMUTANT_QSPI_TIMING
  endif
  ifeq ($(MUTANT),PINMUX)
    COMPILE_ARGS += -DMUTANT_PINMUX
  endif
else
  COMPILE_ARGS += -GROM_INIT=\"$(BOOTHEX)\" -GUART_BAUD_DIV=16
  ifeq ($(MUTANT),QSPI_TIMING)
    COMPILE_ARGS += +define+MUTANT_QSPI_TIMING
  endif
  ifeq ($(MUTANT),PINMUX)
    COMPILE_ARGS += +define+MUTANT_PINMUX
  endif
endif

SIM_BUILD = sim_build_$(SIM)_$(if $(MUTANT),$(MUTANT),clean)

include $(shell cocotb-config --makefiles)/Makefile.sim
