"""Tiny Tapeout bundles, built on a small stand-in for the official template."""

import copy
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from mandalathread import ttsubmit
from mandalathread.ttsubmit import scaffold, validate_info

DESIGN = Path(__file__).parent.parent / "designs" / "tt_um_tapewright_pwm"
INFO = yaml.safe_load((DESIGN / "info.yaml").read_text())

TEMPLATE = {
    "info.yaml": "project:\n  top_module: tt_um_demo\n  source_files: [project.v]\n",
    "src/project.v": "module tt_um_demo(); endmodule\n",
    "src/config.json": "{}\n",
    "docs/info.md": "## How it works\n\nExplain how your project works\n",
    "test/tb.v": "module tb(); tt_um_demo user_project (); endmodule\n",
    "test/test.py": "# example\n",
    "test/Makefile": "PROJECT_SOURCES = project.v\nPDK ?= {pdk}\n"
                     "COCOTB_TEST_MODULES = test\n",
    ".github/workflows/gds.yaml":
        "jobs:\n  gds:\n    steps:\n      - uses: TinyTapeout/tt-gds-action@tt99a\n"
        "        with:\n          pdk: {pdk} # a comment\n"
        "      - uses: TinyTapeout/tt-gds-action/gl_test@tt99a\n",
    ".github/workflows/docs.yaml": "      - uses: TinyTapeout/tt-gds-action/docs@tt99a\n",
    ".git/HEAD": "not a real checkout\n",
}


def make_template(path, pdk="sky130A"):
    for name, text in TEMPLATE.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text.replace("{pdk}", pdk))
    return path


@pytest.fixture
def template(tmp_path):
    return make_template(tmp_path / "template")


@pytest.fixture
def design(tmp_path):
    d = tmp_path / "design"
    shutil.copytree(DESIGN, d, ignore=shutil.ignore_patterns("runs", "sim_build"))
    return d


def test_bundle_takes_the_shuttle_from_the_template(tmp_path, template):
    out = tmp_path / "out"
    r = scaffold(DESIGN, out, template=template)
    assert r.ok, r.errors
    assert (r.shuttle, r.pdk) == ("tt99a", "sky130A")
    assert "tt_um_tapewright_pwm user_project" in (out / "test/tb.v").read_text()
    makefile = (out / "test/Makefile").read_text()
    assert "PROJECT_SOURCES = tt_um_tapewright_pwm.v\n" in makefile
    assert "COCOTB_TEST_MODULES = test_pwm\n" in makefile
    assert (out / "test/test_pwm.py").exists() and not (out / "test/test.py").exists()
    assert not (out / "src/project.v").exists() and not (out / ".git").exists()
    assert (out / "docs/info.md").read_text() == (DESIGN / "docs/info.md").read_text()
    assert (out / "info.yaml").read_text() == (DESIGN / "info.yaml").read_text()
    assert set(r.files) == {str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()}


def test_shuttle_can_be_replaced_everywhere(tmp_path, template):
    r = scaffold(DESIGN, tmp_path / "out", template=template, shuttle="tt42b")
    flows = tmp_path / "out" / ".github" / "workflows"
    for f in flows.iterdir():
        assert "tt99a" not in f.read_text() and "@tt42b" in f.read_text()
    assert r.shuttle == "tt42b" and any("tt99a" in w for w in r.warnings)


def test_the_ihp_template_serves_two_pdks(tmp_path):
    t = make_template(tmp_path / "t", "ihp-sg13cmos5l")
    r = scaffold(DESIGN, tmp_path / "a", template=t, pdk="ihp-sg13g2")
    assert r.ok, r.errors
    assert "pdk: ihp-sg13g2\n" in (tmp_path / "a/.github/workflows/gds.yaml").read_text()
    assert "PDK ?= ihp-sg13g2\n" in (tmp_path / "a/test/Makefile").read_text()
    r = scaffold(DESIGN, tmp_path / "b", template=t, pdk="ihp-sg13cmos5l")
    assert r.ok and any("not hardened" in w for w in r.warnings)


def test_a_design_without_tests_is_told_that_the_example_fails(tmp_path, design, template):
    shutil.rmtree(design / "test")
    r = scaffold(design, tmp_path / "out", template=template)
    assert r.ok and any("no cocotb test" in w for w in r.warnings)


def _fails(tmp_path, design, template, word, **kw):
    r = scaffold(design, tmp_path / "out", template=template, **kw)
    assert not r.ok and r.files == []
    assert word in " ".join(r.errors), r.errors
    assert not (tmp_path / "out").exists()


def test_a_bundle_that_would_be_rejected_is_not_written(tmp_path, design, template):
    docs, src = design / "docs/info.md", design / "src/tt_um_tapewright_pwm.v"
    good_docs, good_src = docs.read_text(), src.read_text()
    docs.write_text("## How it works\n\nExplain how your project works\n")
    _fails(tmp_path, design, template, "How it works")
    docs.unlink()
    _fails(tmp_path, design, template, "docs/info.md is missing")
    docs.write_text(good_docs)
    src.write_text(good_src.replace("module tt_um_tapewright_pwm", "module other"))
    _fails(tmp_path, design, template, "0 times")
    src.unlink()
    _fails(tmp_path, design, template, "does not exist")
    src.write_text(good_src)
    (design / "info.yaml").write_text("a: [\n")
    _fails(tmp_path, design, template, "not valid YAML")


def test_wrong_template_pdk_or_target(tmp_path, design, template):
    _fails(tmp_path, design, template, "for sky130A", pdk="gf180mcuD")
    _fails(tmp_path, design, template, "unknown PDK", pdk="madeup")
    _fails(tmp_path, design, tmp_path / "nothing", "not a Tiny Tapeout")
    _fails(tmp_path, design, template, "not a shuttle tag", shuttle="x\ny")
    full = tmp_path / "full"
    full.mkdir()
    (full / "mine.txt").write_text("keep")
    r = scaffold(design, full, template=template)
    assert not r.ok and [p.name for p in full.iterdir()] == ["mine.txt"]


def test_template_that_cannot_be_fetched(tmp_path, design, monkeypatch):
    monkeypatch.setattr(ttsubmit.subprocess, "run", lambda *a, **k:
                        subprocess.CompletedProcess(a, 128, "", "could not resolve host"))
    monkeypatch.setattr(ttsubmit, "_check_sources", lambda *a: ([], []))
    _fails(tmp_path, design, None, "could not resolve host")


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not on PATH")
def test_ports_are_checked(tmp_path, design, template):
    src = design / "src/tt_um_tapewright_pwm.v"
    text = src.read_text()
    src.write_text(text.replace("rst_n", "reset"))
    _fails(tmp_path, design, template, "needs the port rst_n")


def test_without_yosys_the_ports_are_reported_as_not_checked(tmp_path, template, monkeypatch):
    monkeypatch.setattr(ttsubmit._yosys.shutil, "which", lambda name: None)
    r = scaffold(DESIGN, tmp_path / "out", template=template)
    assert r.ok and any("ports" in w and "not checked" in w for w in r.warnings)


BAD_INFO = [
    (("yaml_version",), 5, "yaml_version"),
    (("project", "title"), "", "title"),
    (("project", "language"), "Wokwi", "Wokwi"),
    (("project", "tiles"), "2x1", "2x1"),
    (("project", "top_module"), "pwm", "tt_um_"),
    (("project", "top_module"), "tt_um_microtile_group_1", "microtile_group"),
    (("project", "source_files"), [], "source_files"),
    (("project", "source_files"), ["*.v"], "plain path"),
    (("project", "source_files"), ["../x.v"], "plain path"),
    (("project", "clock_hz"), "10 MHz", "clock_hz"),
    (("pinout",), None, "pinout"),
    (("pinout", "ui[8]"), "x", "remove ui[8]"),
    (("pinout", "uo[0]"), None, "missing uo[0]"),
    (("pinout",), {p: "" for p in ttsubmit._PINS}, "every pin is empty"),
    (("project",), None, "no project section"),
]


@pytest.mark.parametrize("path,value,word", BAD_INFO)
def test_validate_info(path, value, word):
    info = copy.deepcopy(INFO)
    assert validate_info(info) == []
    at = info
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = value
    (error,) = validate_info(info)
    assert word in error


def test_tile_sizes_depend_on_the_pdk():
    info = copy.deepcopy(INFO)
    info["project"]["tiles"] = "2x1"
    assert validate_info(info, "gf180mcuD") == []


def test_missing_info_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        scaffold(tmp_path, tmp_path / "out")


def test_more_info_rules():
    info = copy.deepcopy(INFO)
    info["project"]["tiles"] = "micro"
    assert validate_info(info, "sky130A") == validate_info(info, "ihp-sg13cmos5l") == []
    assert "micro" in validate_info(info, "ihp-sg13g2")[0]
    info = copy.deepcopy(INFO)
    info["project"]["uses_3v3"] = True
    assert "analog project" in validate_info(info)[0]
    # The official check takes a full list of analog pins, but not a part of it.
    info = copy.deepcopy(INFO)
    info["pinout"].update({f"ua[{i}]": "" for i in range(6)})
    assert validate_info(info) == []
    del info["pinout"]["ua[3]"]
    assert "ua[3]" in validate_info(info)[0]


def test_files_the_tests_need_are_copied(tmp_path, design, template):
    (design / "test" / "firmware.hex").write_text("00\n")
    (design / "test" / "results.xml").write_text("old")
    r = scaffold(design, tmp_path / "out", template=template)
    assert "test/firmware.hex" in r.files and "test/results.xml" not in r.files


def test_a_template_cannot_delete_files_elsewhere(tmp_path, design, template):
    keep = tmp_path / "keep.v"
    keep.write_text("mine")
    (template / "info.yaml").write_text(
        f"project:\n  top_module: tt_um_demo\n  source_files: [{keep}, ../info.yaml]\n")
    assert scaffold(design, tmp_path / "out", template=template).ok
    assert keep.read_text() == "mine"
    (template / "info.yaml").write_text("a: 1\n")
    _fails(tmp_path / "2", design, template, "has no project")
