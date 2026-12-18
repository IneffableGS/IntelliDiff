from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.s3_client import FakeS3Storage, collect_qingcloud_date_pdfs


def test_partial_hour_without_object_timestamp_cannot_be_scanned_exactly():
    storage = FakeS3Storage()
    storage.put("ppf/new/12/10/09/P001.pdf", b"pdf")
    zone = ZoneInfo("Asia/Shanghai")
    with pytest.raises(ValueError, match="LastModified"):
        collect_qingcloud_date_pdfs(
            storage, "ppf/new/", target_yyyy="2026", target_mm="12", target_dd="10",
            window_start=datetime(2026, 12, 10, 9, 30, tzinfo=zone),
            window_end=datetime(2026, 12, 10, 10, 0, tzinfo=zone),
        )


@pytest.mark.parametrize("layout", ["day", "year_month_hour"])
def test_scan_includes_start_and_excludes_end(layout):
    storage = FakeS3Storage()
    zone = ZoneInfo("Asia/Shanghai")
    for policy, minute in (("P001", 29), ("P002", 30), ("P003", 59)):
        directory = "2026/12/09" if layout == "year_month_hour" else "12/10/09"
        storage.put(f"ppf/new/{directory}/{policy}.pdf", b"pdf", last_modified=datetime(2026, 12, 10, 9, minute, tzinfo=zone))
    directory = "2026/12/10" if layout == "year_month_hour" else "12/10/10"
    storage.put(f"ppf/new/{directory}/P004.pdf", b"pdf", last_modified=datetime(2026, 12, 10, 10, 0, tzinfo=zone))
    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
        storage, "ppf/new/", target_yyyy="2026", target_mm="12", target_dd="10",
        window_start=datetime(2026, 12, 10, 9, 30, tzinfo=zone),
        window_end=datetime(2026, 12, 10, 10, 0, tzinfo=zone), date_layout=layout,
    )
    assert {item.policy_no for item in artifacts} == {"P002", "P003"}


def test_full_day_scan_includes_delayed_uploads_in_historical_date_dir_and_excludes_prior_year():
    """Full-day [00:00, 24:00) scan on a day-layout directory must include files placed in
    12/16/ even if their S3 LastModified is on 12/17 (delayed/next-day sync), while still
    excluding stale files from a previous year (2025-12-16)."""
    storage = FakeS3Storage()
    zone = ZoneInfo("Asia/Shanghai")
    # Same-day upload
    storage.put("ppf/new/12/16/P_SAME_DAY.pdf", b"pdf", last_modified=datetime(2026, 12, 16, 21, 30, tzinfo=zone))
    # Delayed / next-day upload into 12/16/
    storage.put("ppf/new/12/16/P_NEXT_DAY_SYNC.pdf", b"pdf", last_modified=datetime(2026, 12, 17, 10, 15, tzinfo=zone))
    # Explicit yyyy/mm/dd path with delayed upload
    storage.put("ppf/new/2026/12/16/P_EXPLICIT_YMD.pdf", b"pdf", last_modified=datetime(2026, 12, 18, 8, 0, tzinfo=zone))
    # Stale prior-year object in mm/dd path -> must be excluded
    storage.put("ppf/new/12/16/P_LAST_YEAR.pdf", b"pdf", last_modified=datetime(2025, 12, 16, 14, 0, tzinfo=zone))

    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
        storage,
        "ppf/new/",
        target_yyyy="2026",
        target_mm="12",
        target_dd="16",
        window_start=datetime(2026, 12, 16, 0, 0, tzinfo=zone),
        window_end=datetime(2026, 12, 17, 0, 0, tzinfo=zone),
        date_layout="day",
    )
    assert {item.policy_no for item in artifacts} == {
        "P_SAME_DAY",
        "P_NEXT_DAY_SYNC",
        "P_EXPLICIT_YMD",
    }


def test_full_day_scan_handles_year_end_rollover_delayed_upload():
    storage = FakeS3Storage()
    zone = ZoneInfo("Asia/Shanghai")
    storage.put("ppf/new/12/31/P_NYE_DELAYED.pdf", b"pdf", last_modified=datetime(2027, 1, 1, 0, 30, tzinfo=zone))
    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
        storage,
        "ppf/new/",
        target_yyyy="2026",
        target_mm="12",
        target_dd="31",
        window_start=datetime(2026, 12, 31, 0, 0, tzinfo=zone),
        window_end=datetime(2027, 1, 1, 0, 0, tzinfo=zone),
        date_layout="day",
    )
    assert {item.policy_no for item in artifacts} == {"P_NYE_DELAYED"}
