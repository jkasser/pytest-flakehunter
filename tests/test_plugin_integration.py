"""End-to-end tests driving the plugin through a real (in-process) pytest run.

Each test writes a tiny test module, runs it under --fh, and inspects the
generated HTML report. A module-level counter makes "flakiness" deterministic:
flakehunter re-runs the same item back-to-back in one process, so the counter
advances across attempts.
"""
import pytest


def test_detects_flaky_test_and_writes_report(pytester):
    pytester.makepyfile(
        test_sample="""
        _state = {"n": 0}

        def test_flaky():
            _state["n"] += 1
            assert _state["n"] % 2 == 1   # pass, fail, pass, fail...
        """
    )
    report = pytester.path / "fh.html"
    result = pytester.runpytest(
        "--fh", "--fh-runs=4", "--fh-no-history", f"--fh-report={report}"
    )

    # Only the first attempt is logged, so pytest counts the test once (no 4x
    # inflation). Attempt 1 passes here.
    result.assert_outcomes(passed=1)

    assert report.exists()
    text = report.read_text(encoding="utf-8")
    assert "test_flaky" in text
    assert "95% CI" in text          # confidence framing is present
    assert "n=4" in text


def test_stable_test_is_marked_stable(pytester):
    pytester.makepyfile(test_stable="def test_ok(): assert True")
    report = pytester.path / "fh.html"
    result = pytester.runpytest(
        "--fh", "--fh-runs=3", "--fh-no-history", f"--fh-report={report}"
    )
    result.assert_outcomes(passed=1)

    text = report.read_text(encoding="utf-8")
    assert "test_ok" in text
    assert "is-stable" in text        # stable card class rendered


def test_fail_fast_stops_early_and_flags_record(pytester):
    pytester.makepyfile(
        test_ff="""
        _state = {"n": 0}

        def test_flaky():
            _state["n"] += 1
            assert _state["n"] == 1     # pass once, fail thereafter
        """
    )
    report = pytester.path / "fh.html"
    pytester.runpytest(
        "--fh", "--fh-runs=10", "--fh-fail-fast",
        "--fh-no-history", f"--fh-report={report}",
    )

    text = report.read_text(encoding="utf-8")
    # Confirmed flaky after pass+fail, so it stops well before 10 runs and the
    # misleading point-rate is replaced by a FLAKY badge.
    assert "FLAKY" in text
    assert "early stop" in text
    assert "in 3 runs" in text        # 1 pass + 1 fail + 1 confirming run


def test_min_flake_rate_filters_cards_but_not_summary(pytester):
    pytester.makepyfile(
        test_mix="""
        _state = {"n": 0}

        def test_flaky():
            _state["n"] += 1
            assert _state["n"] % 2 == 1   # 50% flaky over 4 runs

        def test_stable():
            assert True
        """
    )
    report = pytester.path / "fh.html"
    pytester.runpytest(
        "--fh", "--fh-runs=4", "--fh-min-flake-rate=0.5",
        "--fh-no-history", f"--fh-report={report}",
    )

    text = report.read_text(encoding="utf-8")
    assert "test_flaky" in text
    assert "test_stable" not in text                 # below threshold → no card
    assert "Showing 1 of 2 tests" in text            # summary denominator stays 2


def test_xdist_workers_share_one_run_id(pytester):
    """Regression: all xdist workers in a session must write the same run_id,
    so per-session history correlates instead of fragmenting per worker."""
    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_a="def test_a(): assert True",
        test_b="def test_b(): assert True",
    )
    hist = pytester.path / "hist"
    result = pytester.runpytest_subprocess(
        "-n", "2", "--fh", "--fh-runs=2",
        f"--fh-history-dir={hist}",
        f"--fh-report={pytester.path / 'r.html'}",
    )
    result.assert_outcomes(passed=2)

    csvs = list(hist.glob("*.csv"))
    assert len(csvs) == 2                             # one file per test
    run_ids = {c.read_text(encoding="utf-8").splitlines()[1].split(",")[0] for c in csvs}
    assert len(run_ids) == 1                          # same session → one run_id