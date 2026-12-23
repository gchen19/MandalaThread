"""The PDKs this package knows, and what differs between them.

``validated`` means that we hardened one small design on that PDK with LibreLane 3.0.4
and that DRC, LVS and antenna checks were clean. It says nothing about other designs, nor
about the numbers in our fixes: each fix names the PDKs it was measured on.

The current Tiny Tapeout shuttle is not listed here, because it changes several times a
year. The template repository names it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class PdkProfile:
    family: str  # "sky130", "gf180mcu", "ihp-sg13g2" or "ihp-sg13cmos5l"
    display_name: str
    pdk_names: tuple[str, ...]  # values of LibreLane's PDK variable in this family
    default_pdk: str
    std_cell_library: str
    validated: bool
    tt_template: str  # Tiny Tapeout's Verilog template for this PDK
    notes: str = ""


_TT = "https://github.com/TinyTapeout/"

KNOWN_PDKS: dict[str, PdkProfile] = {
    "sky130": PdkProfile(
        family="sky130",
        display_name="SkyWater SKY130",
        pdk_names=("sky130A", "sky130B"),
        default_pdk="sky130A",
        std_cell_library="sky130_fd_sc_hd",
        validated=True,
        tt_template=_TT + "ttsky-verilog-template",
        notes="Most of our runs use this PDK. designs/tt_um_tapewright_pwm hardened "
              "clean on it.",
    ),
    "gf180mcu": PdkProfile(
        family="gf180mcu",
        display_name="GlobalFoundries GF180MCU",
        pdk_names=("gf180mcuA", "gf180mcuB", "gf180mcuC", "gf180mcuD"),
        default_pdk="gf180mcuD",
        std_cell_library="gf180mcu_fd_sc_mcu7t5v0",
        validated=True,
        tt_template=_TT + "ttgf-verilog-template",
        notes="designs/gf180_demo hardened clean on gf180mcuD (PDK commit "
              "54435919abffb937387ec956209f9cf5fd2dfbee) in the first run, so no fix was "
              "tried on this PDK.",
    ),
    "ihp-sg13g2": PdkProfile(
        family="ihp-sg13g2",
        display_name="IHP SG13G2 (130 nm BiCMOS)",
        pdk_names=("ihp-sg13g2", "sg13g2"),
        default_pdk="ihp-sg13g2",
        std_cell_library="sg13g2_stdcell",
        validated=True,
        tt_template=_TT + "ttihp-verilog-template",
        notes="designs/ihp_demo hardened clean (PDK commit "
              "c4b8b4e5e7a05f375cca3815d51b3a37721fbf5c) in the first run, so no fix was "
              "tried on this PDK.",
    ),
    "ihp-sg13cmos5l": PdkProfile(
        family="ihp-sg13cmos5l",
        display_name="IHP SG13CMOS5L (130 nm CMOS, 5 metal layers)",
        pdk_names=("ihp-sg13cmos5l", "sg13cmos5l"),
        default_pdk="ihp-sg13cmos5l",
        std_cell_library="sg13cmos5l_stdcell",
        validated=False,
        tt_template=_TT + "ttihp-verilog-template",
        notes="The default PDK of Tiny Tapeout's IHP template, which hardens it with a "
              "3.1 release candidate of LibreLane. We have not hardened a design on it.",
    ),
}


def resolve_family(pdk: Optional[str]) -> Optional[str]:
    """The family of a LibreLane ``PDK`` value or family name, in any letter case.
    None if it is not known."""
    if not pdk:
        return None
    key = pdk.strip().lower()
    for family, profile in KNOWN_PDKS.items():
        if key == family or key in {n.lower() for n in profile.pdk_names}:
            return family
    return None


def profile_for(pdk: Optional[str]) -> Optional[PdkProfile]:
    family = resolve_family(pdk)
    return KNOWN_PDKS[family] if family else None


def is_validated(pdk: Optional[str]) -> bool:
    profile = profile_for(pdk)
    return bool(profile and profile.validated)
