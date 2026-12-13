"""Engine v3.1 large-evidence externalized storage, SHA-256 verification & bounded pagination (ADR-04 / Track E0).

Guarantees:
- Never silently truncates `differenceEvents`, `rawEvidences`, or `evidenceRelations`.
- When payload size exceeds inline threshold, externalizes gzip-compressed JSON
  under a controlled storage directory with stable reference, byte size, and SHA-256.
- Verifies SHA-256 on read (Fail-Closed on missing or corrupted evidence bundle).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

DEFAULT_INLINE_THRESHOLD_BYTES = 128 * 1024  # 128 KB
DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 500
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class EvidenceIntegrityError(RuntimeError):
    """Raised when an externalized evidence bundle is missing or fails SHA-256 verification."""


def _safe_id(raw: str) -> str:
    cleaned = str(raw or "").strip()
    if not cleaned or not _SAFE_ID_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"非法证据归属标识：{raw!r}")
    return cleaned


def evidence_bundle_root(base_dir: Path) -> Path:
    root = (Path(base_dir).resolve() / "_evidence_bundles").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def store_evidence_bundle(
    base_dir: Path,
    *,
    owner_id: str,
    kind: str,
    items: list[Any],
) -> dict[str, Any]:
    """Compress and atomically persist an evidence bundle, returning a verifiable SHA-256 descriptor."""
    safe_owner = _safe_id(owner_id)
    safe_kind = _safe_id(kind)
    root = evidence_bundle_root(base_dir)
    target = (root / f"{safe_owner}__{safe_kind}.json.gz").resolve()
    if not target.is_relative_to(root):
        raise EvidenceIntegrityError("证据外置路径越界")

    raw_json = json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = gzip.compress(raw_json, compresslevel=6)
    sha256_hex = hashlib.sha256(compressed).hexdigest()
    tmp_path = target.with_suffix(".gz.tmp")
    tmp_path.write_bytes(compressed)
    os.replace(tmp_path, target)

    return {
        "externalized": True,
        "kind": safe_kind,
        "ref": target.name,
        "sha256": sha256_hex,
        "compressedBytes": len(compressed),
        "rawBytes": len(raw_json),
        "itemCount": len(items),
        "encoding": "gzip+json+utf-8",
    }


def load_and_verify_evidence_bundle(base_dir: Path, descriptor: dict[str, Any]) -> list[Any]:
    """Load an externalized gzip JSON bundle and verify its SHA-256 digest before returning."""
    if not isinstance(descriptor, dict) or not descriptor.get("ref") or not descriptor.get("sha256"):
        raise EvidenceIntegrityError("证据外置描述符不完整")
    ref = str(descriptor["ref"]).strip()
    if "/" in ref or "\\" in ref or ".." in ref:
        raise EvidenceIntegrityError(f"非法证据引用文件名：{ref!r}")
    root = evidence_bundle_root(base_dir)
    target = (root / ref).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise EvidenceIntegrityError(f"外置证据文件不存在：{ref}")

    compressed = target.read_bytes()
    actual_sha = hashlib.sha256(compressed).hexdigest()
    expected_sha = str(descriptor["sha256"]).strip().lower()
    if actual_sha != expected_sha:
        raise EvidenceIntegrityError(
            f"外置证据 SHA-256 校验失败（预期 {expected_sha[:16]}，实际 {actual_sha[:16]}）"
        )
    raw = gzip.decompress(compressed)
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, list):
        raise EvidenceIntegrityError("外置证据反序列化格式异常")
    return parsed


def paginate_evidence_items(
    items: list[dict[str, Any]],
    *,
    offset: int = 0,
    limit: int = DEFAULT_PAGE_LIMIT,
    event_id: str | None = None,
    max_response_bytes: int = 512 * 1024,
) -> dict[str, Any]:
    """Return bounded slice with explicit truncation flags — never silently drops entries."""
    filtered = items
    if event_id and event_id.strip():
        needle = event_id.strip()
        filtered = [
            it
            for it in items
            if isinstance(it, dict)
            and (
                str(it.get("eventId") or "") == needle
                or needle in (it.get("eventIds") or [])
                or str(it.get("sourceEventId") or "") == needle
                or str(it.get("targetEventId") or "") == needle
            )
        ]

    total = len(filtered)
    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(MAX_PAGE_LIMIT, int(limit)))
    page_slice = filtered[safe_offset : safe_offset + safe_limit]

    # Byte-budget guard with explicit truncation flag
    out_items: list[dict[str, Any]] = []
    acc_bytes = 2
    byte_truncated = False
    for entry in page_slice:
        encoded_len = len(json.dumps(entry, ensure_ascii=False).encode("utf-8")) + 1
        if out_items and acc_bytes + encoded_len > max_response_bytes:
            byte_truncated = True
            break
        out_items.append(entry)
        acc_bytes += encoded_len

    truncated = (safe_offset + len(out_items) < total) or byte_truncated
    return {
        "items": out_items,
        "totalCount": total,
        "returnedCount": len(out_items),
        "offset": safe_offset,
        "limit": safe_limit,
        "truncated": truncated,
        "byteLimitTruncated": byte_truncated,
    }


def extract_v31_contract_payload(
    task_result: dict[str, Any] | None,
    *,
    owner_id: str,
    storage_base_dir: Path | None = None,
    inline_threshold_bytes: int = DEFAULT_INLINE_THRESHOLD_BYTES,
) -> dict[str, Any]:
    """Build the canonical ADR-04 3-layer Engine v3.1 contract payload for API/report/archive."""
    from app.services.engine_version import build_contract_metadata, resolve_build_identity

    res = task_result if isinstance(task_result, dict) else {}
    summary = res.get("summary") if isinstance(res.get("summary"), dict) else {}
    cov_comp = summary.get("coverageCompleteness") if isinstance(summary.get("coverageCompleteness"), dict) else None
    diff_events = list(res.get("differenceEvents") or []) if isinstance(res.get("differenceEvents"), list) else []
    diff_cards = list(res.get("diffCards") or []) if isinstance(res.get("diffCards"), list) else []
    layout_health = res.get("layoutHealth") if isinstance(res.get("layoutHealth"), dict) else None
    unresolved_conflicts = (
        list(res.get("unresolvedConflicts") or [])
        if isinstance(res.get("unresolvedConflicts"), list)
        else []
    )
    raw_evidences = list(res.get("rawEvidences") or []) if isinstance(res.get("rawEvidences"), list) else []
    evidence_relations = (
        list(res.get("evidenceRelations") or [])
        if isinstance(res.get("evidenceRelations"), list)
        else []
    )

    raw_ref: dict[str, Any] | None = None
    rel_ref: dict[str, Any] | None = None
    raw_inline: list[Any] | None = raw_evidences
    rel_inline: list[Any] | None = evidence_relations

    if storage_base_dir is not None:
        raw_bytes = len(json.dumps(raw_evidences, ensure_ascii=False).encode("utf-8"))
        if raw_bytes > inline_threshold_bytes and raw_evidences:
            raw_ref = store_evidence_bundle(storage_base_dir, owner_id=owner_id, kind="raw_evidences", items=raw_evidences)
            raw_inline = None
        rel_bytes = len(json.dumps(evidence_relations, ensure_ascii=False).encode("utf-8"))
        if rel_bytes > inline_threshold_bytes and evidence_relations:
            rel_ref = store_evidence_bundle(storage_base_dir, owner_id=owner_id, kind="evidence_relations", items=evidence_relations)
            rel_inline = None

    build_id = resolve_build_identity()
    contract_meta = build_contract_metadata(summary)
    return {
        # Layer 1: 7 core business fields
        "differenceEvents": diff_events,
        "diffCards": diff_cards,
        "coverageCompleteness": cov_comp,
        "layoutHealth": layout_health,
        "unresolvedConflicts": unresolved_conflicts,
        "evidenceRelations": rel_inline,
        "evidenceRelationsCount": len(evidence_relations),
        "evidenceRelationsRef": rel_ref,
        "rawEvidences": raw_inline,
        "rawEvidencesCount": len(raw_evidences),
        "rawEvidencesRef": raw_ref,
        # Layer 2: contract metadata
        "coverageContractVersion": contract_meta["coverageContractVersion"],
        "irSchemaVersion": contract_meta["irSchemaVersion"],
        # Layer 3: real engine build identity
        "engineVersion": build_id["engineVersion"],
        "buildIdentity": build_id,
    }
