"""Shared helpers for the ``designs/`` golden-model co-simulation pattern.

This package is *design-side* (not part of the installable ``mandalathread`` core):
it holds numpy reference models and a thin stimulus loader that the cocotb
testbenches and the offline fixture-capture scripts both import. The typed
co-sim *result* and the stream-diff live in :mod:`mandalathread.verify` so that
``verify`` can ingest them; this package only produces the model stream.

Arc O-3 (observability roadmap): golden-model co-simulation for DSP designs.
"""

from .cic import cic_decimate, cic_acc_width

__all__ = ["cic_decimate", "cic_acc_width"]
