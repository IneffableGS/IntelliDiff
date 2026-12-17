from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.records import VerificationRecordRow
from app.services.ignore_rules import summarize_unexempted_diff_counts
from app.services.records import _iso, _resolved_verify_engine

_CST = timezone(timedelta(hours=8))
_NON_BLOCKING_CHECK_STATUSES = {
    "MATCH",
    "OLD_MATCH_XML_ONLY",
    "NEW_MATCH_XML_ONLY",
    "XML_ONLY",
}
_CORE_BLOCKERS = {"ContNo", "AppntName", "AppntIDNo", "InsuredName", "InsuredIDNo", "Amnt"}
_COMPLETED_JOB_STATUSES = {"COMPLETED", "SUCCESS", "COMPLETED_WITH_ERRORS", "PARTIAL"}
_INTERRUPTED_JOB_STATUSES = {"INTERRUPTED"}
_CANCELLED_JOB_STATUSES = {"CANCELLED"}
_RUNNING_JOB_STATUSES = {"PENDING", "RUNNING", "CANCELLING"}


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _pct(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 1)


def _effective_record_counts(row: VerificationRecordRow) -> dict[str, int]:
    stats = row.stats if isinstance(row.stats, dict) else {}
    fallback = summarize_unexempted_diff_counts(
        row.checks_snapshot if isinstance(row.checks_snapshot, list) else [],
        row.compare_diffs_snapshot if isinstance(row.compare_diffs_snapshot, list) else [],
    )
    blocker = max(int(stats.get("blockerCount") or 0), fallback["blockerCount"])
    major = max(int(stats.get("majorCount") or 0), fallback["majorCount"])
    minor = max(int(stats.get("minorCount") or 0), fallback["minorCount"])
    diff_count = max(int(stats.get("diffCount") or 0), fallback["diffCount"], blocker + major + minor)
    return {
        "blocker": blocker,
        "major": major,
        "minor": minor,
        "diffCount": diff_count,
    }


def classify_record_severity_tier(
    verdict: str,
    *,
    blocker_count: int,
    major_count: int,
    minor_count: int,
) -> str:
    """Classify a verification record into a mutually exclusive severity tier:
    PASS | BLOCKER | MAJOR | MINOR.
    """
    if verdict == "PASS":
        return "PASS"
    if blocker_count > 0 or (major_count == 0 and minor_count == 0 and verdict == "FAIL"):
        return "BLOCKER"
    if major_count > 0:
        return "MAJOR"
    return "MINOR"


def _extract_record_defects(row: VerificationRecordRow) -> list[tuple[str, str, str]]:
    """Return deduplicated (field_key, field_label, severity) tuples for one record."""
    seen: dict[str, tuple[str, str, str]] = {}
    severity_rank = {"blocker": 3, "major": 2, "minor": 1}

    def _record_hit(fkey: str, flabel: str, sev: str) -> None:
        label = (flabel or fkey).strip()
        key = (fkey or label).strip()
        if not label:
            return
        prev = seen.get(label)
        if prev is None or severity_rank.get(sev, 1) > severity_rank.get(prev[2], 1):
            seen[label] = (key, label, sev)

    checks = row.checks_snapshot if isinstance(row.checks_snapshot, list) else []
    for chk in checks:
        if not isinstance(chk, dict) or bool(chk.get("exempted")):
            continue
        status = str(chk.get("status") or "")
        if status in _NON_BLOCKING_CHECK_STATUSES:
            continue
        fkey = str(chk.get("fieldKey") or "").strip()
        flabel = str(chk.get("fieldLabel") or fkey).strip()
        sev = "blocker" if fkey in _CORE_BLOCKERS else "major"
        _record_hit(fkey, flabel, sev)

    diffs = row.compare_diffs_snapshot if isinstance(row.compare_diffs_snapshot, list) else []
    for diff in diffs:
        if not isinstance(diff, dict) or bool(diff.get("exempted")):
            continue
        fkey = str(diff.get("fieldKey") or diff.get("diffType") or "").strip()
        flabel = str(diff.get("fieldLabel") or fkey or diff.get("diffType") or "").strip()
        risk = str(diff.get("risk") or "low").lower()
        sev = "blocker" if (risk == "high" or fkey in _CORE_BLOCKERS) else ("major" if risk == "medium" else "minor")
        _record_hit(fkey, flabel, sev)

    return list(seen.values())


def _summarize_track(
    records: list[tuple[VerificationRecordRow, dict[str, int], str]],
    *,
    include_extras: bool,
) -> dict[str, Any]:
    total = len(records)
    pass_count = 0
    blocker_count = 0
    major_count = 0
    minor_count = 0
    pending_retest = 0
    blocker_items = 0
    major_items = 0
    minor_items = 0
    ai_final_count = 0
    rule_fallback_count = 0
    local_ocr_count = 0

    for row, counts, tier in records:
        if row.verdict == "PENDING_RETEST":
            pending_retest += 1
        if tier == "PASS":
            pass_count += 1
        elif tier == "BLOCKER":
            blocker_count += 1
        elif tier == "MAJOR":
            major_count += 1
        else:
            minor_count += 1

        blocker_items += counts["blocker"]
        major_items += counts["major"]
        minor_items += counts["minor"]

        engine = _resolved_verify_engine(row)
        if engine == "ai_final":
            ai_final_count += 1
        elif engine == "local_ocr_preview":
            local_ocr_count += 1
        else:
            rule_fallback_count += 1

    pass_rate = _pct(pass_count, total)
    summary: dict[str, Any] = {
        "totalCount": total,
        "total_count": total,
        "passCount": pass_count,
        "pass_count": pass_count,
        "passRate": pass_rate,
        "pass_rate": pass_rate,
        "blockerCount": blocker_count,
        "blocker_count": blocker_count,
        "majorCount": major_count,
        "major_count": major_count,
        "minorCount": minor_count,
        "minor_count": minor_count,
        "pendingRetestCount": pending_retest,
        "pending_retest_count": pending_retest,
        "defectItems": {
            "blocker": blocker_items,
            "major": major_items,
            "minor": minor_items,
        },
    }

    if include_extras:
        ai_rate = _pct(ai_final_count, total)
        rule_rate = _pct(rule_fallback_count, total)
        ocr_rate = _pct(local_ocr_count, total)
        engine_breakdown = {
            "aiFinalCount": ai_final_count,
            "ai_final_count": ai_final_count,
            "aiFinalRate": ai_rate,
            "ai_final_rate": ai_rate,
            "ruleFallbackCount": rule_fallback_count,
            "rule_fallback_count": rule_fallback_count,
            "ruleFallbackRate": rule_rate,
            "rule_fallback_rate": rule_rate,
            "localOcrCount": local_ocr_count,
            "local_ocr_count": local_ocr_count,
            "localOcrRate": ocr_rate,
            "local_ocr_rate": ocr_rate,
        }
        recent_sorted = sorted(
            records,
            key=lambda item: (_as_utc(item[0].created_at), item[0].id),
            reverse=True,
        )[:5]
        recent_records = [
            {
                "id": r.id,
                "policyNo": r.policy_no,
                "productName": r.product_name,
                "applicantName": r.applicant_name,
                "verdict": r.verdict,
                "severityTier": tier,
                "verifyEngine": _resolved_verify_engine(r),
                "roundNo": int(getattr(r, "round_no", None) or 1),
                "createdAt": _iso(r.created_at),
                "diffCount": c["diffCount"],
                "blockerCount": c["blocker"],
                "majorCount": c["major"],
                "minorCount": c["minor"],
            }
            for r, c, tier in recent_sorted
        ]
        summary["engineBreakdown"] = engine_breakdown
        summary["engine_breakdown"] = engine_breakdown
        summary["recentRecords"] = recent_records
        summary["recent_records"] = recent_records

    return summary


def build_analytics_overview(
    session: Session,
    *,
    days: int | None = None,
    dedup_by_contract: bool = True,
) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = (now_utc - timedelta(days=int(days))) if (days is not None and days > 0) else None

    all_active_rows = list(
        session.scalars(
            select(VerificationRecordRow)
            .where(VerificationRecordRow.deleted_at.is_(None))
            .options(defer(VerificationRecordRow.v31_contract_json))
        ).all()
    )

    if cutoff_utc is not None:
        window_rows = [r for r in all_active_rows if _as_utc(r.created_at) >= cutoff_utc]
    else:
        window_rows = all_active_rows

    window_rows.sort(
        key=lambda r: (
            int(getattr(r, "round_no", None) or 1),
            _as_utc(r.created_at),
            r.id,
        ),
        reverse=True,
    )

    if dedup_by_contract:
        dedup_map: dict[tuple[str, str], VerificationRecordRow] = {}
        for row in window_rows:
            doc_type = (getattr(row, "document_type", None) or "policy_contract").strip() or "policy_contract"
            doc_key = (getattr(row, "document_key", None) or row.policy_no or row.id).strip()
            key = (doc_type, doc_key)
            if key not in dedup_map:
                dedup_map[key] = row
        scoped_rows = list(dedup_map.values())
    else:
        scoped_rows = window_rows

    enriched: list[tuple[VerificationRecordRow, dict[str, int], str]] = []
    for row in scoped_rows:
        counts = _effective_record_counts(row)
        tier = classify_record_severity_tier(
            row.verdict,
            blocker_count=counts["blocker"],
            major_count=counts["major"],
            minor_count=counts["minor"],
        )
        enriched.append((row, counts, tier))

    manual_records = [item for item in enriched if (getattr(item[0], "source", None) or "MANUAL") != "BATCH_S3"]
    batch_records = [item for item in enriched if (getattr(item[0], "source", None) or "MANUAL") == "BATCH_S3"]

    overall = _summarize_track(enriched, include_extras=False)
    manual_summary = _summarize_track(manual_records, include_extras=True)
    batch_summary_track = _summarize_track(batch_records, include_extras=True)

    # Top 8 defect fields
    defect_stats: dict[str, dict[str, Any]] = {}
    severity_rank = {"blocker": 3, "major": 2, "minor": 1}
    for row, _, _ in enriched:
        is_batch = (getattr(row, "source", None) or "MANUAL") == "BATCH_S3"
        for fkey, flabel, sev in _extract_record_defects(row):
            bucket = defect_stats.get(flabel)
            if bucket is None:
                bucket = {
                    "fieldKey": fkey,
                    "field_key": fkey,
                    "fieldLabel": flabel,
                    "field_label": flabel,
                    "totalCount": 0,
                    "total_count": 0,
                    "manualCount": 0,
                    "manual_count": 0,
                    "batchCount": 0,
                    "batch_count": 0,
                    "severity": sev,
                }
                defect_stats[flabel] = bucket
            bucket["totalCount"] += 1
            bucket["total_count"] += 1
            if is_batch:
                bucket["batchCount"] += 1
                bucket["batch_count"] += 1
            else:
                bucket["manualCount"] += 1
                bucket["manual_count"] += 1
            if severity_rank.get(sev, 1) > severity_rank.get(bucket["severity"], 1):
                bucket["severity"] = sev

    top_defect_fields = sorted(
        defect_stats.values(),
        key=lambda b: (-b["totalCount"], -b["manualCount"], -b["batchCount"], b["fieldLabel"]),
    )[:8]

    # Daily trends (grouped by Asia/Shanghai YYYY-MM-DD)
    daily_buckets: dict[str, dict[str, int]] = {}
    for row, _, tier in enriched:
        day_str = _as_utc(row.created_at).astimezone(_CST).strftime("%Y-%m-%d")
        day_bucket = daily_buckets.get(day_str)
        if day_bucket is None:
            day_bucket = {
                "manualTotal": 0,
                "manualPass": 0,
                "batchTotal": 0,
                "batchPass": 0,
                "newBlockerCount": 0,
            }
            daily_buckets[day_str] = day_bucket
        is_batch = (getattr(row, "source", None) or "MANUAL") == "BATCH_S3"
        if is_batch:
            day_bucket["batchTotal"] += 1
            if tier == "PASS":
                day_bucket["batchPass"] += 1
        else:
            day_bucket["manualTotal"] += 1
            if tier == "PASS":
                day_bucket["manualPass"] += 1
        if tier == "BLOCKER":
            day_bucket["newBlockerCount"] += 1

    trends: list[dict[str, Any]] = []
    for date_key in sorted(daily_buckets.keys()):
        b = daily_buckets[date_key]
        m_rate = _pct(b["manualPass"], b["manualTotal"])
        bt_rate = _pct(b["batchPass"], b["batchTotal"])
        trends.append(
            {
                "date": date_key,
                "manualTotal": b["manualTotal"],
                "manual_total": b["manualTotal"],
                "manualPass": b["manualPass"],
                "manual_pass": b["manualPass"],
                "manualPassRate": m_rate,
                "manual_pass_rate": m_rate,
                "batchTotal": b["batchTotal"],
                "batch_total": b["batchTotal"],
                "batchPass": b["batchPass"],
                "batch_pass": b["batchPass"],
                "batchPassRate": bt_rate,
                "batch_pass_rate": bt_rate,
                "newBlockerCount": b["newBlockerCount"],
                "new_blocker_count": b["newBlockerCount"],
            }
        )

    # Batch jobs & items summary
    all_jobs = list(session.scalars(select(BatchJobRow)).all())
    all_items = list(session.scalars(select(BatchJobItemRow)).all())
    if cutoff_utc is not None:
        scoped_jobs = [j for j in all_jobs if _as_utc(j.created_at) >= cutoff_utc]
        scoped_job_ids = {j.id for j in scoped_jobs}
        scoped_items = [
            it for it in all_items if it.job_id in scoped_job_ids or _as_utc(it.created_at) >= cutoff_utc
        ]
    else:
        scoped_jobs = all_jobs
        scoped_items = all_items

    total_jobs = len(scoped_jobs)
    completed_jobs = sum(1 for j in scoped_jobs if (j.status or "") in _COMPLETED_JOB_STATUSES)
    interrupted_jobs = sum(1 for j in scoped_jobs if (j.status or "") in _INTERRUPTED_JOB_STATUSES)
    cancelled_jobs = sum(1 for j in scoped_jobs if (j.status or "") in _CANCELLED_JOB_STATUSES)
    failed_jobs = sum(1 for j in scoped_jobs if (j.status or "") == "FAILED")
    running_jobs = sum(1 for j in scoped_jobs if (j.status or "") in _RUNNING_JOB_STATUSES)

    paired_success_items = sum(1 for it in scoped_items if (it.status or "") == "SUCCESS")
    skipped_unpaired_items = sum(1 for it in scoped_items if (it.status or "") == "SKIPPED")
    waiting_pair_items = sum(
        1
        for it in scoped_items
        if (it.status or "") == "SKIPPED" and (getattr(it, "pairing_state", "") or "") == "WAITING_PAIR"
    )
    repaired_items = sum(
        1 for it in scoped_items if (getattr(it, "pairing_state", "") or "") == "REPAIRED"
    )
    failed_items = sum(1 for it in scoped_items if (it.status or "") == "FAILED")

    batch_summary = {
        "totalJobs": total_jobs,
        "total_jobs": total_jobs,
        "completedJobs": completed_jobs,
        "completed_jobs": completed_jobs,
        "interruptedJobs": interrupted_jobs,
        "interrupted_jobs": interrupted_jobs,
        "cancelledJobs": cancelled_jobs,
        "cancelled_jobs": cancelled_jobs,
        "failedJobs": failed_jobs,
        "failed_jobs": failed_jobs,
        "runningJobs": running_jobs,
        "running_jobs": running_jobs,
        "pairedSuccessItems": paired_success_items,
        "paired_success_items": paired_success_items,
        "skippedUnpairedItems": skipped_unpaired_items,
        "skipped_unpaired_items": skipped_unpaired_items,
        "waitingPairItems": waiting_pair_items,
        "waiting_pair_items": waiting_pair_items,
        "repairedItems": repaired_items,
        "repaired_items": repaired_items,
        "failedItems": failed_items,
        "failed_items": failed_items,
    }

    return {
        "filters": {
            "days": days,
            "dedupByContract": dedup_by_contract,
            "dedup_by_contract": dedup_by_contract,
            "generatedAt": _iso(now_utc),
        },
        "overall": overall,
        "by_source": {
            "manual": manual_summary,
            "batch": batch_summary_track,
        },
        "top_defect_fields": top_defect_fields,
        "trends": trends,
        "batch_summary": batch_summary,
    }
