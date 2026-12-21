"""A trivial custom Step proving MandalaThread can inject behaviour into the flow.

This is the spec §3.2 "plugins can be constructed" proof: a metric-annotation
Step that consumes a :class:`State`, changes no design views, and emits one extra
metric. It is built via a factory so importing this module never requires
``librelane`` (which only exists in the LibreLane Nix env).

API confirmed against LibreLane 3.0.4: ``librelane.steps.Step`` is the base
class and ``Step.factory.register()`` is the registration decorator; ``run`` takes
the input ``State`` and returns ``(views_update, metrics_update)`` dicts. Verify
again if you bump the pinned version (see ``docs/librelane-api-notes.md``).
"""

from __future__ import annotations

from typing import Any

ANNOTATION_METRIC = "mandalathread__annotation"


def make_metric_annotation_step(register: bool = True) -> type:
    """Build (and optionally register) the metric-annotation Step class.

    Imports ``librelane`` lazily, so this only works inside the LibreLane env.
    """
    from librelane.steps import Step  # noqa: PLC0415 - intentional lazy import

    class MetricAnnotation(Step):
        id = "MandalaThread.MetricAnnotation"
        name = "MandalaThread Metric Annotation"
        long_name = "MandalaThread Metric Annotation (no-op proof)"
        # No design-format inputs/outputs: this Step only annotates metrics.
        inputs = []
        outputs = []

        def run(self, state_in, **kwargs) -> tuple[dict[str, Any], dict[str, Any]]:
            # Read whatever metrics exist so far (proves State access), then add
            # one annotation metric. No views change.
            prior = dict(getattr(state_in, "metrics", {}) or {})
            views_update: dict[str, Any] = {}
            metrics_update: dict[str, Any] = {
                ANNOTATION_METRIC: 1,
                "mandalathread__prior_metric_count": len(prior),
            }
            return views_update, metrics_update

    if register:
        # Idempotent registration into the LibreLane Step factory.
        try:
            Step.factory.register()(MetricAnnotation)
        except Exception:  # noqa: BLE001 - already registered is fine
            pass

    return MetricAnnotation
