"""The evidence behind ``validated`` in :mod:`mandalathread.pdk`.

Each fixture is the ``final/metrics.json`` of a real LibreLane run of ours on that PDK.
A PDK may only be marked as validated while its run here is clean. For sky130 the
evidence is the ``tt_um_tapewright_pwm`` design.
"""

import json
from pathlib import Path

import pytest

from mandalathread import ingest, pdk

FIXTURES = Path(__file__).parent / "fixtures"

# (canonical PDK value, golden fixture) for every PDK promoted via a live close.
LIVE_CLOSES = [
    ("gf180mcuD", FIXTURES / "gf180_demo_metrics.json"),
    ("ihp-sg13g2", FIXTURES / "ihp_demo_metrics.json"),
]


@pytest.mark.parametrize("pdk_value,golden", LIVE_CLOSES, ids=[p for p, _ in LIVE_CLOSES])
def test_live_close_is_clean_and_validated(pdk_value, golden):
    """A captured live close is clean signoff, and the flag was flipped with it."""
    if not golden.exists():
        pytest.skip(
            f"no run captured for {pdk_value} yet "
            "— see docs/multi-pdk-validation.md"
        )
    metrics = json.loads(golden.read_text())
    s = ingest.signoff_from_metrics(metrics)
    assert s.drc_pass and s.lvs_pass and s.antenna_pass, (
        f"captured {pdk_value} close is not clean"
    )
    # The golden and the flag flip must land together: capturing a clean live close is
    # exactly the evidence that promotes a PDK to validated.
    assert pdk.is_validated(pdk_value) is True, (
        f"drop in the golden but also flip {pdk_value} validated=True in pdk.py "
        "(see docs/multi-pdk-validation.md)"
    )
