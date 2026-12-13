"""Native Windows Job Object & WorkingSetSize RSS verification (no Unix resource stub needed)."""

from __future__ import annotations

import sys

from app.services.win_job_governance import WindowsJobObjectGuard, read_process_rss_bytes


def test_native_process_rss_reading_without_unix_resource_stub():
    sample = read_process_rss_bytes()
    assert sample.pid > 0
    assert sample.rss_bytes > 0
    assert sample.rss_mb > 1.0
    if sys.platform == "win32":
        assert sample.source == "win32_working_set"


def test_windows_job_object_open_and_close_cleanly():
    with WindowsJobObjectGuard(memory_limit_mb=4096) as job:
        if sys.platform == "win32":
            assert job._handle is not None
    assert job._handle is None
