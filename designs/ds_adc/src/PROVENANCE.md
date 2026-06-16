# Source provenance

## cic_decimator.v

`src/cic_decimator.v` is **copied verbatim** from order 06
(`designs/pdm_cic/src/cic_decimator.v`) — it is the shared, PDM-agnostic CIC
decimator delivered there and reused here per the work-order convention
(instantiated, **not reimplemented or modified**).

- Source: `designs/pdm_cic/src/cic_decimator.v`
- Source commit: `908f5385e2e4754d7b4cc63306861c4c3fcc8055`
- Module: `cic_decimator #(N, R, M, IN_W)` — N integrator stages, 1-in-R
  decimation strobe, N comb stages (M-deep), `ACC_W = IN_W + ceil(N·log2(R·M))`.

If the shared decimator changes in order 06, re-copy it here verbatim rather than
editing this copy.
