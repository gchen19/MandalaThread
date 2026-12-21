"""Per-PDK profiles (roadmap P4b — multi-PDK).

The harness was first proven on **sky130**. To widen reach to **GF180MCU** (the
D-009 fallback) and **IHP SG13G2** without scattering PDK assumptions through the
code, the small set of things that actually differ per PDK is captured here as
data:

  * the LibreLane ``PDK`` config values that map to a *family* (``sky130A`` and
    ``sky130B`` are both the ``sky130`` family);
  * the PDK-root subdirectory and default standard-cell library;
  * the gate-level cell-model Verilog the cocotb ``gl_test`` Makefile must include
    (PDK-root-relative — :mod:`mandalathread.ttsubmit` emits one ``VERILOG_SOURCES``
    line per entry);
  * whether MandalaThread's recipes/thresholds are **validated** on this PDK. Only
    sky130 is — the gate-level paths and recipe tuning for the others follow the
    open_pdks/ciel ``libs.ref/<scl>/verilog/`` layout convention but have not been
    run end-to-end here, so consumers surface a warning rather than claim success
    (conservative, auditable — see :mod:`mandalathread.patterns`).

Flow *recipes* (``FP_CORE_UTIL``, ``CLOCK_PERIOD``, the resizer/diode passes) act
on OpenROAD/LibreLane variables that exist across PDKs; what is PDK-specific is
whether their numeric tuning has been *proven* there, hence the ``validated`` flag
rather than per-PDK recipe forks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class PdkProfile:
    """What differs per PDK family, as data."""

    family: str  # canonical key: "sky130" | "gf180mcu" | "ihp-sg13g2"
    display_name: str
    pdk_names: tuple[str, ...]  # LibreLane PDK values that resolve to this family
    default_pdk: str  # the canonical LibreLane PDK value for the family
    pdk_root_subdir: str  # directory under PDK_ROOT (e.g. "sky130A", "gf180mcuD")
    std_cell_library: str  # default standard-cell library
    # Gate-level cell models for the cocotb gl_test, PDK-root-relative. ttsubmit
    # emits one `VERILOG_SOURCES += $(PDK_ROOT)/<entry>` line per entry.
    gl_verilog_sources: tuple[str, ...]
    validated: bool  # MandalaThread recipes/thresholds proven end-to-end here
    tt_shuttle: Optional[str] = None  # default tt-gds-action tag, if a TT shuttle exists
    notes: str = ""


# --- the registry ----------------------------------------------------------
# Keyed by canonical family. sky130 is the proven path (D-009, the
# tt_um_tapewright_pwm tile); the others are wired in but flagged unvalidated.


def _paired_gl(subdir: str, scl: str) -> tuple[str, ...]:
    base = f"{subdir}/libs.ref/{scl}/verilog"
    return (f"{base}/primitives.v", f"{base}/{scl}.v")


KNOWN_PDKS: dict[str, PdkProfile] = {
    "sky130": PdkProfile(
        family="sky130",
        display_name="SkyWater SKY130",
        pdk_names=("sky130A", "sky130B"),
        default_pdk="sky130A",
        pdk_root_subdir="sky130A",
        std_cell_library="sky130_fd_sc_hd",
        gl_verilog_sources=_paired_gl("sky130A", "sky130_fd_sc_hd"),
        validated=True,
        tt_shuttle="ttsky26c",
        notes="The proven path (D-009): tt_um_tapewright_pwm hardens clean and the "
        "tt-gds-action@ttsky26c gate runs green.",
    ),
    "gf180mcu": PdkProfile(
        family="gf180mcu",
        display_name="GlobalFoundries GF180MCU",
        pdk_names=("gf180mcuA", "gf180mcuB", "gf180mcuC", "gf180mcuD"),
        default_pdk="gf180mcuD",
        pdk_root_subdir="gf180mcuD",
        std_cell_library="gf180mcu_fd_sc_mcu7t5v0",
        gl_verilog_sources=_paired_gl("gf180mcuD", "gf180mcu_fd_sc_mcu7t5v0"),
        validated=True,
        tt_shuttle=None,
        notes="D-009 fallback; officially LibreLane-supported. Proven live: "
        "gf180_demo hardens clean (DRC/LVS/antenna 0, signoff clean) on GF180MCU "
        "via LibreLane 3.0.4 + ciel PDK 54435919abffb937387ec956209f9cf5fd2dfbee "
        "(regression: tests/test_pdk_validation.py). Recipe *recovery* tuning is "
        "still sky130-only (the demo closed on the first pass, so no recovery "
        "recipe was exercised here) — recipes therefore still emit a per-PDK "
        "re-tune caveat on gf180mcu; see patterns.validated_pdks.",
    ),
    "ihp-sg13g2": PdkProfile(
        family="ihp-sg13g2",
        display_name="IHP SG13G2 (130nm BiCMOS)",
        pdk_names=("ihp-sg13g2", "sg13g2"),
        default_pdk="ihp-sg13g2",
        pdk_root_subdir="ihp-sg13g2",
        std_cell_library="sg13g2_stdcell",
        # IHP ships a single combined cell-model file (no separate primitives.v).
        gl_verilog_sources=("ihp-sg13g2/libs.ref/sg13g2_stdcell/verilog/sg13g2_stdcell.v",),
        validated=True,
        tt_shuttle=None,
        notes="Open BiCMOS PDK; strength is analog/RF (out of scope, spec §7). "
        "Proven live (digital flow): ihp_demo hardens clean (DRC/LVS/antenna 0, "
        "signoff clean) on SG13G2 via LibreLane 3.0.4 + ciel PDK "
        "c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c (regression: "
        "tests/test_pdk_validation.py). LibreLane-native PDK config (libs.tech/"
        "librelane), default SCL sg13g2_stdcell. Recipe *recovery* tuning is still "
        "sky130-only (the demo closed first-pass) — recipes emit a per-PDK re-tune "
        "caveat on ihp-sg13g2; see patterns.validated_pdks.",
    ),
}

# The PDK the harness assumes when a config names none / an unknown one.
DEFAULT_FAMILY = "sky130"


def resolve_family(pdk: Optional[str]) -> Optional[str]:
    """Map a LibreLane ``PDK`` value (or a family key) to a canonical family key.

    Case-insensitive; accepts either the family (``"gf180mcu"``) or a concrete PDK
    name (``"gf180mcuD"``). Returns ``None`` if nothing matches.
    """
    if not pdk:
        return None
    key = pdk.strip().lower()
    if key in KNOWN_PDKS:
        return key
    for family, profile in KNOWN_PDKS.items():
        if key in {n.lower() for n in profile.pdk_names}:
            return family
    return None


def profile_for(pdk: Optional[str]) -> Optional[PdkProfile]:
    """The :class:`PdkProfile` for a PDK value/family, or ``None`` if unknown."""
    family = resolve_family(pdk)
    return KNOWN_PDKS[family] if family else None


def is_validated(pdk: Optional[str]) -> bool:
    """True only if ``pdk`` resolves to a profile MandalaThread has proven."""
    profile = profile_for(pdk)
    return bool(profile and profile.validated)


def gl_makefile_lines(profile: PdkProfile) -> str:
    """The ``VERILOG_SOURCES`` block for a profile's gate-level cell models."""
    return "\n".join(
        f"VERILOG_SOURCES += $(PDK_ROOT)/{src}" for src in profile.gl_verilog_sources
    )
