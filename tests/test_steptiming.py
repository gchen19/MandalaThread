"""Step times and memory, on directories laid out like LibreLane's."""

import json

from mandalathread.steptiming import parse_process_stats, step_timings_from_run


def _stats(path, runtime, memory):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"time": {"runtime": runtime},
                                "peak_resources": {"memory_rss": memory}}))


def test_corners_and_sub_steps_count(tmp_path):
    sta = tmp_path / "55-openroad-stapostpnr"
    _stats(sta / "max_ss" / "sta.process_stats.json", "00:00:05.000", "100MiB")
    _stats(sta / "min_ff" / "sta.process_stats.json", "00:00:04.000", "300MiB")
    (sta / "runtime.txt").write_text("00:00:06.000")
    assert step_timings_from_run(tmp_path) == (
        {"55-openroad-stapostpnr": 6.0}, {"55-openroad-stapostpnr": 300.0})
    # Corners run at the same time, so without the wall time their sum would be wrong.
    (sta / "runtime.txt").unlink()
    assert step_timings_from_run(tmp_path)[0] == {}


def test_all_programs_of_a_step_count(tmp_path):
    step = tmp_path / "53-odb-cellfrequencytables"
    _stats(step / "a.process_stats.json", "00:00:01.000", "10MiB")
    _stats(step / "b.process_stats.json", "00:01:00.000", "20MiB")
    assert step_timings_from_run(tmp_path) == ({step.name: 61.0}, {step.name: 20.0})


def test_order_is_by_number(tmp_path):
    for name in ("100-magic-drc", "9-odb-x", "10-odb-y"):
        _stats(tmp_path / name / "s.process_stats.json", "00:00:01.000", "1MiB")
    assert list(step_timings_from_run(tmp_path)[0]) == ["9-odb-x", "10-odb-y",
                                                        "100-magic-drc"]


def test_unreadable_figures_are_absent(tmp_path):
    (tmp_path / "01-x").mkdir()
    (tmp_path / "01-x" / "runtime.txt").write_text("?")
    (tmp_path / "01-x" / "x.process_stats.json").write_text("{")
    assert step_timings_from_run(tmp_path) == ({}, {})
    assert step_timings_from_run(tmp_path / "none") == ({}, {})


def test_figures_of_the_wrong_shape_are_absent(tmp_path):
    f = tmp_path / "x.process_stats.json"
    for text in ("[]", "5", '{"time": "a", "peak_resources": 3}',
                 '{"time": {"runtime": 5}, "peak_resources": {"memory_rss": "1.2.3MiB"}}'):
        f.write_text(text)
        assert parse_process_stats(f) == (None, None), text
    f.write_bytes(b"\xff\xfe")
    assert parse_process_stats(f) == (None, None)
