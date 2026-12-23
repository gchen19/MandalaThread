"""MandalaThread: the run doctor for LibreLane.

Reads the run directory a hardening flow left behind and says which step or check
failed, why, and which change can work on that target; and draws how a design's
blocks connect. ``README.md`` lists the commands, ``docs/architecture.md`` the
modules.

This file is imported by the CI doctor on a bare Python, so it imports nothing.
"""

from __future__ import annotations

__version__ = "0.4.0.dev0"

__all__ = ["__version__"]
