from pathlib import Path

import pytest

from tapewright.ttsubmit import scaffold, validate_info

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
    scaffold(DESIGN, tmp_path, shuttle="ttgf26b", pdk="gf180mcuD")
    gds = (tmp_path / ".github/workflows/gds.yaml").read_text()
    assert "tt-gds-action@ttgf26b" in gds and "pdk: gf180mcuD" in gds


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
