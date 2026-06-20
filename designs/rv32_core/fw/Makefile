# Build the S-2 bare-metal test firmware into $readmemh hex images.
#
# Requires a RISC-V bare-metal toolchain. On this host it comes from nix:
#   source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
#   nix-shell -p pkgsCross.riscv32-embedded.buildPackages.gcc \
#       --run 'make -C designs/rv32_core/fw all'
#
# The resulting *.hex (committed under ../test/fw_hex/) are loaded by the cocotb
# testbench and by config.yaml (harden) via $readmemh, so the gate runs WITHOUT
# the toolchain in CI. Rebuild only when the firmware sources change.

CROSS    ?= riscv32-none-elf
CC        = $(CROSS)-gcc
OBJCOPY   = $(CROSS)-objcopy
CFLAGS    = -march=rv32im -mabi=ilp32 -Os -ffreestanding -nostdlib \
            -fno-builtin -Wall -Wextra -ffunction-sections -fdata-sections
LDFLAGS   = -Wl,-Bstatic,-T,link.ld,--gc-sections -nostartfiles -nostdlib

PROGS = isa_test timer_isr uart_irq two_irq wfi_sleep
HEXDIR = ../test/fw_hex

all: $(addprefix $(HEXDIR)/,$(addsuffix .hex,$(PROGS)))

$(HEXDIR)/%.hex: %.elf
	@mkdir -p $(HEXDIR)
	$(OBJCOPY) -O binary $< $*.bin
	python3 bin2hex.py $*.bin $@
	@rm -f $*.bin
	@echo "built $@ ($$(wc -l < $@) words)"

%.elf: start.S %.c soc.h link.ld
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ start.S $*.c

clean:
	rm -f *.elf *.bin

.PHONY: all clean
.PRECIOUS: %.elf
