"""MandalaThread — an agent/MCP harness over the open digital ASIC flow.

MandalaThread is a thin judgment/interpretation layer on top of the LibreLane
RTL-to-GDSII flow (Yosys / OpenROAD / Magic / KLayout / Netgen). It does **not**
re-implement the engines. It adds two things the raw flow lacks:

1. A structured, agent-readable view of the flow's dense report output
   (:mod:`mandalathread.models`, :mod:`mandalathread.ingest`).
2. A closed iterate loop — read a violation/metric, mutate config, re-run
   (:mod:`mandalathread.patterns`, :mod:`mandalathread.iterate`).

See ``mandalathread-spec.md`` and ``docs/decisions.md`` for the design rationale.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
