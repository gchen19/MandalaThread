# Build the S-3 boot artifacts (SoC Arc S-3):
#   - the first-stage bootloader -> $readmemh hex for the on-chip boot ROM
#     (committed under ../test/fw_hex/boot.hex and boot_copybug.hex)
#   - the application -> a QSPI flash boot image .bin for the flash model
#     (committed under ../test/flash_img/hello_flash.bin)
#
# Requires a RISC-V bare-metal toolchain (nix on this host):
#   source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
#   nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
#       --run 'make -C designs/qspi_boot/boot all'
#
# The committed hex/bin let the cocotb gate run WITHOUT the toolchain in CI.
# Rebuild only when the bootloader / application sources change.

CROSS    ?= riscv32-none-elf
CC        = $(CROSS)-gcc
OBJCOPY   = $(CROSS)-objcopy
CFLAGS    = -march=rv32im -mabi=ilp32 -Os -ffreestanding -nostdlib \
            -fno-builtin -Wall -Wextra -ffunction-sections -fdata-sections

HEXDIR   = ../test/fw_hex
IMGDIR   = ../test/flash_img
FWDIR    = ../fw

all: $(HEXDIR)/boot.hex $(HEXDIR)/boot_copybug.hex $(IMGDIR)/hello_flash.bin

# ---- bootloader -> boot ROM hex (clean + copy-bug mutant) ----
$(HEXDIR)/boot.hex: boot.S boot.ld
	@mkdir -p $(HEXDIR)
	$(CC) $(CFLAGS) -Wl,-Bstatic,-T,boot.ld,--gc-sections -nostartfiles -nostdlib -o boot.elf boot.S
	$(OBJCOPY) -O binary boot.elf boot.bin
	python3 bin2hex.py boot.bin $@
	@rm -f boot.elf boot.bin
	@echo "built $@ ($$(wc -l < $@) words)"

$(HEXDIR)/boot_copybug.hex: boot.S boot.ld
	@mkdir -p $(HEXDIR)
	$(CC) $(CFLAGS) -DMUTANT_BOOT_COPY -Wl,-Bstatic,-T,boot.ld,--gc-sections -nostartfiles -nostdlib -o boot_b.elf boot.S
	$(OBJCOPY) -O binary boot_b.elf boot_b.bin
	python3 bin2hex.py boot_b.bin $@
	@rm -f boot_b.elf boot_b.bin
	@echo "built $@ ($$(wc -l < $@) words)"

# ---- application -> QSPI flash boot image ----
$(IMGDIR)/hello_flash.bin: $(FWDIR)/hello.c $(FWDIR)/app_start.S $(FWDIR)/app.ld $(FWDIR)/soc.h
	@mkdir -p $(IMGDIR)
	$(CC) $(CFLAGS) -I$(FWDIR) -Wl,-Bstatic,-T,$(FWDIR)/app.ld,--gc-sections -nostartfiles -nostdlib \
	    -o hello.elf $(FWDIR)/app_start.S $(FWDIR)/hello.c
	$(OBJCOPY) -O binary hello.elf hello.bin
	python3 bin2img.py hello.bin $@ 0x03000000 0x03000000
	@rm -f hello.elf hello.bin
	@echo "built $@ ($$(wc -c < $@) bytes)"

clean:
	rm -f *.elf *.bin

.PHONY: all clean
