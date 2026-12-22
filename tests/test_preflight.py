"""Project checks before hardening. The expected messages are those of tt-support-tools."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pytest

from mandalathread import preflight as pf

PINS = "".join(f'  {n}[{i}]: "{n}{i}"\n' for n in ("ui", "uo", "uio") for i in range(8))


def info(title="T", author="A", description="D", tiles="1x1", top="tt_um_x",
         clock_hz="50000000", files=("project.v",), pins=PINS, extra="") -> str:
    return (f'# comment\nproject:\n  title: "{title}"   # Project title\n'
            f'  author: "{author}"\n  description: "{description}"\n'
            f'  language: "Verilog"\n  clock_hz: {clock_hz}\n  tiles: "{tiles}"\n'
            f'  top_module: "{top}"\n{extra}  source_files:\n'
            + "".join(f'    - "{f}"\n' for f in files)
            + f"\npinout:\n{pins}\nyaml_version: 6\n")


def project(root: Path, config='{\n  "//": "a",\n  "//": "b",\n  "CLOCK_PERIOD": 20\n}\n',
            text=None, **kw) -> Path:
    """A project the official tool accepts, unless told otherwise."""
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "info.yaml").write_text(info(**kw) if text is None else text)
    (root / "src" / "project.v").write_text("module tt_um_x (input clk);\nendmodule\n")
    if config is not None:
        (root / "src" / "config.json").write_text(config)
    return root


def errors(root, **kw):
    return [p.message for p in pf.preflight(root, **kw).errors]


# --------------------------------------------------------------------- the YAML

def values(n):
    v = n.value
    if isinstance(v, dict):
        return {k: values(x) for k, x in v.items()}
    return [values(x) for x in v] if isinstance(v, list) else v


@pytest.mark.parametrize("text", [
    'a: "x" # c\nb: y z # c\nc:\n', "a:\n- x\n- 'it''s'\nb: 1\n", "a: |\n  t\n  u\nb: >-\n  x\n",
    "a: [x, \"y\"]\nb: []\nc: [x,\n  y]\n", "---\na: 0x10\nb: 010\nc: 1_000\nd: 1.5\ne: 1e5\n",
    "a: yes\nb: ~\nc: null\nd: Off\ne: nO\n", "a: one\n  two\nb: \"one\n  two\"\n",
    "ui[0]: \"\"\nui[1]: a[1]\nui[2]: x#y\n", "a:\n  b:\n    c: 1\n  d: 2\ne: 3\n",
    "a: http://x/y\nb: -x\nc: a:b\n", "\ufeffa: 1\r\nb: 2\r\n", '"a b" : 1\n', "a:\n    x\n",
    "a: [ 'x' , y z,\n ]\n", 'a: "x\\ty\\\\n\\"\\/"\n'])
def test_reader_agrees_with_pyyaml(text):
    import yaml
    assert values(pf.read_yaml(text)) == yaml.safe_load(text.replace("\r\n", "\n"))


@pytest.mark.parametrize("text,line", [
    # Seen in public jobs: one space too many.
    ('project:\n  title: "x"   # t\n   author: "y"\n', 3),
    ("project:\n  title: x\n   author: y\n", 3), ('p:\n    title: "x"\n  author: "y"\n', 3),
    ("a: b: c\n", 1), ('a: "x" y\n', 1), ('a: "x\nb: "y"\n', 1), ('a: "x\nb: 1\n', 1),
    ("a:\n\t- x\n", 2), ("a: 1\nb\nc: 2\n", 2), ("a: @x\n", 1), ('a: "\\d"\n', 1),
    ("a: x\t\n", 1), ("a: 1\n- b\n", 2), ("a: x\x07\n", 1)])
def test_reader_errors_are_errors_in_pyyaml_too(text, line):
    import yaml
    with pytest.raises(yaml.YAMLError):
        yaml.safe_load(text)
    with pytest.raises(pf.YamlError) as e:
        pf.read_yaml(text)
    assert e.value.line == line


@pytest.mark.parametrize("text", [
    "a: &x 1\nb: *x\n", "a: {b: 1,\nc: 2}\n", "a: !!str 1\n", "? a\n: b\n", "a: 1\n---\nb: 2\n",
    "a: {\n  b: 1\n}\nc: 2\n", "a:\n  - b: 1\n    c: 2\n", "a: [ , ]\n", "a: [x, , y]\n",
    "a: [a\"b\"]\n", 'a: "\\x41"\n', '"\\x41": 1\n', "'it''s': 1\n"])
def test_reader_admits_what_it_does_not_cover(text):
    try:
        assert pf.unknown_lines(pf.read_yaml(text))
    except pf.YamlUnsure:
        pass


def test_unread_yaml_is_not_an_error(tmp_path):
    p = pf.preflight(project(tmp_path, text="%YAML 1.1\n---\nproject: {}\n"),
                     target="tinytapeout")
    assert p.ok and any("does not read" in s for s in p.not_checked)
    p = pf.preflight(project(tmp_path, text=info().replace('"tt_um_x"', "!!str tt_um_x")))
    assert p.ok and any("line 9" in s for s in p.not_checked)


# ----------------------------------------------------------------- Tiny Tapeout

def test_sound_project(tmp_path):
    p = pf.preflight(project(tmp_path))
    assert (p.target, p.ok, p.problems) == ("tinytapeout", True, [])
    assert p.not_checked  # the ports are never claimed to be fine
    assert "no errors" in pf.to_text(p)


def test_untouched_template(tmp_path):
    pins = "".join(f'  {n}[{i}]: ""\n' for n in ("ui", "uo", "uio") for i in range(8))
    p = pf.preflight(project(tmp_path, title="", author="", description="", clock_hz="0",
                             pins=pins))
    assert [e.message for e in p.errors] == [
        "Project title cannot be empty", "Project author cannot be empty",
        "Project description cannot be empty"]
    assert [e.line for e in p.errors] == [3, 4, 5]
    assert [x.level for x in p.problems[3:]] == [pf.WARNING]  # pinout: docs job only


@pytest.mark.parametrize("kw,message", [
    ({"tiles": "9x9"}, "Invalid value for 'tiles' in 'project' section: 9x9"),
    ({"top": "my_top"}, "Top module must start with 'tt_um_' (e.g. tt_um_my_project)"),
    ({"top": "tt_um_y"},
     "Couldn't find verilog module 'tt_um_y' in any of the project's source files"),
    ({"files": ["project.v", "no.v"]}, "no.v doesn't exist in the repo"),
    ({"files": ["*.v"]}, "* not allowed, please specify each file"),
    ({"files": []}, "'source_files' must be a non-empty list"),
    ({"clock_hz": "50e6"},
     "Invalid value for 'clock_hz' in 'project' section, must be an integer"),
    ({"pins": PINS.replace('  uo[3]: "uo3"\n', "")}, "Missing 'uo[3]' in 'pinout' section"),
    ({"pins": PINS + '  led: "x"\n'},
     "Invalid keys ['led'] in 'pinout' section. Please remove them."),
    ({"extra": "  analog_pins: 7\n"},
     "Invalid value for 'analog_pins' in 'project' section, must be between 0 and 6"),
])
def test_rejected_like_the_official_tool(tmp_path, kw, message):
    assert errors(project(tmp_path, **kw)) == [message]


@pytest.mark.parametrize("old,new,message", [
    ("yaml_version: 6", "yaml_version: 4", "Unsupported YAML version: 4, expected 6"),
    ("yaml_version: 6", 'yaml_version: "6"', "Unsupported YAML version: 6, expected 6"),
    ("yaml_version: 6", "", "Missing 'yaml_version'"),
    ('title: "T"', "title:", "Missing key 'title' in 'project' section"),
    ("pinout:\n" + PINS, "", "Missing 'pinout' section"),
])
def test_edited_info(tmp_path, old, new, message):
    assert errors(project(tmp_path, text=info().replace(old, new))) == [message]


def test_a_missing_key_is_not_told_to_fill_in_the_quotes(tmp_path):
    (e,) = pf.preflight(project(tmp_path, text=info().replace('  author: "A"\n', ""))).errors
    assert e.fix == 'For example: author: "..."'


def test_broken_yaml_hides_the_rest_but_not_the_config(tmp_path):
    p = pf.preflight(project(tmp_path, config=None,
                             text=info(title="").replace("  author", "   author")))
    assert [(e.file, e.line) for e in p.errors] == [("info.yaml", 4), ("src/config.json", None)]
    assert "the rest of info.yaml" in p.not_checked


def test_tiles_depend_on_the_pdk(tmp_path):
    root = project(tmp_path, tiles="2x1")
    assert errors(root, pdk="sky130A") and not errors(root, pdk="gf180mcuD")
    p = pf.preflight(root)
    assert p.ok and any("2x1" in s for s in p.not_checked)
    flow = root / ".github" / "workflows" / "gds.yaml"
    flow.parent.mkdir(parents=True)
    flow.write_text("jobs:\n  gds:\n    steps:\n      - name: Build GDS\n"
                    "        uses: TinyTapeout/tt-gds-action@ttsky27a\n        with:\n"
                    "          pdk: sky130A\n      - uses: other\n")
    assert pf.guess_pdk(root) == "sky130A" and errors(root)
    # the checkout's own table wins over the built-in one
    table = root / "tt" / "tech" / "sky130A" / "tile_sizes.yaml"
    table.parent.mkdir(parents=True)
    table.write_text('2x1: "0 0 334.88 111.52"\n')
    assert not errors(root)


def test_hints(tmp_path):
    root = project(tmp_path, files=["src/project.v"])
    assert "Write project.v" in pf.preflight(root).errors[0].fix
    root = project(tmp_path, files=["Project.v"])
    if not (root / "src" / "Project.v").exists():  # a case-sensitive file system
        assert "Did you mean project.v?" in pf.preflight(root).errors[0].fix
    root = project(tmp_path, top="tt_um_y")
    assert "tt_um_x in src/project.v" in pf.preflight(root).errors[0].fix


def test_top_module_twice_and_not_utf8(tmp_path):
    root = project(tmp_path, files=["project.v", "b.v"])
    (root / "src" / "b.v").write_text("// module tt_um_x\n")
    assert "found in multiple source files: project.v, b.v" in errors(root)[0]
    (root / "src" / "b.v").write_bytes(b"\n// caf\xe9\n")
    assert [(e.file, e.line) for e in pf.preflight(root).errors] == [("src/b.v", 2)]


def test_a_very_long_file_name(tmp_path):
    name = "a" * 5000  # Path.exists() raises "File name too long"
    assert errors(project(tmp_path, files=[name])) == [f"{name} doesn't exist in the repo"]


def test_files_outside_the_project_are_not_read(tmp_path):
    (tmp_path / "secret.v").write_text("module tt_um_secret; endmodule\n")
    root = project(tmp_path / "p", files=["../../secret.v"])
    p = pf.preflight(root)
    assert p.ok and "tt_um_secret" not in pf.to_text(p)
    assert "src/../../secret.v: it is outside the project" in p.not_checked


def test_vhdl_top_is_not_guessed(tmp_path):
    root = project(tmp_path, files=["a.vhdl"])
    (root / "src" / "a.vhdl").write_text("entity tt_um_x is end;")
    p = pf.preflight(root)
    assert p.ok and any("VHDL" in s for s in p.not_checked)


def test_wokwi(tmp_path):
    text = info().replace('"Verilog"', '"Wokwi"\n  wokwi_id: 0').replace(
        '  top_module: "tt_um_x"\n', "").replace('  source_files:\n    - "project.v"\n', "")
    assert errors(project(tmp_path, text=text)) == ["Please provide a valid Wokwi project ID"]
    assert errors(project(tmp_path, text=text.replace("_id: 0", "_id: 4123"))) == []


@pytest.mark.parametrize("config,line", [
    ('{\n "a": 1, }\n', 2), ('{\n "a": 1\n "b": 2\n}\n', 3), ("[]", None), (None, None)])
def test_bad_config(tmp_path, config, line):
    (e,) = pf.preflight(project(tmp_path, config=config)).errors
    assert (e.file, e.line) == ("src/config.json", line)


def test_config_notes_are_not_errors(tmp_path):
    p = pf.preflight(project(tmp_path, config=json.dumps(
        {"FP_SIZING": "absolute", "DIE_AREA": [0, 0, 9, 9], "FP_CORE_UTIL": 40,
         "CLOCK_PERIOD": 20}, indent=1)))
    assert p.ok and [(x.level, x.line) for x in p.problems] == [("note", 3), ("note", 9)]
    # With relative sizing FP_CORE_UTIL is not inert.
    p = pf.preflight(project(tmp_path, config='{"FP_CORE_UTIL": 40, "CLOCK_PERIOD": 20}'))
    assert p.problems == []


@pytest.mark.parametrize("period,levels", [
    ("20", []), ("20.1", []), ("40", ["warning"]), ("10", ["note"]), ('"20"', [])])
def test_clock(tmp_path, period, levels):
    p = pf.preflight(project(tmp_path, config=f'{{"CLOCK_PERIOD": {period}}}'))
    assert p.ok and [x.level for x in p.problems] == levels


def test_clock_set_per_pdk_is_not_checked(tmp_path):
    p = pf.preflight(project(
        tmp_path, config='{"CLOCK_PERIOD": 40, "pdk::sky130*": {"CLOCK_PERIOD": 20}}'))
    assert p.problems == [] and any("CLOCK_PERIOD" in s for s in p.not_checked)


@pytest.mark.parametrize("clock_hz,period", [
    ("1" + "0" * 400, "20"), ("50000000", "1" + "0" * 400), ("50000000", "NaN"),
    ("50000000", "1e-300")])
def test_absurd_clocks_are_not_checked(tmp_path, clock_hz, period):
    p = pf.preflight(project(tmp_path, clock_hz=clock_hz,
                             config=f'{{"CLOCK_PERIOD": {period}}}'))
    assert p.problems == [] and any("CLOCK_PERIOD" in s for s in p.not_checked)


def test_missing_constraint_file(tmp_path):
    root = project(tmp_path, config='{"CLOCK_PERIOD": 20, "PNR_SDC_FILE": "dir::a.sdc"}')
    assert errors(root) == ["PNR_SDC_FILE points to a.sdc, which does not exist"]
    (root / "src" / "a.sdc").write_text("")
    assert errors(root) == []


# ------------------------------------------------------------------ wafer.space

@pytest.fixture
def ws(tmp_path):
    for d in ("src", "librelane/slots"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "Makefile").write_text("DEFAULT_SLOT = 1x1\nSLOT ?= $(DEFAULT_SLOT)\n")
    (tmp_path / "librelane" / "slots" / "slot_1x1.yaml").write_text("FP_SIZING: absolute\n")
    (tmp_path / "src" / "chip_top.sv").write_text("module chip_top; endmodule\n")
    (tmp_path / "librelane" / "config.yaml").write_text(
        "DESIGN_NAME: chip_top\nVERILOG_FILES:\n- dir::../src/chip_top.sv\n"
        "CLOCK_PERIOD: 40 # 25 MHz\nPAD: [a, b]\nX:\n  k: v\n")
    return tmp_path


def test_wafer_space(ws):
    p = pf.preflight(ws)
    assert (p.target, p.ok, p.problems) == ("wafer-space", True, []) and p.not_checked
    cfg = ws / "librelane" / "config.yaml"
    cfg.write_text(cfg.read_text() + "PDN_CFG: dir::pdn.tcl\nDIE_AREA: [0, 0, 1, 1]\n")
    (ws / "src" / "chip_top.sv").unlink()
    (ws / "Makefile").write_text("DEFAULT_SLOT = 2x2\n")
    p = pf.preflight(ws)
    assert [(e.file, e.line) for e in p.errors] == [
        ("Makefile", 1), ("librelane/config.yaml", 3), ("librelane/config.yaml", 8)]
    assert [x.message for x in p.problems if x.level == "warning"] == [
        "DIE_AREA here overrides the slot file"]


# -------------------------------------------------------------------- interface

def cli(*argv) -> int:
    p = argparse.ArgumentParser()
    pf.register_cli(p.add_subparsers())
    args = p.parse_args(["preflight", *map(str, argv)])
    return args.func(args)


def test_cli(tmp_path, capsys):
    good, bad = project(tmp_path / "good"), project(tmp_path / "bad", title="")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert (cli(good), cli(bad), cli(empty), cli(tmp_path / "none")) == (0, 1, 2, 2)
    capsys.readouterr()
    assert cli(bad, "--format", "json") == 1
    d = json.loads(capsys.readouterr().out)
    assert d["ok"] is False and d["problems"][0] == {
        "level": "error", "file": "info.yaml", "line": 3,
        "message": "Project title cannot be empty",
        "fix": "Write a title between the quotes."}
    assert cli(empty, "--target", "tinytapeout") == 1  # asked for by name: info.yaml missing


def test_markdown_escapes_file_content(tmp_path):
    root = project(tmp_path, tiles="<img src=x> [a](http://b) @all")
    md = pf.to_markdown(pf.preflight(root))
    assert "\\<img" in md and "\\[a\\]" in md and "@all" not in md


def test_never_raises_on_odd_trees(tmp_path):
    root = project(tmp_path)
    for text in ("", "x", "[]", "project:\n", "project: 1\n", "- a\n", "project:\n  - a\n",
                 "project:\n  title: [a]\n  source_files:\n    a: b\npinout: x\n",
                 "a:\n" + "".join(" " * i + "a:\n" for i in range(1, 3000))):
        (root / "info.yaml").write_text(text)
        pf.to_markdown(pf.preflight(root, target="tinytapeout"))
    (root / "info.yaml").write_bytes(b"\xff\xfe")
    assert errors(root, target="tinytapeout") == ["The file is not valid UTF-8"]
    (root / "info.yaml").unlink()
    (root / "info.yaml").mkdir()
    (root / "src" / "config.json").write_text("[" * 100_000)
    pf.preflight(root, target="tinytapeout")


@pytest.mark.parametrize("text", [
    "\n" * 200_000 + "x", "a: x" + "\n " * 200_000 + "z", "a: [x" + " " * 200_000 + "y]"])
def test_no_quadratic_time(tmp_path, text):
    root = project(tmp_path, text=text)
    start = time.monotonic()
    pf.detect_project(root)
    pf.preflight(root, target="tinytapeout")
    assert time.monotonic() - start < 10  # each took more than 20 s


def test_own_tile():
    """This tile is hardened with its own config.yaml, so the one thing the Tiny Tapeout
    action would miss is src/config.json."""
    root = Path(__file__).resolve().parent.parent / "designs" / "tt_um_tapewright_pwm"
    if not (root / "info.yaml").exists():
        pytest.skip("the design is not in this checkout")
    assert [e.message for e in pf.preflight(root).errors] in (
        [], ["src/config.json is missing"])
