"""Benchmarks against the performance targets; run with ``uv run pytest benchmarks``.

They are kept out of the ordinary test run because they take minutes. Every crystal is
grown, not read from a cache: the benchmarks get an empty cache of their own. The
environment variable NATURANS_BENCHMARK_FACTOR scales every target, for slower machines
such as shared CI runners, where the point is to catch large regressions.
"""

import os
import platform
import tempfile

import pytest

TIMINGS: list[tuple[str, float, float, str]] = []


def pytest_configure(config):
    os.environ["NATURANS_CACHE_DIR"] = tempfile.mkdtemp(prefix="naturans-benchmark-")


@pytest.fixture
def timing():
    """Record a measurement for the summary: timing(label, seconds, target, note)."""

    def record(label: str, seconds: float, target: float, note: str = "") -> None:
        factor = float(os.environ.get("NATURANS_BENCHMARK_FACTOR", "1"))
        TIMINGS.append((label, seconds, target * factor, note))
        assert seconds <= target * factor, f"{label}: {seconds:.1f} s, target {target * factor:g} s"

    return record


def pytest_terminal_summary(terminalreporter):
    if not TIMINGS:
        return
    terminalreporter.section("timings")
    terminalreporter.write_line(
        f"{platform.processor()}, {os.cpu_count()} logical processors, "
        f"Python {platform.python_version()}, {platform.system()}"
    )
    for label, seconds, target, note in TIMINGS:
        verdict = "ok" if seconds <= target else "missed"
        terminalreporter.write_line(
            f"  {label:40s} {seconds:7.1f} s   target {target:5.0f} s   {verdict:6s}  {note}"
        )
