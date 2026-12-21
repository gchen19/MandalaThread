from pathlib import Path

import pytest

from mandalathread.ttsubmit import scaffold, validate_info

DESIGN = Path(__file__).parent.parent / "designs" / "tt_um_tapewright_pwm"


def test_scaffold_from_real_design(tmp_path):
    result = scaffold(DESIGN, tmp_path, shuttle="ttsky26c", pdk="sky130A")

    for rel in ("src/tt_um_tapewright_pwm.v", "info.yaml", "docs/info.md",
                "test/tb.v", "test/Makefile", "test/test.py",
                ".github/workflows/gds.yaml", "README.md"):
        assert (tmp_path / rel).exists(), rel

    assert "tt_um_tapewright_pwm user_project" in (tmp_path / "test/tb.v").read_text()
    assert "PROJECT_SOURCES = tt_um_tapewright_pwm.v" in (tmp_path / "test/Makefile").read_text()
    gds = (tmp_path / ".github/workflows/gds.yaml").read_text()
    assert "tt-gds-action@ttsky26c" in gds and "pdk: sky130A" in gds
    # the design's real cocotb test is carried over (not the stub)
    assert "duty" in (tmp_path / "test/test.py").read_text().lower()
    # the staged design's info.yaml is valid -> no warnings
    assert result.warnings == []


def test_scaffold_shuttle_and_pdk_override(tmp_path):
    result = scaffold(DESIGN, tmp_path, shuttle="ttgf26b", pdk="gf180mcuD")
    gds = (tmp_path / ".github/workflows/gds.yaml").read_text()
    assert "tt-gds-action@ttgf26b" in gds and "pdk: gf180mcuD" in gds
    # P4b: the gate-level Makefile uses the gf180 cell models, not sky130.
    mk = (tmp_path / "test/Makefile").read_text()
    assert "gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog/" in mk
    assert "sky130" not in mk
    assert "@@GL_SOURCES@@" not in mk  # placeholder fully substituted
    assert result.pdk == "gf180mcu"
    # gf180 is validated (Arc 2 live close) -> no "not yet validated" caveat.
    assert not any("not yet validated" in w for w in result.warnings)


def test_scaffold_unvalidated_pdk_warns(tmp_path, monkeypatch):
    # All known PDKs are validated now (Arc 2), so force an unvalidated profile to
    # exercise the best-effort caveat: scaffolding still proceeds with the right
    # cell models, just with a warning.
    import dataclasses

    from mandalathread import pdk as pdk_profiles

    unproven = dataclasses.replace(
        pdk_profiles.KNOWN_PDKS["ihp-sg13g2"], validated=False
    )
    monkeypatch.setitem(pdk_profiles.KNOWN_PDKS, "ihp-sg13g2", unproven)

    result = scaffold(DESIGN, tmp_path, pdk="ihp-sg13g2")
    mk = (tmp_path / "test/Makefile").read_text()
    assert "ihp-sg13g2/libs.ref/sg13g2_stdcell/verilog/" in mk
    assert result.pdk == "ihp-sg13g2"
    assert any("not yet validated" in w for w in result.warnings)


def test_scaffold_sky130_uses_sky130_cell_models(tmp_path):
    scaffold(DESIGN, tmp_path)  # default pdk
    mk = (tmp_path / "test/Makefile").read_text()
    assert "sky130A/libs.ref/sky130_fd_sc_hd/verilog/primitives.v" in mk
    assert "sky130A/libs.ref/sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v" in mk


def test_scaffold_unknown_pdk_falls_back_with_warning(tmp_path):
    result = scaffold(DESIGN, tmp_path, pdk="madeup")
    mk = (tmp_path / "test/Makefile").read_text()
    assert "sky130A/libs.ref/sky130_fd_sc_hd/verilog/" in mk  # safe fallback
    assert result.pdk == "sky130"
    assert any("unrecognised" in w for w in result.warnings)


def test_validate_info_flags_problems():
    warns = " ".join(validate_info(
        {"project": {"top_module": "foo", "source_files": []}, "pinout": {"ui": ["a"]}}
    ))
    assert "tt_um_" in warns        # top_module should start with tt_um_
    assert "source_files" in warns  # empty sources
    assert "yaml_version" in warns  # missing / != 6
    assert "list-form" in warns     # list-form pinout


def test_missing_info_raises(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(FileNotFoundError):
        scaffold(tmp_path / "empty", tmp_path / "out")
