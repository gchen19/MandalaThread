"""Golden-regression for live multi-PDK validation (backlog Arc 2, stage a+c).

Each entry locks in a captured **live LibreLane close** on a second/third PDK: the
fixture is a real `<run>/final/metrics.json`, and the test asserts the close is clean
signoff *and* that the PDK's `validated` flag was flipped to match. The two must land
together — capturing a clean live close is exactly the evidence that promotes a PDK to
`validated` (D-010). A test arms automatically once its golden fixture exists; the full
turnkey procedure (install PDK, harden live, capture the golden, flip the flag, update
the assertions in `test_pdk.py`) is in `docs/multi-pdk-validation.md`.

Status: **GF180MCU** and **IHP SG13G2** both captured (2026-06-20). sky130 is the
original proven path (D-008/D-009); its regression is the `tt_um_tapewright_pwm` tile.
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
            f"Arc 2: live close for {pdk_value} not captured yet "
            "— see docs/multi-pdk-validation.md"
        )
    metrics = json.loads(golden.read_text())
    s = ingest.signoff_from_metrics(metrics)
    assert s.drc_pass and s.lvs_pass and s.antenna_pass, (
        f"captured {pdk_value} close is not clean"
    )
    # The golden and the flag flip must land together: capturing a clean live close is
    # exactly the evidence that promotes a PDK to validated (D-010).
    assert pdk.is_validated(pdk_value) is True, (
        f"drop in the golden but also flip {pdk_value} validated=True in pdk.py "
        "(see docs/multi-pdk-validation.md)"
    )
