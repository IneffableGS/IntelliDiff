#!/usr/bin/env python3
"""Multi-format performance & peak-memory benchmark for CIVS Phase 4.

Measures P50 / P95 / P99 wall-clock latency (ms) and tracemalloc peak memory (KiB)
across Small / Medium / Large inputs for all 8 non-PDF formats.
"""

from __future__ import annotations

import json
import math
import pathlib
import statistics
import struct
import sys
import time
import tracemalloc
import zlib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.compare_engines.code_engine import CodeCompareEnginePlugin as CodeCompareEngine
from app.services.compare_engines.image_engine import ImageCompareEnginePlugin as ImageCompareEngine
from app.services.compare_engines.markdown_engine import MarkdownCompareEnginePlugin as MarkdownCompareEngine
from app.services.compare_engines.structured_engine import StructuredDataCompareEnginePlugin as StructuredDataCompareEngine
from app.services.compare_engines.text_engine import TextCompareEnginePlugin as TextCompareEngine


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def _make_fast_png(width: int, height: int, patch_rect: tuple[int, int, int, int] | None = None) -> bytes:
    base_row = b"\x00" + (b"\xf4\xf7\xfb\xff" * width)
    rows = [bytearray(base_row) for _ in range(height)]
    if patch_rect:
        x0, y0, x1, y1 = patch_rect
        for y in range(max(0, y0), min(height, y1)):
            row = rows[y]
            for x in range(max(0, x0), min(width, x1)):
                off = 1 + x * 4
                row[off : off + 4] = b"\xdc\x26\x26\xff"
    raw = b"".join(bytes(r) for r in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(raw, level=1)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _percentile(samples: list[float], p: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _build_benchmarks() -> list[dict[str, Any]]:
    txt_e = TextCompareEngine()
    str_e = StructuredDataCompareEngine()
    img_e = ImageCompareEngine()
    md_e = MarkdownCompareEngine()
    code_e = CodeCompareEngine()

    def _txt_pair(lines: int) -> tuple[bytes, bytes]:
        a = [f"CLAUSE-{i % 20:02d}: policy waiting period is 90 days for tier {i}" for i in range(lines)]
        b = list(a)
        b[lines // 2] = f"CLAUSE-MOD: policy waiting period is 180 days for tier {lines // 2}"
        return ("\n".join(a) + "\n").encode(), ("\n".join(b) + "\n").encode()

    def _json_pair(records: int) -> tuple[bytes, bytes]:
        a = {"records": [{"id": f"P{i:05d}", "premium": 1000 + i, "active": True} for i in range(records)]}
        b = {"records": [{"id": f"P{i:05d}", "premium": 1000 + i, "active": True} for i in range(records)]}
        b["records"][records // 2]["premium"] += 500
        return json.dumps(a).encode(), json.dumps(b).encode()

    def _xml_pair(records: int) -> tuple[bytes, bytes]:
        a_items = "".join(f'<item id="{i}"><amt>{1000+i}</amt></item>' for i in range(records))
        b_items = "".join(
            f'<item id="{i}"><amt>{(1500+i) if i == records // 2 else (1000+i)}</amt></item>' for i in range(records)
        )
        return f"<root>{a_items}</root>".encode(), f"<root>{b_items}</root>".encode()

    def _yaml_pair(records: int) -> tuple[bytes, bytes]:
        a = [f"k_{i}: {1000 + i}" for i in range(records)]
        b = list(a)
        b[records // 2] = f"k_{records // 2}: {2000 + records // 2}"
        return ("\n".join(a) + "\n").encode(), ("\n".join(b) + "\n").encode()

    def _csv_pair(rows: int) -> tuple[bytes, bytes]:
        a = ["id,name,waiting_days,premium"] + [f"P{i:05d},Plan{i},90,{1000+i}.00" for i in range(rows)]
        b = list(a)
        b[rows // 2 + 1] = f"P{rows//2:05d},Plan{rows//2},180,{1500+rows//2}.00"
        return ("\n".join(a) + "\n").encode(), ("\n".join(b) + "\n").encode()

    def _md_pair(sections: int) -> tuple[bytes, bytes]:
        a = [f"## Section {i}\n\nClause detail for item {i} with **90 days** wait.\n" for i in range(sections)]
        b = list(a)
        b[sections // 2] = f"## Section {sections // 2}\n\nClause detail for item {sections // 2} with **180 days** wait.\n"
        return "\n".join(a).encode(), "\n".join(b).encode()

    def _code_pair(funcs: int) -> tuple[bytes, bytes]:
        a = [f"def calc_{i}(x, rate=0.05):\n    return x * (rate + {i})\n" for i in range(funcs)]
        b = list(a)
        b[funcs // 2] = f"def calc_{funcs // 2}(x, rate=0.10):\n    return x * (rate + {funcs // 2})\n"
        return "\n".join(a).encode(), "\n".join(b).encode()

    cases: list[dict[str, Any]] = []
    for tier, n in [("small", 50), ("medium", 500), ("large", 3000)]:
        ba, bb = _txt_pair(n)
        cases.append({"format": "text", "tier": tier, "engine": txt_e, "mode": "strict", "a": ba, "b": bb, "na": "a.txt", "nb": "b.txt", "opts": {}})

    for tier, n in [("small", 20), ("medium", 200), ("large", 1200)]:
        ba, bb = _json_pair(n)
        cases.append({"format": "json", "tier": tier, "engine": str_e, "mode": "standard", "a": ba, "b": bb, "na": "a.json", "nb": "b.json", "opts": {}})

    for tier, n in [("small", 20), ("medium", 200), ("large", 1000)]:
        ba, bb = _xml_pair(n)
        cases.append({"format": "xml", "tier": tier, "engine": str_e, "mode": "standard", "a": ba, "b": bb, "na": "a.xml", "nb": "b.xml", "opts": {}})

    for tier, n in [("small", 30), ("medium", 300), ("large", 1500)]:
        ba, bb = _yaml_pair(n)
        cases.append({"format": "yaml", "tier": tier, "engine": str_e, "mode": "standard", "a": ba, "b": bb, "na": "a.yaml", "nb": "b.yaml", "opts": {}})

    for tier, n in [("small", 50), ("medium", 500), ("large", 2500)]:
        ba, bb = _csv_pair(n)
        cases.append({"format": "csv", "tier": tier, "engine": str_e, "mode": "standard", "a": ba, "b": bb, "na": "a.csv", "nb": "b.csv", "opts": {"primaryKey": ["id"]}})

    for tier, (w, h) in [("small", (64, 64)), ("medium", (256, 256)), ("large", (512, 512))]:
        ba = _make_fast_png(w, h)
        bb = _make_fast_png(w, h, patch_rect=(w // 4, h // 4, w // 4 + 24, h // 4 + 24))
        cases.append({"format": "image", "tier": tier, "engine": img_e, "mode": "visual_content", "a": ba, "b": bb, "na": "a.png", "nb": "b.png", "opts": {}})

    for tier, n in [("small", 15), ("medium", 100), ("large", 500)]:
        ba, bb = _md_pair(n)
        cases.append({"format": "markdown", "tier": tier, "engine": md_e, "mode": "comprehensive", "a": ba, "b": bb, "na": "a.md", "nb": "b.md", "opts": {}})

    for tier, n in [("small", 10), ("medium", 80), ("large", 300)]:
        ba, bb = _code_pair(n)
        cases.append({"format": "code", "tier": tier, "engine": code_e, "mode": "ast_structural", "a": ba, "b": bb, "na": "a.py", "nb": "b.py", "opts": {}})

    return cases


def main() -> int:
    iters = 5
    results = []
    for item in _build_benchmarks():
        latencies: list[float] = []
        verdict = ""
        diff_count = 0
        opts = dict(item["opts"])
        opts.setdefault("compareMode", item["mode"])
        for run_idx in range(iters):
            t0 = time.perf_counter()
            raw_res = item["engine"].execute_native(
                task_id=f"BENCH-{item['format']}-{item['tier']}-{run_idx}",
                baseline_bytes=item["a"],
                target_bytes=item["b"],
                baseline_name=item["na"],
                target_name=item["nb"],
                options=opts,
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            res = raw_res.to_dict() if hasattr(raw_res, "to_dict") else raw_res
            latencies.append(dt_ms)
            verdict = res["verdict"]
            diff_count = len(res["differences"])

        # Separate peak-memory measurement pass (avoids distorting P95/P99 latency)
        tracemalloc.start()
        item["engine"].execute_native(
            task_id=f"BENCH-MEM-{item['format']}-{item['tier']}",
            baseline_bytes=item["a"],
            target_bytes=item["b"],
            baseline_name=item["na"],
            target_name=item["nb"],
            options=opts,
        )
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_kib = round(peak / 1024.0, 1)

        results.append({
            "format": item["format"],
            "tier": item["tier"],
            "inputBytes": len(item["a"]),
            "p50Ms": round(statistics.median(latencies), 2),
            "p95Ms": _percentile(latencies, 95),
            "p99Ms": _percentile(latencies, 99),
            "peakMemKiB": peak_kib,
            "verdict": verdict,
            "diffCount": diff_count,
        })
    print(json.dumps({"iterations": iters, "benchmarks": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
