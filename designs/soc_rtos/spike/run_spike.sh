#!/usr/bin/env bash
# run_spike.sh — run the S-4 (b) lockstep program on Spike and emit its committed
# instruction-PC trace (one hex PC per line) up to the program's spin loop.
#
# Spike is fetched/run via nix (spike is not on the base PATH):
#   source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
#   designs/soc_rtos/spike/run_spike.sh > spike_pc.txt
#
# ISA model = rv32im (matching the PicoRV32 core config), DRAM at 0x8000_0000.
# We drive Spike's interactive debugger: "untiln pc 0 SPIN_PC" runs *noisily*
# (printing each retired instruction with its PC) and stops the instant core 0's
# PC reaches the program's spin loop — a bounded, reproducible commit trace. We
# then keep only the program-window PCs, in order, up to (and excluding) the spin.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ELF="${1:-$HERE/lockstep.elf}"
SPIN_PC="${SPIN_PC:-0x800000c8}"   # the program's spin loop (lockstep.c for(;;))

CMDS="$(mktemp)"
printf 'untiln pc 0 %s\nq\n' "$SPIN_PC" > "$CMDS"

# noisy run prints lines like: "core   0: 0x80000000 (0x...) ...". Extract PCs.
spike --isa=rv32im -m0x80000000:0x10000 --pc=0x80000000 -d --debug-cmd="$CMDS" "$ELF" 2>&1 \
  | grep -oE 'core +0: +0x[0-9a-f]+' \
  | grep -oE '0x[0-9a-f]+$' \
  | grep -E '^0x8000'

rm -f "$CMDS"
