"""TapeWright — an agent/MCP harness over the open digital ASIC flow.

TapeWright is a thin judgment/interpretation layer on top of the LibreLane
RTL-to-GDSII flow (Yosys / OpenROAD / Magic / KLayout / Netgen). It does **not**
re-implement the engines. It adds two things the raw flow lacks:

1. A structured, agent-readable view of the flow's dense report output
   (:mod:`tapewright.models`, :mod:`tapewright.ingest`).
2. A closed iterate loop — read a violation/metric, mutate config, re-run
   (:mod:`tapewright.patterns`, :mod:`tapewright.iterate`).

See ``tapewright-spec.md`` and ``docs/decisions.md`` for the design rationale.
"""

from __future__ import annotations

__version__ = "0.0.1"

__all__ = ["__version__"]
