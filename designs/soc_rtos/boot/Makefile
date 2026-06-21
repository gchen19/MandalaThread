# Build the S-4 RTOS-SoC firmware artifacts (SoC Arc S-4):
#   - the first-stage bootloader -> $readmemh hex for the on-chip boot ROM
#     (committed under ../test/fw_hex/boot.hex; identical flow to S-3)
#   - the FreeRTOS application image -> a QSPI flash boot image .bin for the flash
#     model (committed under ../test/flash_img/rtos_flash.bin)
#
# Requires a RISC-V bare-metal toolchain (nix on this host):
#   source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
#   nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
#       --run 'make -C designs/soc_rtos/boot all'
#
# The committed hex/bin let the cocotb gate run WITHOUT the toolchain in CI.
# Rebuild only when the bootloader / RTOS sources change.

CROSS    ?= riscv32-none-elf
CC        = $(CROSS)-gcc
OBJCOPY   = $(CROSS)-objcopy
OBJDUMP   = $(CROSS)-objdump

CFLAGS    = -march=rv32im -mabi=ilp32 -Os -ffreestanding -nostdlib \
            -fno-builtin -Wall -ffunction-sections -fdata-sections \
            -fno-common

HEXDIR   = ../test/fw_hex
IMGDIR   = ../test/flash_img
FWDIR    = ../fw
RTOS     = ../rtos/FreeRTOS-Kernel
PORT     = ../rtos/port

INCLUDES = -I$(FWDIR) -I$(PORT) -I$(RTOS)/include

# queue.c is intentionally omitted: the app uses task notifications (tasks.c)
# for inter-task signalling, so no queue/semaphore object is needed. This keeps
# the boot image small (the copy from QSPI flash to PSRAM is the sim bottleneck).
KERNEL_SRC = $(RTOS)/tasks.c $(RTOS)/list.c \
             $(RTOS)/portable/MemMang/heap_4.c
PORT_SRC   = $(PORT)/port.c $(PORT)/portasm.S
APP_SRC    = $(FWDIR)/start.S $(FWDIR)/main.c $(FWDIR)/libc_min.c

all: $(HEXDIR)/boot.hex $(IMGDIR)/rtos_flash.bin

# ---- bootloader -> boot ROM hex (reused verbatim from S-3) ----
$(HEXDIR)/boot.hex: boot.S boot.ld
	@mkdir -p $(HEXDIR)
	$(CC) $(CFLAGS) -Wl,-Bstatic,-T,boot.ld,--gc-sections -nostartfiles -nostdlib -o boot.elf boot.S
	$(OBJCOPY) -O binary boot.elf boot.bin
	python3 bin2hex.py boot.bin $@
	@rm -f boot.elf boot.bin
	@echo "built $@ ($$(wc -l < $@) words)"

# ---- FreeRTOS application -> QSPI flash boot image ----
$(IMGDIR)/rtos_flash.bin: $(KERNEL_SRC) $(PORT_SRC) $(APP_SRC) \
                          $(FWDIR)/app.ld $(FWDIR)/FreeRTOSConfig.h \
                          $(FWDIR)/socrtos.h $(PORT)/portmacro.h
	@mkdir -p $(IMGDIR)
	$(CC) $(CFLAGS) $(INCLUDES) \
	    -Wl,-Bstatic,-T,$(FWDIR)/app.ld,--gc-sections -nostartfiles -nostdlib \
	    -o rtos.elf $(APP_SRC) $(PORT_SRC) $(KERNEL_SRC)
	$(OBJDUMP) -d rtos.elf > rtos.dis
	$(OBJCOPY) -O binary rtos.elf rtos.bin
	python3 bin2img.py rtos.bin $@ 0x03000000 0x03000000
	@rm -f rtos.elf rtos.bin
	@echo "built $@ ($$(wc -c < $@) bytes)"

clean:
	rm -f *.elf *.bin *.dis

.PHONY: all clean
