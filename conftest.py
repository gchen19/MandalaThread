"""Pytest bootstrap: put the repo root on ``sys.path`` so tests can import the
design-side golden models (``designs._common``, ``designs.pdm_cic.model``,
``designs.ds_adc.model``) used by the Arc O-3 co-simulation gate. The ``designs``
tree is not an installed package — it ships with the RTL — so it is imported via
namespace packages from the repo root rather than from site-packages.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
