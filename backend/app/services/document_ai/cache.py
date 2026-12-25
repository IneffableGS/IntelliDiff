"""Bounded LRU + TTL result cache isolated by (content_sha256, profile, model_version, config_hash)."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable

from app.services.document_ai.protocol import PageParseEvidence


class DocumentAICache:
    """In-memory bounded LRU cache storing ONLY parsed page evidence (never raw PDF/image bytes)."""

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: int = 86400,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._max_entries = max(1, int(max_entries))
        self._ttl_seconds = max(1, int(ttl_seconds))
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._store: OrderedDict[tuple[str, str, str, str], tuple[float, list[PageParseEvidence]]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(
        self,
        *,
        content_sha256: str,
        profile: str,
        model_version: str,
        config_hash: str,
    ) -> list[PageParseEvidence] | None:
        key = (content_sha256, profile, model_version, config_hash)
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            expires_at, pages = entry
            if self._clock() >= expires_at:
                self._store.pop(key, None)
                self._misses += 1
                return None
            self._store.move_to_end(key)
            self._hits += 1
            return list(pages)

    def put(
        self,
        *,
        content_sha256: str,
        profile: str,
        model_version: str,
        config_hash: str,
        pages: list[PageParseEvidence],
    ) -> None:
        if not content_sha256 or not pages:
            return
        key = (content_sha256, profile, model_version, config_hash)
        with self._lock:
            self._store[key] = (self._clock() + self._ttl_seconds, list(pages))
            self._store.move_to_end(key)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)
                self._evictions += 1

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            hit_rate = round((self._hits / total) * 100.0, 2) if total > 0 else 0.0
            return {
                "entries": len(self._store),
                "maxEntries": self._max_entries,
                "ttlSeconds": self._ttl_seconds,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "hitRatePct": hit_rate,
            }
