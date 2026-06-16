"""Golden-regression scaffolding for live multi-PDK validation (backlog Arc 2, stage a).

This is the *prepared, not-yet-armed* half of Arc 2. The actual GF180MCU close needs a
live LibreLane run (nix/Docker) + the GF180 PDK installed via ciel — neither is available
in a plain sandbox — so this regression is **skipped until a real live close is captured**.
The full turnkey procedure (install PDK, harden live, capture the golden, flip the flag,
update the assertions below + in ``test_pdk.py``) is in ``docs/multi-pdk-validation.md``.

To arm it on a runner:
  1. Harden the demo live and copy ``<run>/final/metrics.json`` to the fixture path below.
  2. Flip ``gf180mcu`` ``validated=False -> True`` in ``src/tapewright/pdk.py``.
  3. Update ``test_pdk.py`` (``is_validated("gf180mcuD")`` -> True; re-point the
     unvalidated-warning case to ``ihp-sg13g2``).
This test then locks in that the captured GF180 close is clean signoff *and* that the flag
flip accompanied it (the two must land together — see the second assertion).
"""

import json
from pathlib import Path

import pytest

from tapewright import ingest, pdk

FIXTURES = Path(__file__).parent / "fixtures"
GF180_GOLDEN = FIXTURES / "gf180_demo_metrics.json"


@pytest.mark.skipif(
    not GF180_GOLDEN.exists(),
    reason="Arc 2: live GF180MCU close not captured yet — see docs/multi-pdk-validation.md",
)
def test_gf180_demo_live_close_is_clean_and_validated():
    """A captured live GF180 close is clean signoff, and the flag was flipped with it."""
    metrics = json.loads(GF180_GOLDEN.read_text())
    s = ingest.signoff_from_metrics(metrics)
    assert s.drc_pass and s.lvs_pass and s.antenna_pass, "captured GF180 close is not clean"
    # The golden and the flag flip must land together: capturing a clean live close is
    # exactly the evidence that promotes gf180mcu to validated (D-010).
    assert pdk.is_validated("gf180mcuD") is True, (
        "drop in the golden but also flip gf180mcu validated=True in pdk.py "
        "(see docs/multi-pdk-validation.md)"
    )
