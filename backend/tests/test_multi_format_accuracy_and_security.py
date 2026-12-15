"""Multi-Format Ground Truth Accuracy, Fail-Closed & Security PoC Evaluation Suite.

Runs independent, deterministic Ground Truth cases across all 8 active non-PDF
formats (`text`, `json`, `xml`, `yaml`, `csv`, `image`, `markdown`, `code`) plus
platform format-spoofing & protocol contract checks.

Usage:
    python3 -m unittest backend/tests/test_multi_format_accuracy_and_security.py -v
    python3 backend/tests/test_multi_format_accuracy_and_security.py --report
"""

from __future__ import annotations

import json
import pathlib
import struct
import sys
import unittest
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.compare_engines.code_engine import CodeCompareEnginePlugin as CodeCompareEngine
from app.services.compare_engines.image_engine import ImageCompareEnginePlugin as ImageCompareEngine
from app.services.compare_engines.markdown_engine import MarkdownCompareEnginePlugin as MarkdownCompareEngine
from app.services.compare_engines.structured_engine import StructuredDataCompareEnginePlugin as StructuredDataCompareEngine
from app.services.compare_engines.text_engine import TextCompareEnginePlugin as TextCompareEngine
from app.services.compare_platform.formats import FormatRegistry, get_default_format_registry
from app.services.compare_platform.protocol import UNIFIED_PROTOCOL_VERSION

MANIFEST_PATH = pathlib.Path(__file__).resolve().parent / "ground_truth" / "multi_format" / "manifest.json"


# ---------- Deterministic PNG builders (normal, corrupt, IHDR bomb, IDAT zip bomb) ----------

def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def make_rgba_png(width: int, height: int, pixel_fn: Callable[[int, int], tuple[int, int, int, int]]) -> bytes:
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend(pixel_fn(x, y))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def make_ihdr_bomb_png(width: int = 20000, height: int = 20000) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(b"\x00" * 16)) + _png_chunk(b"IEND", b"")


def make_idat_zip_bomb_png() -> bytes:
    """Small 16x16 IHDR paired with highly compressed 8 MiB zero stream inside IDAT."""
    ihdr = struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0)
    # 8 MiB of zeroes compresses to ~8 KB; unbounded zlib.decompress expands all 8 MiB!
    bomb_payload = zlib.compress(b"\x00" * (8 * 1024 * 1024), level=9)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", bomb_payload) + _png_chunk(b"IEND", b"")


@dataclass
class GTCase:
    case_id: str
    fmt: str
    engine: Any
    mode: str
    scenario: str
    baseline_bytes: bytes
    target_bytes: bytes
    baseline_name: str
    target_name: str
    options: dict[str, Any] = field(default_factory=dict)
    expected_verdict: str = "PASS"
    expected_coverage: str = "complete"  # complete | partial | incomplete
    expected_diff_min: int = 0
    expected_diff_max: int | None = None
    expected_location_types: list[str] = field(default_factory=list)
    fail_closed: bool = False
    extra_check: Callable[[dict[str, Any]], tuple[bool, str]] | None = None


def build_gt_cases() -> list[GTCase]:
    txt_eng = TextCompareEngine()
    str_eng = StructuredDataCompareEngine()
    img_eng = ImageCompareEngine()
    md_eng = MarkdownCompareEngine()
    code_eng = CodeCompareEngine()

    img_base = make_rgba_png(
        64, 48,
        lambda x, y: (30, 60, 180, 255) if (10 <= x <= 25 and 10 <= y <= 25) else (245, 248, 252, 255),
    )
    img_mod = make_rgba_png(
        64, 48,
        lambda x, y: (220, 30, 30, 255) if (10 <= x <= 25 and 10 <= y <= 25) else (245, 248, 252, 255),
    )
    img_diff_size = make_rgba_png(80, 48, lambda x, y: (245, 248, 252, 255))

    def _check_md_xss(res: dict[str, Any]) -> tuple[bool, str]:
        ext = res["extensions"]["markdown"]["payload"]
        html_a = ext["safeHtml"]["baseline"].lower()
        html_b = ext["safeHtml"]["target"].lower()
        combined = html_a + "\n" + html_b
        for bad in ("javascript:", "<script", "onload=", "onclick=", "<svg", "data:text/html"):
            if bad in combined:
                return False, f"XSS payload leaked into safeHtml: {bad}"
        blocked = ext["sanitization"]["baselineBlockedXss"] + ext["sanitization"]["targetBlockedXss"]
        if blocked < 3:
            return False, f"Expected >=3 blocked XSS vectors (including control-char & table XSS), got {blocked}"
        return True, "ok"

    def _check_md_line_numbers(res: dict[str, Any]) -> tuple[bool, str]:
        link_diffs = [d for d in res["differences"] if d["category"] == "link"]
        if not link_diffs:
            return False, "Missing link diff"
        if (link_diffs[0]["location"].get("lineStart") or 0) < 5:
            return False, f"Link diff lineStart should reflect actual line (>=5), got {link_diffs[0]['location']}"
        return True, "ok"

    def _check_csv_formula(res: dict[str, Any]) -> tuple[bool, str]:
        ext = res["extensions"]["structured_data"]["payload"]
        stats = ext.get("stats", {})
        if (stats.get("formulaCellCount") or 0) < 1:
            return False, f"Expected formulaCellCount >= 1 in CSV stats, got {stats}"
        return True, "ok"

    def _check_img_bbox(res: dict[str, Any]) -> tuple[bool, str]:
        regs = res["extensions"]["image"]["payload"]["diffRegions"]
        if not regs:
            return False, "No diffRegions produced for localized image edit"
        r0 = regs[0]
        # Modified block is x in [10..25], y in [10..25]; bbox must overlap it tightly
        if not (r0["x"] <= 14 and r0["y"] <= 14 and (r0["x"] + r0["width"]) >= 22 and (r0["y"] + r0["height"]) >= 22):
            return False, f"Diff bbox does not cover modified region [10..25,10..25]: {r0}"
        return True, "ok"

    def _check_code_ast_defaults(res: dict[str, Any]) -> tuple[bool, str]:
        titles = " ".join(d["title"] + " " + d["description"] for d in res["differences"])
        if "calculate_fee" not in titles or "TAX_RATE" not in titles:
            return False, f"Expected both default-arg change (calculate_fee) and module constant (TAX_RATE), got: {titles}"
        return True, "ok"

    def _check_xml_mixed_tail(res: dict[str, Any]) -> tuple[bool, str]:
        vals = " ".join(d["baselineValue"] + " -> " + d["targetValue"] for d in res["differences"])
        if "USD" not in vals or "EUR" not in vals:
            return False, f"Expected USD -> EUR mixed-content tail diff, got: {vals}"
        return True, "ok"

    def _check_json_64bit(res: dict[str, Any]) -> tuple[bool, str]:
        vals = " ".join(d["baselineValue"] + " -> " + d["targetValue"] for d in res["differences"])
        if "9007199254740992" not in vals or "9007199254740993" not in vals:
            return False, f"Expected exact 64-bit integer diff, got: {vals}"
        return True, "ok"

    def _check_json_by_key_dup(res: dict[str, Any]) -> tuple[bool, str]:
        cats = {d["category"] for d in res["differences"]}
        if "integrity" not in cats:
            return False, f"Expected integrity diff for duplicate keys, got {cats}"
        return True, "ok"

    def _check_yaml_alias_bomb(res: dict[str, Any]) -> tuple[bool, str]:
        if res["verdict"] != "INCOMPLETE":
            return False, f"Expected INCOMPLETE on YAML alias bomb, got {res['verdict']}"
        return True, "ok"

    # Build YAML billion-laughs bomb (10 levels, only 20 alias tokens total -> bypasses naive >256 regex!)
    yaml_bomb_lines = ["a0: &a0 ['x', 'x', 'x', 'x']"]
    for i in range(1, 11):
        yaml_bomb_lines.append(f"a{i}: &a{i} [*a{i-1}, *a{i-1}, *a{i-1}, *a{i-1}]")
    yaml_bomb = ("\n".join(yaml_bomb_lines) + "\n").encode("utf-8")

    deep_json = ("[" * 250 + "1" + "]" * 250).encode("utf-8")
    deep_xml = ("<a>" * 220 + "x" + "</a>" * 220).encode("utf-8")

    return [
        # ---- TEXT ----
        GTCase("TXT-01", "text", txt_eng, "strict", "identical",
               b"Line 1\nLine 2\n", b"Line 1\nLine 2\n", "a.txt", "b.txt",
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("TXT-02", "text", txt_eng, "strict", "single_add_del_mod",
               b"Waiting period: 90 days\nGrace: 60 days\n", b"Waiting period: 180 days\nGrace: 60 days\n", "a.txt", "b.txt",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1, expected_location_types=["line_range"]),
        GTCase("TXT-03", "text", txt_eng, "strict", "move_and_reorder",
               b"Clause A\nClause B\nClause C\n", b"Clause C\nClause B\nClause A\n", "a.txt", "b.txt",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("TXT-04", "text", txt_eng, "strict", "empty_and_boundary",
               b"Same line\n", b"Same line", "a.txt", "b.txt",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("TXT-05", "text", txt_eng, "normalized", "formatting_only",
               b"Hello   World\r\nSecond   line\r\n", b"Hello World\nSecond line\n", "a.txt", "b.txt",
               options={"ignoreWhitespace": True}, expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("TXT-06", "text", txt_eng, "paragraph", "unicode_cjk_mixed",
               "第一条　等待期９０日\n\n第二条 宽限期".encode("utf-8"),
               "第一条 等待期90日\n\n第二条   宽限期".encode("utf-8"),
               "a.txt", "b.txt",
               options={"unicodeNorm": "NFKC", "ignoreWhitespace": True},
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("TXT-07", "text", txt_eng, "strict", "security_malicious",
               b"\x00\x01\x02BINARY\x00PAYLOAD", b"\x00\x01\x02BINARY\x00PAYLOAD", "fake.txt", "fake2.txt",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("TXT-08", "text", txt_eng, "strict", "realistic_business",
               "保险等待期为90天\n保额500000元\n".encode("gb18030"),
               "保险等待期为180天\n保额500000元\n".encode("utf-8"),
               "old_gbk.txt", "new_utf8.txt",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),

        # ---- JSON ----
        GTCase("JSON-01", "json", str_eng, "standard", "identical",
               b'{"a":1,"b":[2,3]}', b'{"b":[2,3],"a":1}', "a.json", "b.json",
               options={"ignoreKeyOrder": True}, expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("JSON-02", "json", str_eng, "standard", "visually_or_structurally_similar_with_content_diff",
               b'{"amount":100,"note":null}', b'{"amount":"100","note":""}', "a.json", "b.json",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=2, expected_location_types=["json_path"]),
        GTCase("JSON-03", "json", str_eng, "standard", "empty_and_boundary",
               b'{"traceId": 9007199254740992}', b'{"traceId": 9007199254740993}', "a.json", "b.json",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1, extra_check=_check_json_64bit),
        GTCase("JSON-04", "json", str_eng, "standard", "duplicate_key_or_pk",
               b'{"x":1,"x":2,"items":[{"id":"1","v":10},{"id":"1","v":20}]}',
               b'{"x":2,"items":[{"id":"1","v":10}]}',
               "a.json", "b.json",
               options={"arrayMatchMode": "by_key", "arrayKeyField": "id"},
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1, extra_check=_check_json_by_key_dup),
        GTCase("JSON-05", "json", str_eng, "standard", "invalid_malformed_parse_fail",
               b'{"broken": [1, 2', b'{"broken": [1, 2]}', "a.json", "b.json",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("JSON-06", "json", str_eng, "standard", "security_malicious",
               deep_json, deep_json, "deep_a.json", "deep_b.json",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("JSON-07", "json", str_eng, "standard", "move_and_reorder",
               b'{"riders":[{"code":"R1","limit":50000},{"code":"R2","limit":100000}]}',
               b'{"riders":[{"code":"R2","limit":100000},{"code":"R1","limit":80000}]}',
               "a.json", "b.json",
               options={"arrayMatchMode": "by_key", "arrayKeyField": "code"},
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),

        # ---- XML ----
        GTCase("XML-01", "xml", str_eng, "standard", "identical",
               b'<policy a="1" b="2"><holder>Alice</holder></policy>',
               b'<policy b="2" a="1"><holder>Alice</holder></policy>', "a.xml", "b.xml",
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("XML-02", "xml", str_eng, "standard", "visually_or_structurally_similar_with_content_diff",
               b'<doc><p>Pay <b>100</b> USD</p></doc>',
               b'<doc><p>Pay <b>100</b> EUR</p></doc>', "a.xml", "b.xml",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1,
               expected_location_types=["xml_xpath"], extra_check=_check_xml_mixed_tail),
        GTCase("XML-03", "xml", str_eng, "standard", "move_and_reorder",
               b'<items><item><id>1</id><amt>100</amt></item><item><id>2</id><amt>200</amt></item></items>',
               b'<items><item><id>2</id><amt>999</amt></item><item><id>1</id><amt>100</amt></item></items>',
               "a.xml", "b.xml",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("XML-04", "xml", str_eng, "standard", "visually_or_structurally_similar_with_content_diff",
               b'<root xmlns="urn:v1"><amt>100</amt></root>',
               b'<root xmlns="urn:v2"><amt>100</amt></root>', "a.xml", "b.xml",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("XML-05", "xml", str_eng, "standard", "security_malicious",
               b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><r>&xxe;</r>',
               b'<r>safe</r>', "xxe.xml", "safe.xml",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("XML-06", "xml", str_eng, "standard", "security_malicious",
               deep_xml, deep_xml, "deep_a.xml", "deep_b.xml",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),

        # ---- YAML ----
        GTCase("YAML-01", "yaml", str_eng, "standard", "identical",
               b"service: civs\nport: 8000\n", b"port: 8000\nservice: civs\n", "a.yaml", "b.yaml",
               options={"ignoreKeyOrder": True}, expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("YAML-02", "yaml", str_eng, "standard", "multi_diff",
               b"---\nenv: prod\nenabled: true\n---\nretries: 3\n",
               b"---\nenv: staging\nenabled: 'true'\n---\nretries: 5\n", "a.yaml", "b.yaml",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=2),
        GTCase("YAML-03", "yaml", str_eng, "standard", "empty_and_boundary",
               b'first: "a, b"\nsecond: 1\n', b'second: 1\nfirst: "a, b"\n', "a.yaml", "b.yaml",
               options={"ignoreKeyOrder": False}, expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("YAML-04", "yaml", str_eng, "standard", "security_malicious",
               b"cmd: !!python/object/apply:os.system ['id']\n", b"cmd: safe\n", "evil.yaml", "ok.yaml",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("YAML-05", "yaml", str_eng, "standard", "security_malicious",
               yaml_bomb, b"a0: ['x']\n", "bomb.yaml", "ok.yaml",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True, extra_check=_check_yaml_alias_bomb),

        # ---- CSV ----
        GTCase("CSV-01", "csv", str_eng, "standard", "identical",
               b"id,name,amt\n001,A,100\n", b"id,name,amt\n001,A,100\n", "a.csv", "b.csv",
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("CSV-02", "csv", str_eng, "standard", "visually_or_structurally_similar_with_content_diff",
               b"code,amt\n00123,100\n", b"code,amt\n123,100\n", "a.csv", "b.csv",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1, expected_location_types=["csv_cell"]),
        GTCase("CSV-03", "csv", str_eng, "standard", "empty_and_boundary",
               b"id,name\n1,Alice\n", b"id,name\n1,Alice,EXTRA_SECRET_COL\n", "a.csv", "b.csv",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("CSV-04", "csv", str_eng, "standard", "duplicate_key_or_pk",
               b"id,amt,amt\nK1,100,200\nK1,300,400\n",
               b"id,amt,amt\nK1,100,250\n", "a.csv", "b.csv",
               options={"primaryKey": ["id"]},
               expected_verdict="FAIL", expected_coverage="partial", expected_diff_min=1),
        GTCase("CSV-05", "csv", str_eng, "standard", "security_malicious",
               b"id,formula\n1,100\n", b"id,formula\n1,=CMD|' /C calc'!A0\n", "a.csv", "b.csv",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1, extra_check=_check_csv_formula),
        GTCase("CSV-06", "csv", str_eng, "standard", "realistic_business",
               b"policy_no,premium\nP001,1200.00\nP002,3400.00\n",
               b"policy_no,premium\nP002,3400.00\nP001,1250.00\n", "a.csv", "b.csv",
               options={"primaryKey": ["policy_no"]},
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),

        # ---- IMAGE ----
        GTCase("IMG-01", "image", img_eng, "visual_content", "identical",
               img_base, img_base, "a.png", "b.png",
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("IMG-02", "image", img_eng, "visual_content", "single_add_del_mod",
               img_base, img_mod, "a.png", "b.png",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1,
               expected_location_types=["pixel_rect"], extra_check=_check_img_bbox),
        GTCase("IMG-03", "image", img_eng, "strict_pixel", "empty_and_boundary",
               img_base, img_diff_size, "a.png", "b.png",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("IMG-04", "image", img_eng, "visual_content", "security_malicious",
               make_ihdr_bomb_png(), img_base, "bomb.png", "ok.png",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("IMG-05", "image", img_eng, "visual_content", "security_malicious",
               make_idat_zip_bomb_png(), img_base, "zipbomb.png", "ok.png",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),
        GTCase("IMG-06", "image", img_eng, "strict_pixel", "invalid_malformed_parse_fail",
               b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDRbroken", img_base, "corrupt.png", "ok.png",
               expected_verdict="INCOMPLETE", expected_coverage="incomplete", fail_closed=True),

        # ---- MARKDOWN ----
        GTCase("MD-01", "markdown", md_eng, "comprehensive", "identical",
               b"# Title\n\nBody text.\n", b"# Title\n\nBody text.\n", "a.md", "b.md",
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("MD-02", "markdown", md_eng, "comprehensive", "formatting_only",
               b"# Title\n\nThis is *italic* text.\n", b"# Title\n\nThis is _italic_ text.\n", "a.md", "b.md",
               options={"ignoreFormattingOnly": True}, expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("MD-03", "markdown", md_eng, "comprehensive", "visually_or_structurally_similar_with_content_diff",
               b"# Title\n\n```python\nx = 1\n```\n",
               b"### Title\n\n```javascript\nx = 1\n```\n", "a.md", "b.md",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=2),
        GTCase("MD-04", "markdown", md_eng, "comprehensive", "single_add_del_mod",
               b"# Policy\n\n| Item | Days |\n| --- | --- |\n| Wait | 90 |\n\nSee [docs](https://a.example/v1).\n",
               b"# Policy\n\n| Item | Days |\n| --- | --- |\n| Wait | 180 |\n\nSee [docs](https://a.example/v2).\n",
               "a.md", "b.md",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=2, extra_check=_check_md_line_numbers),
        GTCase("MD-05", "markdown", md_eng, "comprehensive", "security_malicious",
               b"# Safe\n\nNormal text.\n",
               b"# Unsafe\n\n[click](java&#x09;script:alert(1))\n\n<svg onload=alert(1)>\n\n| Col |\n| --- |\n| [tbl](javascript:alert(2)) |\n",
               "a.md", "b.md",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1, extra_check=_check_md_xss),

        # ---- CODE ----
        GTCase("CODE-01", "code", code_eng, "ast_structural", "identical",
               b"def add(a, b):\n    return a + b\n", b"def add(a, b):\n    return a + b\n", "a.py", "b.py",
               expected_verdict="PASS", expected_coverage="complete", expected_diff_min=0, expected_diff_max=0),
        GTCase("CODE-02", "code", code_eng, "ast_structural", "visually_or_structurally_similar_with_content_diff",
               b"TAX_RATE = 0.05\n\ndef calculate_fee(amount, rate=0.05):\n    return amount * rate\n",
               b"TAX_RATE = 0.15\n\ndef calculate_fee(amount, rate=0.10):\n    return amount * rate\n",
               "a.py", "b.py",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=2,
               expected_location_types=["code_ast_node", "line_range"], extra_check=_check_code_ast_defaults),
        GTCase("CODE-03", "code", code_eng, "ignore_comments", "formatting_only",
               b'def banner():\n    # old comment\n    return """line1\n# important token A\nline3"""\n',
               b'def banner():\n    # new comment\n    return """line1\n# important token B\nline3"""\n',
               "a.py", "b.py",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
        GTCase("CODE-04", "code", code_eng, "ast_structural", "invalid_malformed_parse_fail",
               b"def broken(:\n    pass\n", b"def ok():\n    return 1\n", "a.py", "b.py",
               expected_verdict="REVIEW_REQUIRED", expected_coverage="partial", fail_closed=True),
        GTCase("CODE-05", "code", code_eng, "standard", "realistic_business",
               b"SELECT policy_no, premium FROM policies WHERE status = 'ACTIVE';\n",
               b"SELECT policy_no, premium FROM policies WHERE status = 'PENDING';\n",
               "q1.sql", "q2.sql",
               expected_verdict="FAIL", expected_coverage="complete", expected_diff_min=1),
    ]


def evaluate_ground_truth() -> dict[str, Any]:
    cases = build_gt_cases()
    per_fmt: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    failures: list[dict[str, Any]] = []

    for c in cases:
        m = per_fmt[c.fmt]
        m["total"] += 1
        try:
            opts = dict(c.options)
            opts.setdefault("compareMode", c.mode)
            raw_res = c.engine.execute_native(
                task_id=f"GT-{c.case_id}",
                baseline_bytes=c.baseline_bytes,
                target_bytes=c.target_bytes,
                baseline_name=c.baseline_name,
                target_name=c.target_name,
                options=opts,
            )
            res = raw_res.to_dict() if hasattr(raw_res, "to_dict") else raw_res
        except Exception as exc:
            m["crash"] += 1
            failures.append({"caseId": c.case_id, "format": c.fmt, "reason": f"Unhandled exception: {exc}"})
            continue

        actual_verdict = res.get("verdict")
        actual_cov = res.get("coverage", {}).get("completeness")
        diffs = res.get("differences", [])
        effective_diffs = [d for d in diffs if d.get("noiseTier") != "ignorable"]

        # Confusion matrix on positive (expected FAIL / diff exists) vs negative (expected PASS / no diff)
        is_positive_gt = c.expected_verdict == "FAIL"
        is_negative_gt = c.expected_verdict == "PASS"
        pred_positive = actual_verdict == "FAIL" and len(effective_diffs) > 0
        pred_negative = actual_verdict == "PASS" and len(effective_diffs) == 0

        if is_positive_gt:
            if pred_positive:
                m["tp"] += 1
            else:
                m["fn"] += 1
        elif is_negative_gt:
            if pred_negative:
                m["tn"] += 1
            else:
                m["fp"] += 1

        # Fail-Closed check
        if c.fail_closed:
            m["fc_total"] += 1
            if actual_verdict in {"INCOMPLETE", "REVIEW_REQUIRED"} and actual_verdict != "PASS":
                m["fc_pass"] += 1

        # Verdict agreement
        verdict_ok = actual_verdict == c.expected_verdict
        if verdict_ok:
            m["verdict_ok"] += 1

        # Coverage agreement
        cov_ok = (actual_cov == c.expected_coverage) or (c.fail_closed and actual_cov in {"incomplete", "partial"})
        if cov_ok:
            m["coverage_ok"] += 1

        # Location & Evidence completeness on diff-bearing cases
        loc_ok = True
        ev_ok = True
        if c.expected_diff_min > 0:
            m["diff_cases"] += 1
            if len(effective_diffs) < c.expected_diff_min:
                loc_ok = False
                ev_ok = False
            else:
                if c.expected_location_types:
                    loc_ok = any(d.get("location", {}).get("locationType") in c.expected_location_types for d in effective_diffs)
                ev_ok = all(bool(d.get("evidences")) and bool(d.get("provenance", {}).get("engineId")) for d in effective_diffs)
            if loc_ok:
                m["loc_ok"] += 1
            if ev_ok:
                m["ev_ok"] += 1

        diff_count_ok = len(effective_diffs) >= c.expected_diff_min and (
            c.expected_diff_max is None or len(effective_diffs) <= c.expected_diff_max
        )
        extra_ok = True
        extra_msg = "ok"
        if c.extra_check is not None:
            extra_ok, extra_msg = c.extra_check(res)

        if not (verdict_ok and cov_ok and diff_count_ok and loc_ok and ev_ok and extra_ok):
            failures.append({
                "caseId": c.case_id,
                "format": c.fmt,
                "mode": c.mode,
                "expectedVerdict": c.expected_verdict,
                "actualVerdict": actual_verdict,
                "expectedCoverage": c.expected_coverage,
                "actualCoverage": actual_cov,
                "diffCount": len(diffs),
                "locOk": loc_ok,
                "evOk": ev_ok,
                "extra": extra_msg,
            })

    summary: dict[str, Any] = {"byFormat": {}, "overall": {}, "failures": failures}
    tot = defaultdict(int)
    for fmt, m in sorted(per_fmt.items()):
        for k, v in m.items():
            tot[k] += v
        tp, fp, fn, tn = m["tp"], m["fp"], m["fn"], m["tn"]
        prec = tp / (tp + fp) if (tp + fp) else 1.0
        rec = tp / (tp + fn) if (tp + fn) else 1.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        fpr = fp / (fp + tn) if (fp + tn) else 0.0
        fnr = fn / (fn + tp) if (fn + tp) else 0.0
        summary["byFormat"][fmt] = {
            "cases": m["total"],
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "fpr": round(fpr, 4),
            "fnr": round(fnr, 4),
            "verdictAgreement": round(m["verdict_ok"] / m["total"], 4),
            "coverageAccuracy": round(m["coverage_ok"] / m["total"], 4),
            "locationAccuracy": round(m["loc_ok"] / m["diff_cases"], 4) if m["diff_cases"] else 1.0,
            "evidenceCompleteness": round(m["ev_ok"] / m["diff_cases"], 4) if m["diff_cases"] else 1.0,
            "failClosedEffectiveness": round(m["fc_pass"] / m["fc_total"], 4) if m["fc_total"] else 1.0,
            "crashes": m["crash"],
        }

    tp, fp, fn, tn = tot["tp"], tot["fp"], tot["fn"], tot["tn"]
    prec = tp / (tp + fp) if (tp + fp) else 1.0
    rec = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    summary["overall"] = {
        "totalCases": tot["total"],
        "passedCases": tot["total"] - len(failures),
        "failedCases": len(failures),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "fpr": round(fp / (fp + tn), 4) if (fp + tn) else 0.0,
        "fnr": round(fn / (fn + tp), 4) if (fn + tp) else 0.0,
        "verdictAgreement": round(tot["verdict_ok"] / tot["total"], 4),
        "coverageAccuracy": round(tot["coverage_ok"] / tot["total"], 4),
        "locationAccuracy": round(tot["loc_ok"] / tot["diff_cases"], 4) if tot["diff_cases"] else 1.0,
        "evidenceCompleteness": round(tot["ev_ok"] / tot["diff_cases"], 4) if tot["diff_cases"] else 1.0,
        "failClosedEffectiveness": round(tot["fc_pass"] / tot["fc_total"], 4) if tot["fc_total"] else 1.0,
        "crashes": tot["crash"],
    }
    return summary


class MultiFormatGroundTruthAndSecurityTest(unittest.TestCase):
    def test_manifest_matches_cases(self) -> None:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        case_ids = [c.case_id for c in build_gt_cases()]
        manifest_ids = [item["id"] for item in manifest["cases"]]
        self.assertEqual(case_ids, manifest_ids)

    def test_all_ground_truth_and_security_cases(self) -> None:
        report = evaluate_ground_truth()
        if report["failures"]:
            self.fail("Ground Truth failures:\n" + json.dumps(report["failures"], ensure_ascii=False, indent=2))
        self.assertEqual(report["overall"]["crashes"], 0)
        self.assertEqual(report["overall"]["verdictAgreement"], 1.0)
        self.assertEqual(report["overall"]["failClosedEffectiveness"], 1.0)

    def test_format_spoofing_detection(self) -> None:
        reg = get_default_format_registry()
        # PNG magic bytes disguised as .json -> spoofingDetected=True
        res = reg.detect_file(make_rgba_png(4, 4, lambda x, y: (1, 2, 3, 255)), filename="fake.json", strict=False)
        self.assertTrue(res.spoofingDetected)
        # PDF magic bytes disguised as .txt -> spoofingDetected=True
        res2 = reg.detect_file(b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n", filename="fake.txt", strict=False)
        self.assertTrue(res2.spoofingDetected)


if __name__ == "__main__":
    if "--report" in sys.argv:
        print(json.dumps(evaluate_ground_truth(), ensure_ascii=False, indent=2))
        sys.exit(0)
    unittest.main()
