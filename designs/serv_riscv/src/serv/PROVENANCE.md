# SERV — vendored source provenance

The RISC-V core in this directory is **SERV**, the award-winning bit-serial
RV32I core by Olof Kindgren, vendored (copied, **not** a git submodule) so this
design is self-contained and reproducible.

- **Upstream:** https://github.com/olofk/serv
- **Pinned commit:** `4dd429ab4b73a622995ba44373d680ca327f03f9`
- **License:** ISC (see full text below), except `serv_compdec.v`, which is Apache-2.0 (lowRISC
  contributors, ETH Zurich and University of Bologna; see its header)
- **Vendored:** the entire `rtl/` tree, copied verbatim into `src/serv/`:
  serv_aligner, serv_alu, serv_bufreg, serv_bufreg2, serv_compdec, serv_csr,
  serv_ctrl, serv_debug, serv_decode, serv_immdec, serv_mem_if, serv_rf_if,
  serv_rf_ram, serv_rf_ram_if, serv_rf_top, serv_state, serv_synth_wrapper,
  serv_top (`*.v`).

`tt_um_serv` instantiates `serv_rf_top` (the variant that bundles the
latch/flop register-file storage — **no SRAM macro**). The vendored sources are
**unmodified**; if upstream changes, re-copy `rtl/` verbatim at a new pinned commit.

## Upstream LICENSE (ISC)

```
ISC License

Copyright 2019, Olof Kindgren

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted, provided that the above copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```
