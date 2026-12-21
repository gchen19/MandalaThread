import json

import pytest

from mandalathread.config import diff_config, load_config, mutate_config, write_config


def test_mutate_is_pure_and_returns_new():
    original = {"FP_CORE_UTIL": 45, "CLOCK_PERIOD": 10}
    changed = mutate_config(original, {"FP_CORE_UTIL": 40})
    assert changed["FP_CORE_UTIL"] == 40
    assert original["FP_CORE_UTIL"] == 45  # input untouched
    assert changed is not original


def test_mutate_none_removes_key():
    out = mutate_config({"A": 1, "B": 2}, {"B": None})
    assert out == {"A": 1}


def test_diff_reports_added_removed_changed():
    d = diff_config({"A": 1, "B": 2}, {"A": 1, "B": 3, "C": 9})
    assert d["added"] == {"C": 9}
    assert d["removed"] == {}
    assert d["changed"] == {"B": {"from": 2, "to": 3}}


def test_json_roundtrip(tmp_path):
    cfg = {"DESIGN_NAME": "spm", "CLOCK_PERIOD": 10, "FP_CORE_UTIL": 45}
    p = write_config(cfg, tmp_path / "config.json")
    assert json.loads(p.read_text()) == cfg
    assert load_config(p) == cfg


def test_yaml_roundtrip(tmp_path):
    pytest.importorskip("yaml")
    cfg = {"DESIGN_NAME": "spm", "CLOCK_PERIOD": 10}
    p = write_config(cfg, tmp_path / "config.yaml")
    assert load_config(p) == cfg


def test_unsupported_format_raises(tmp_path):
    with pytest.raises(ValueError):
        load_config(tmp_path / "config.tcl")
