"""A tile-fit gate Step.

Promotes :mod:`mandalathread.tiles` from a post-hoc check into a first-class
pipeline Step: it reads the run's die area out of the incoming ``State.metrics``,
compares it against an N-tile Tiny Tapeout budget, and emits the verdict as
``mandalathread__tile_*`` metrics. When ``enforce`` is set it *fails the flow*
(raising ``librelane.steps.StepError``) if the die overruns the budget, turning
the tile budget into a hard gate rather than an advisory note.

Like :mod:`mandalathread.steps.annotate`, the Step class is built by a factory so
importing this module never requires ``librelane`` (which only exists in the
LibreLane Nix env). API confirmed against LibreLane 3.0.4 — see
``docs/librelane-api-notes.md``.
"""

from __future__ import annotations

from typing import Any, Optional

from .. import tiles

# Metric keys this Step writes into the run's typed metrics (ingested into
# ``RunMetrics.raw``). Prefixed ``mandalathread__`` so they never collide with the
# METRICS 2.1 namespace.
TILE_FITS_METRIC = "mandalathread__tile_fits"
TILE_UTIL_METRIC = "mandalathread__tile_utilisation"
TILES_NEEDED_METRIC = "mandalathread__tiles_needed"

# The metric the gate reads to learn the die area (METRICS 2.1; µm²).
DIE_AREA_METRIC = "design__die__area"


def make_tile_fit_gate_step(
    n_tiles: int = 1, enforce: bool = False, register: bool = True
) -> type:
    """Build (and optionally register) the tile-fit gate Step class.

    :param n_tiles: the TT 1x1-tile budget the die must fit within.
    :param enforce: when True, a die that overruns the budget *fails* the flow;
        when False (default, conservative) the verdict is annotated only.
    :param register: register the class into the LibreLane Step factory.

    Imports ``librelane`` lazily, so this only works inside the LibreLane env.
    """
    from librelane.steps import Step, StepError  # noqa: PLC0415 - lazy import

    class TileFitGate(Step):
        id = "MandalaThread.TileFitGate"
        name = "MandalaThread Tile-Fit Gate"
        long_name = "MandalaThread Tiny Tapeout Tile-Fit Gate"
        # Reads metrics only; changes no design views.
        inputs = []
        outputs = []

        def run(self, state_in, **kwargs) -> tuple[dict[str, Any], dict[str, Any]]:
            metrics = dict(getattr(state_in, "metrics", {}) or {})
            die_area: Optional[float] = metrics.get(DIE_AREA_METRIC)
            config = getattr(self, "config", None) or {}
            report = tiles.tile_report(die_area, n_tiles=n_tiles,
                                       pdk=config.get("PDK") or "sky130A")
            fits = report["fits_n_tiles"]

            views_update: dict[str, Any] = {}
            metrics_update: dict[str, Any] = {
                # Annotate as 0/1 (None die area -> leave the flag unset).
                TILE_FITS_METRIC: (None if fits is None else int(fits)),
                TILE_UTIL_METRIC: report["tile_utilisation"],
                TILES_NEEDED_METRIC: report["tiles_needed"],
            }

            if enforce and fits is False:
                raise StepError(
                    f"The die ({die_area} um2) does not fit in {n_tiles} Tiny Tapeout "
                    f"tile(s); it needs {report['tiles_needed'] or 'more than there are'}."
                )
            return views_update, metrics_update

    if register:
        # Idempotent registration into the LibreLane Step factory.
        try:
            Step.factory.register()(TileFitGate)
        except Exception:  # noqa: BLE001 - already registered is fine
            pass

    return TileFitGate
