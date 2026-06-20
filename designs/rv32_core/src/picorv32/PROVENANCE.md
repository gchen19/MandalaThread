# PicoRV32 — vendored source provenance

The RISC-V core in this directory is **PicoRV32**, the small, area-optimized
RV32IMC core by Claire Xenia Wolf (YosysHQ), vendored (copied, **not** a git
submodule) so this design is self-contained and reproducible. See ADR
**D-015** in `docs/decisions.md` for the core-choice rationale (PicoRV32 vs
VexRiscv).

- **Upstream:** https://github.com/YosysHQ/picorv32
- **Pinned commit:** `87c89acc18994c8cf9a2311e871818e87d304568`
- **License:** ISC (see full text below)
- **Vendored:** `picorv32.v` only (the single-file core; the upstream `firmware/`,
  testbenches, and scripts are **not** vendored). Copied verbatim, **unmodified**.

`rv32_soc` instantiates the `picorv32` module configured for **RV32IM**
(`ENABLE_MUL=1`, `ENABLE_DIV=1`), with `ENABLE_IRQ=1` / `ENABLE_IRQ_QREGS=1`
and `ENABLE_IRQ_TIMER=0` (the CLINT is the timer source). The IRQ entry vector
`PROGADDR_IRQ` is wired to the firmware trap stub. If upstream changes, re-copy
`picorv32.v` verbatim at a new pinned commit.

## Trap-model note (important)

PicoRV32 uses its **own IRQ ABI** (a fixed IRQ entry at `PROGADDR_IRQ`, the
pending-IRQ bitmap delivered in custom q-register `q1`, `retirq` to return,
`maskirq` to mask) rather than the **standard RISC-V CSR** trap path
(`mtvec`/`mepc`/`mcause`/`mstatus`). It is functionally the trap infrastructure an
RTOS needs — vectored entry, a cause, masking, and return — but a stock RTOS port
must target PicoRV32's IRQ ABI, not the CSR ABI. The S-2 CLINT/PLIC are standard
SiFive-layout memory-mapped blocks; only the **delivery to the core** uses the
PicoRV32 IRQ lines. The standard-CSR alternative (VexRiscv) was weighed and
deferred — see ADR D-015. A small reduced copy of the upstream custom-opcode
macros lives in `../../fw/custom_ops.S` (upstream `firmware/custom_ops.S`, public
domain) for the trap stub.

## Upstream LICENSE (ISC)

```
ISC License

Copyright (C) 2015 - 2021  Claire Xenia Wolf <claire@yosyshq.com>

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```
