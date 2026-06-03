"""Unit tests for the pure helpers — no pytest sub-process needed."""
from pytest_flakehunter.plugin import (
    short_path,
    extract_error,
    extract_frames,
    failure_fingerprint,
)
from pytest_flakehunter.reporter import wilson_interval, _nice_ticks
from pytest_flakehunter.history import _nodeid_to_filename, summarize_history


def test_short_path_keeps_last_two_segments():
    assert short_path("/a/b/c/d.py") == "c/d.py"
    assert short_path("d.py") == "d.py"
    assert short_path("a\\b\\c.py") == "b/c.py"  # windows separators normalized


def test_extract_helpers_tolerate_empty_longrepr():
    assert extract_error(None) == ("", "")
    assert extract_frames(None) == []
    assert failure_fingerprint(None) is None


def test_wilson_interval_is_wide_at_small_n_and_tightens():
    assert wilson_interval(0, 0) == (0.0, 0.0)

    lo, hi = wilson_interval(2, 10)          # 20% point estimate
    assert 0.0 <= lo < 0.2 < hi <= 1.0       # but a wide interval

    lo10, hi10 = wilson_interval(10, 10)     # 100% observed
    assert lo10 > 0.6 and hi10 <= 1.0        # lower bound well below 100%

    # more data → tighter interval for the same proportion
    w_small = hi - lo
    lo_big, hi_big = wilson_interval(200, 1000)
    assert (hi_big - lo_big) < w_small


def test_nice_ticks_span_the_range():
    ticks = _nice_ticks(0, 10, 4)
    assert ticks[0] <= 0 and ticks[-1] >= 10
    assert _nice_ticks(5, 5, 4) == [5]       # degenerate range


def test_nodeid_to_filename_is_safe_and_bounded():
    fn = _nodeid_to_filename("tests/test_x.py::test_a")
    assert "::" not in fn and "/" not in fn and "\\" not in fn

    long_id = "tests/test_x.py::" + "a" * 300
    assert len(_nodeid_to_filename(long_id)) < 200


def test_summarize_history_excludes_early_terminated_runs_from_rate():
    def row(run_id, ts, outcome, early):
        return {
            "run_id": run_id,
            "timestamp_utc": ts,
            "outcome": outcome,
            "hostname": "host-a",
            "early_terminated": early,
            "total_duration_s": "0.10",
        }

    rows = [
        # full run r1: 1 fail / 4  → rate 25%
        row("r1", "2026-01-01T00:00:00", "failed", "false"),
        row("r1", "2026-01-01T00:00:00", "passed", "false"),
        row("r1", "2026-01-01T00:00:00", "passed", "false"),
        row("r1", "2026-01-01T00:00:00", "passed", "false"),
        # early-terminated run r2: 1 fail / 2 (biased high) → must be excluded
        row("r2", "2026-01-02T00:00:00", "failed", "true"),
        row("r2", "2026-01-02T00:00:00", "passed", "true"),
    ]

    s = summarize_history(rows)
    assert s["total_attempts"] == 6                       # all rows counted for display
    assert s["early_terminated_attempts"] == 2
    assert abs(s["overall_flake_rate"] - 0.25) < 1e-9     # rate ignores r2
    assert [r["run_id"] for r in s["run_flake_rates"]] == ["r1"]  # trend ignores r2