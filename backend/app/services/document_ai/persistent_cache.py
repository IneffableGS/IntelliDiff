"""Two-Tier Content-Addressed Evidence Cache: L1 In-Memory LRU + L2 Persistent SQLite WAL (P0-4).

Strict invariants:
- Zero external infrastructure required (uses Python stdlib `sqlite3` WAL alongside MySQL/SQLite app DB).
- Cache key binds: exact input bytes SHA-256, provider, profile, model_version, contract_fingerprint,
  request_type, semantic_params_hash, preprocessing_version, render_policy_version, normalizer_version,
  and explicit isolation namespace.
- Stores ONLY coordinate- and page-neutral parsed model evidence (never raw PDF/image bytes, never
  task_id/operator/permission metadata). Rebinds target page/task/side/ROI coordinates on hit.
- NEVER caches failed, timed-out, truncated, partial, or schema-invalid outputs.
- NEVER matches by perceptual hash, visual similarity, fuzzy text, or filename.
- Verifies SHA-256 payload integrity on every read; corrupted entries or DB safely degrade to miss.
- Enforces TTL, entry count cap, disk byte quota, LRU eviction, version invalidation & 0700/0600 perms.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.services.document_ai.protocol import PageParseEvidence, TableBlock, TextBlock

logger = logging.getLogger(__name__)

NORMALIZER_PROTOCOL_VERSION = "norm-v3"


@dataclass(frozen=True)
class EvidenceCacheKey:
    input_sha256: str
    provider: str
    profile: str
    model_version: str
    contract_fingerprint: str
    request_type: str  # full_page | roi | table_region | single_line | expanded_context
    semantic_params_hash: str
    preprocessing_version: str
    render_policy_version: str
    normalizer_version: str = NORMALIZER_PROTOCOL_VERSION
    namespace: str = "default"

    def canonical_dict(self) -> dict[str, str]:
        return {
            "inputSha256": self.input_sha256.strip().lower(),
            "provider": self.provider.strip().lower(),
            "profile": self.profile.strip().lower(),
            "modelVersion": self.model_version.strip(),
            "contractFingerprint": self.contract_fingerprint.strip(),
            "requestType": self.request_type.strip().lower(),
            "semanticParamsHash": self.semantic_params_hash.strip(),
            "preprocessingVersion": self.preprocessing_version.strip(),
            "renderPolicyVersion": self.render_policy_version.strip(),
            "normalizerVersion": self.normalizer_version.strip(),
            "namespace": self.namespace.strip().lower() or "default",
        }

    @property
    def digest(self) -> str:
        raw = json.dumps(self.canonical_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


def _serialize_neutral_pages(pages: list[PageParseEvidence]) -> list[dict[str, Any]]:
    """Convert PageParseEvidence list to page-neutral, task-neutral dicts for safe cross-task storage."""
    out: list[dict[str, Any]] = []
    for pg in pages:
        out.append(
            {
                "pageNo": 0,  # Explicitly neutral! Rebound on cache hit.
                "textBlocks": [
                    {
                        "text": b.text,
                        "pageNo": 0,
                        "bbox": list(b.bbox) if b.bbox is not None else None,
                        "polygon": [list(pt) for pt in b.polygon] if b.polygon is not None else None,
                        "confidence": b.confidence,
                        "blockType": b.block_type,
                        "readingOrder": b.reading_order,
                        "source": b.source,
                    }
                    for b in pg.text_blocks
                ],
                "tables": [
                    {
                        "pageNo": 0,
                        "html": t.html,
                        "markdown": t.markdown,
                        "rows": [list(r) for r in t.rows],
                        "bbox": list(t.bbox) if t.bbox is not None else None,
                        "confidence": t.confidence,
                        "source": t.source,
                    }
                    for t in pg.tables
                ],
                "markdown": pg.markdown,
                "rawText": pg.raw_text,
                "avgConfidence": pg.avg_confidence,
                "layoutElements": [dict(el) for el in pg.layout_elements if isinstance(el, dict)],
            }
        )
    return out


def _deserialize_and_rebind_pages(
    raw_pages: list[dict[str, Any]],
    *,
    target_page_no: int,
) -> list[PageParseEvidence]:
    """Rehydrate neutral cached evidence and bind to the current caller's `target_page_no`."""
    rebound: list[PageParseEvidence] = []
    for idx, pg in enumerate(raw_pages):
        pno = int(target_page_no) + idx
        tblocks = [
            TextBlock(
                text=str(b.get("text") or ""),
                page_no=pno,
                bbox=list(b["bbox"]) if isinstance(b.get("bbox"), list) else None,
                polygon=[list(pt) for pt in b["polygon"]] if isinstance(b.get("polygon"), list) else None,
                confidence=float(b["confidence"]) if b.get("confidence") is not None else None,
                block_type=str(b.get("blockType") or "text"),
                reading_order=int(b["readingOrder"]) if b.get("readingOrder") is not None else None,
                source=str(b.get("source") or "document_ai"),
            )
            for b in (pg.get("textBlocks") or [])
            if isinstance(b, dict)
        ]
        tables = [
            TableBlock(
                page_no=pno,
                html=str(t.get("html") or ""),
                markdown=str(t.get("markdown") or ""),
                rows=[list(r) for r in (t.get("rows") or []) if isinstance(r, list)],
                bbox=list(t["bbox"]) if isinstance(t.get("bbox"), list) else None,
                confidence=float(t["confidence"]) if t.get("confidence") is not None else None,
                source=str(t.get("source") or "document_ai"),
            )
            for t in (pg.get("tables") or [])
            if isinstance(t, dict)
        ]
        elements = [dict(el) for el in (pg.get("layoutElements") or []) if isinstance(el, dict)]
        rebound.append(
            PageParseEvidence(
                page_no=pno,
                text_blocks=tblocks,
                tables=tables,
                markdown=str(pg.get("markdown") or ""),
                raw_text=str(pg.get("rawText") or ""),
                avg_confidence=float(pg["avgConfidence"]) if pg.get("avgConfidence") is not None else None,
                layout_elements=elements,
            )
        )
    return rebound


@dataclass(frozen=True)
class CacheLookupResult:
    hit: bool
    tier: str  # "none" | "l1" | "l2"
    pages: list[PageParseEvidence] | None = None
    saved_ms_estimate: float = 0.0
    lookup_ms: float = 0.0


class PersistentEvidenceCache:
    """Two-tier L1 (in-memory LRU) + L2 (cross-process SQLite WAL) content-addressed evidence cache."""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        l1_max_entries: int = 256,
        l2_max_entries: int = 4096,
        max_disk_bytes: int = 128 * 1024 * 1024,
        ttl_seconds: int = 86400,
        epoch_clock: Callable[[], float] | None = None,
        mono_clock: Callable[[], float] | None = None,
    ) -> None:
        self._db_path = Path(db_path) if db_path else None
        self._l1_max = max(1, int(l1_max_entries))
        self._l2_max = max(16, int(l2_max_entries))
        self._max_disk_bytes = max(1024 * 1024, int(max_disk_bytes))
        self._ttl_seconds = max(60, int(ttl_seconds))
        self._epoch = epoch_clock or time.time
        self._mono = mono_clock or time.monotonic

        self._lock = threading.RLock()
        # L1 stores: digest -> (expires_epoch, neutral_pages_list, saved_ms_est)
        self._l1: OrderedDict[str, tuple[float, list[dict[str, Any]], float]] = OrderedDict()

        self._l1_hits = 0
        self._l2_hits = 0
        self._misses = 0
        self._l1_evictions = 0
        self._l2_evictions = 0
        self._corruption_recoveries = 0
        self._estimated_saved_ms = 0.0
        self._l2_degraded = False
        self._l2_error = ""

        if self._db_path is not None:
            self._init_l2_safe()

    @property
    def db_path(self) -> Path | None:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        conn = sqlite3.connect(str(self._db_path), timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _harden_db_permissions(self) -> None:
        if self._db_path is None:
            return
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{self._db_path}{suffix}")
            if p.exists():
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass

    def _init_l2_safe(self) -> None:
        if self._db_path is None:
            return
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self._db_path.parent, 0o700)
            except OSError:
                pass
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS docai_evidence_cache (
                        cache_key TEXT PRIMARY KEY,
                        namespace TEXT NOT NULL,
                        profile TEXT NOT NULL,
                        model_version TEXT NOT NULL,
                        contract_fingerprint TEXT NOT NULL,
                        preprocessing_version TEXT NOT NULL,
                        normalizer_version TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        payload_sha256 TEXT NOT NULL,
                        payload_bytes INTEGER NOT NULL,
                        observed_elapsed_ms REAL NOT NULL DEFAULT 0.0,
                        created_at REAL NOT NULL,
                        last_accessed_at REAL NOT NULL,
                        expires_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS ix_docai_cache_lru ON docai_evidence_cache (last_accessed_at)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS ix_docai_cache_exp ON docai_evidence_cache (expires_at)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS ix_docai_cache_ns ON docai_evidence_cache (namespace)"
                )
                # AUD-V2-07 & DEF-01: Purge expired entries AND legacy normalizer-version rows on startup
                cur_exp = conn.execute(
                    "DELETE FROM docai_evidence_cache WHERE expires_at <= ? OR normalizer_version != ?",
                    (self._epoch(), NORMALIZER_PROTOCOL_VERSION),
                )
                if int(cur_exp.rowcount or 0) > 0:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
            self._harden_db_permissions()
            self._l2_degraded = False
            self._l2_error = ""
        except Exception as exc:  # noqa: BLE001
            self._l2_degraded = True
            self._l2_error = f"{type(exc).__name__}: {exc}"[:240]
            self._corruption_recoveries += 1
            logger.warning("Persistent Document AI L2 cache init degraded safely: %s", self._l2_error)

    def get(
        self,
        key: EvidenceCacheKey,
        *,
        target_page_no: int = 1,
    ) -> CacheLookupResult:
        t0 = self._mono()
        digest = key.digest
        now_ep = self._epoch()

        with self._lock:
            l1_entry = self._l1.get(digest)
            if l1_entry is not None:
                exp_ep, neutral_pages, saved_ms = l1_entry
                if now_ep < exp_ep:
                    self._l1.move_to_end(digest)
                    self._l1_hits += 1
                    self._estimated_saved_ms += saved_ms
                    return CacheLookupResult(
                        hit=True,
                        tier="l1",
                        pages=_deserialize_and_rebind_pages(neutral_pages, target_page_no=target_page_no),
                        saved_ms_estimate=saved_ms,
                        lookup_ms=(self._mono() - t0) * 1000.0,
                    )
                self._l1.pop(digest, None)

        # L2 persistent lookup
        if self._db_path is not None and not self._l2_degraded:
            try:
                conn = self._connect()
                try:
                    row = conn.execute(
                        """
                        SELECT namespace, normalizer_version, payload_json, payload_sha256, observed_elapsed_ms, expires_at
                        FROM docai_evidence_cache
                        WHERE cache_key = ?
                        """,
                        (digest,),
                    ).fetchone()
                    if row is not None:
                        ns, norm_ver, payload_json, stored_sha, saved_ms, exp_ep = row
                        # Strict namespace & normalizer-version verification (defense in depth against legacy/tampered rows)
                        if (
                            str(ns) != (key.namespace.strip().lower() or "default")
                            or str(norm_ver) != key.normalizer_version
                        ):
                            conn.execute("DELETE FROM docai_evidence_cache WHERE cache_key = ?", (digest,))
                            with self._lock:
                                self._corruption_recoveries += 1
                                self._misses += 1
                            return CacheLookupResult(hit=False, tier="none", lookup_ms=(self._mono() - t0) * 1000.0)

                        if float(exp_ep) <= now_ep:
                            conn.execute("DELETE FROM docai_evidence_cache WHERE cache_key = ?", (digest,))
                        else:
                            actual_sha = hashlib.sha256(str(payload_json).encode("utf-8")).hexdigest()
                            if actual_sha != str(stored_sha):
                                # Integrity mismatch: quarantine/delete and degrade safely to miss!
                                conn.execute("DELETE FROM docai_evidence_cache WHERE cache_key = ?", (digest,))
                                with self._lock:
                                    self._corruption_recoveries += 1
                                    self._misses += 1
                                return CacheLookupResult(hit=False, tier="none", lookup_ms=(self._mono() - t0) * 1000.0)

                            neutral_pages = json.loads(payload_json)
                            if (
                                not isinstance(neutral_pages, list)
                                or not neutral_pages
                                or not all(isinstance(p, dict) for p in neutral_pages)
                                or not any(
                                    bool(p.get("textBlocks"))
                                    or bool(p.get("tables"))
                                    or bool(p.get("layoutElements"))
                                    or bool(str(p.get("markdown") or "").strip())
                                    or bool(str(p.get("rawText") or "").strip())
                                    for p in neutral_pages
                                )
                            ):
                                conn.execute("DELETE FROM docai_evidence_cache WHERE cache_key = ?", (digest,))
                                with self._lock:
                                    self._corruption_recoveries += 1
                                    self._misses += 1
                                return CacheLookupResult(hit=False, tier="none", lookup_ms=(self._mono() - t0) * 1000.0)

                            conn.execute(
                                "UPDATE docai_evidence_cache SET last_accessed_at = ? WHERE cache_key = ?",
                                (now_ep, digest),
                            )
                            saved_val = max(0.0, float(saved_ms or 0.0))
                            with self._lock:
                                self._put_l1_unlocked(digest, float(exp_ep), neutral_pages, saved_val)
                                self._l2_hits += 1
                                self._estimated_saved_ms += saved_val
                            return CacheLookupResult(
                                hit=True,
                                tier="l2",
                                pages=_deserialize_and_rebind_pages(neutral_pages, target_page_no=target_page_no),
                                saved_ms_estimate=saved_val,
                                lookup_ms=(self._mono() - t0) * 1000.0,
                            )
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._corruption_recoveries += 1
                    self._l2_error = f"{type(exc).__name__}: {exc}"[:240]
                logger.warning("Persistent Document AI L2 cache read degraded safely: %s", exc)

        with self._lock:
            self._misses += 1
        return CacheLookupResult(hit=False, tier="none", lookup_ms=(self._mono() - t0) * 1000.0)

    def _put_l1_unlocked(
        self,
        digest: str,
        expires_epoch: float,
        neutral_pages: list[dict[str, Any]],
        saved_ms: float,
    ) -> None:
        self._l1[digest] = (expires_epoch, neutral_pages, saved_ms)
        self._l1.move_to_end(digest)
        while len(self._l1) > self._l1_max:
            self._l1.popitem(last=False)
            self._l1_evictions += 1

    def put(
        self,
        key: EvidenceCacheKey,
        *,
        pages: list[PageParseEvidence],
        observed_elapsed_ms: float = 0.0,
        is_complete_and_valid: bool = True,
    ) -> bool:
        """Persist ONLY complete, contract-valid parsed evidence into L1 and L2 caches."""
        if not is_complete_and_valid or not key.input_sha256 or not pages:
            return False

        digest = key.digest
        now_ep = self._epoch()
        exp_ep = now_ep + self._ttl_seconds
        neutral_pages = _serialize_neutral_pages(pages)
        payload_json = json.dumps(neutral_pages, ensure_ascii=False, separators=(",", ":"))
        payload_bytes = len(payload_json.encode("utf-8"))
        payload_sha = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        saved_ms = max(0.0, float(observed_elapsed_ms))
        ns = key.namespace.strip().lower() or "default"

        with self._lock:
            self._put_l1_unlocked(digest, exp_ep, neutral_pages, saved_ms)

        if self._db_path is not None and not self._l2_degraded:
            try:
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        """
                        INSERT INTO docai_evidence_cache (
                            cache_key, namespace, profile, model_version, contract_fingerprint,
                            preprocessing_version, normalizer_version, payload_json, payload_sha256,
                            payload_bytes, observed_elapsed_ms, created_at, last_accessed_at, expires_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(cache_key) DO UPDATE SET
                            payload_json=excluded.payload_json,
                            payload_sha256=excluded.payload_sha256,
                            payload_bytes=excluded.payload_bytes,
                            observed_elapsed_ms=excluded.observed_elapsed_ms,
                            last_accessed_at=excluded.last_accessed_at,
                            expires_at=excluded.expires_at
                        """,
                        (
                            digest,
                            ns,
                            key.profile,
                            key.model_version,
                            key.contract_fingerprint,
                            key.preprocessing_version,
                            key.normalizer_version,
                            payload_json,
                            payload_sha,
                            payload_bytes,
                            saved_ms,
                            now_ep,
                            now_ep,
                            exp_ep,
                        ),
                    )
                    evicted = self._enforce_l2_quotas_unlocked(conn, now_ep)
                    conn.execute("COMMIT")
                    if evicted > 0:
                        with self._lock:
                            self._l2_evictions += evicted
                except Exception:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:
                        pass
                    raise
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._l2_error = f"{type(exc).__name__}: {exc}"[:240]
                logger.warning("Persistent Document AI L2 cache write degraded safely: %s", exc)
        return True

    def _enforce_l2_quotas_unlocked(self, conn: sqlite3.Connection, now_ep: float) -> int:
        evicted = 0
        # 1. Remove expired rows first
        cur = conn.execute("DELETE FROM docai_evidence_cache WHERE expires_at <= ?", (now_ep,))
        evicted += max(0, int(cur.rowcount or 0))

        # 2. Enforce entry count cap via LRU
        count_row = conn.execute("SELECT COUNT(*), COALESCE(SUM(payload_bytes), 0) FROM docai_evidence_cache").fetchone()
        total_rows = int(count_row[0] or 0)
        total_bytes = int(count_row[1] or 0)

        if total_rows > self._l2_max:
            excess = total_rows - self._l2_max
            old_keys = [
                r[0]
                for r in conn.execute(
                    "SELECT cache_key FROM docai_evidence_cache ORDER BY last_accessed_at ASC LIMIT ?",
                    (excess,),
                ).fetchall()
            ]
            if old_keys:
                conn.executemany("DELETE FROM docai_evidence_cache WHERE cache_key = ?", [(k,) for k in old_keys])
                evicted += len(old_keys)

        # 3. Enforce disk byte quota via LRU
        if total_bytes > self._max_disk_bytes:
            rows = conn.execute(
                "SELECT cache_key, payload_bytes FROM docai_evidence_cache ORDER BY last_accessed_at ASC"
            ).fetchall()
            running = total_bytes
            to_drop: list[tuple[str]] = []
            for ck, pb in rows:
                if running <= self._max_disk_bytes:
                    break
                to_drop.append((ck,))
                running -= int(pb or 0)
            if to_drop:
                conn.executemany("DELETE FROM docai_evidence_cache WHERE cache_key = ?", to_drop)
                evicted += len(to_drop)
        return evicted

    def purge_expired(self) -> int:
        now_ep = self._epoch()
        removed = 0
        with self._lock:
            dead = [k for k, (exp_ep, _, _) in self._l1.items() if now_ep >= exp_ep]
            for k in dead:
                self._l1.pop(k, None)
                removed += 1
        if self._db_path is not None and not self._l2_degraded:
            try:
                conn = self._connect()
                try:
                    cur = conn.execute("DELETE FROM docai_evidence_cache WHERE expires_at <= ?", (now_ep,))
                    removed += max(0, int(cur.rowcount or 0))
                    if removed > 0:
                        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    conn.close()
                self._harden_db_permissions()
            except Exception:
                pass
        return removed

    def invalidate_by_version(
        self,
        *,
        profile: str | None = None,
        model_version: str | None = None,
        contract_fingerprint: str | None = None,
        namespace: str | None = None,
    ) -> int:
        """Invalidate L1 and L2 cache entries matching version/config/namespace filters."""
        removed = 0
        with self._lock:
            self._l1.clear()
        if self._db_path is not None and not self._l2_degraded:
            clauses: list[str] = []
            params: list[Any] = []
            if profile:
                clauses.append("profile = ?")
                params.append(profile.strip().lower())
            if model_version:
                clauses.append("model_version = ?")
                params.append(model_version.strip())
            if contract_fingerprint:
                clauses.append("contract_fingerprint = ?")
                params.append(contract_fingerprint.strip())
            if namespace:
                clauses.append("namespace = ?")
                params.append(namespace.strip().lower())
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            try:
                conn = self._connect()
                try:
                    cur = conn.execute(f"DELETE FROM docai_evidence_cache {where_sql}", tuple(params))
                    removed = max(0, int(cur.rowcount or 0))
                finally:
                    conn.close()
            except Exception:
                pass
        return removed

    def clear(self) -> int:
        removed = 0
        with self._lock:
            removed += len(self._l1)
            self._l1.clear()
        if self._db_path is not None and not self._l2_degraded:
            try:
                conn = self._connect()
                try:
                    cur = conn.execute("DELETE FROM docai_evidence_cache")
                    removed = max(removed, int(cur.rowcount or 0))
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    conn.close()
                self._harden_db_permissions()
            except Exception:
                pass
        return removed

    def snapshot(self) -> dict[str, Any]:
        l2_entries = 0
        l2_bytes = 0
        if self._db_path is not None and not self._l2_degraded and self._db_path.exists():
            try:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT COUNT(*), COALESCE(SUM(payload_bytes), 0) FROM docai_evidence_cache"
                    ).fetchone()
                    l2_entries = int(row[0] or 0)
                    l2_bytes = int(row[1] or 0)
                finally:
                    conn.close()
            except Exception:
                pass
        with self._lock:
            total_hits = self._l1_hits + self._l2_hits
            total = total_hits + self._misses
            hit_rate = round((total_hits / total) * 100.0, 2) if total > 0 else 0.0
            return {
                "persistentEnabled": self._db_path is not None and not self._l2_degraded,
                "l2Degraded": self._l2_degraded,
                "l2Error": self._l2_error,
                "entries": len(self._l1),
                "maxEntries": self._l1_max,
                "l2Entries": l2_entries,
                "l2MaxEntries": self._l2_max,
                "l2PayloadBytes": l2_bytes,
                "maxDiskBytes": self._max_disk_bytes,
                "ttlSeconds": self._ttl_seconds,
                "hits": total_hits,
                "l1Hits": self._l1_hits,
                "l2Hits": self._l2_hits,
                "misses": self._misses,
                "evictions": self._l1_evictions + self._l2_evictions,
                "l1Evictions": self._l1_evictions,
                "l2Evictions": self._l2_evictions,
                "corruptionRecoveries": self._corruption_recoveries,
                "estimatedSavedMs": round(self._estimated_saved_ms, 1),
                "hitRatePct": hit_rate,
            }
