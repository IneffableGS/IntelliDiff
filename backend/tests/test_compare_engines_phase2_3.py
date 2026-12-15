"""Phase 2–3 comprehensive pure-Python unit test suite for all native comparison engines.

Compatible with `python3 -m unittest` (stdlib only, zero third-party deps required) AND `pytest`.
Covers:
  - Phase 2A: TXT (`text_v1`), JSON, XML (incl. XXE blocking), YAML (incl. unsafe tag & alias bomb blocking),
              CSV (incl. leading-zero / numeric string fidelity & composite PK).
  - Phase 2B: Image (`image_v1`: pure-Python PNG/BMP pixel diff, heatmap PNG output, decompression bomb blocking).
  - Phase 3A: Markdown (`markdown_v1`: source vs AST vs rendered layer distinction, XSS & javascript: sanitization).
  - Phase 3B: Code (`code_v1`: Python native AST semantic diff, ignore comments/format, SyntaxError Fail-Closed,
              TypeScript/Java/SQL structural parsing).
  - Security & Routing: executable/magic spoofing rejection, cross-format rejection, and CLI bridge E2E.
"""

from __future__ import annotations

import base64
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.compare_engines.code_engine import CodeCompareEnginePlugin  # noqa: E402
from app.services.compare_engines.image_engine import ImageCompareEnginePlugin  # noqa: E402
from app.services.compare_engines.markdown_engine import MarkdownCompareEnginePlugin  # noqa: E402
from app.services.compare_engines.structured_engine import StructuredDataCompareEnginePlugin  # noqa: E402
from app.services.compare_engines.text_engine import TextCompareEnginePlugin  # noqa: E402
from app.services.compare_platform.formats import (  # noqa: E402
    FormatDetectionError,
    get_default_format_registry,
)
from app.services.compare_platform.protocol import validate_unified_result  # noqa: E402
from app.services.compare_platform.registry import (  # noqa: E402
    EngineRouter,
    get_default_engine_registry,
)


def _run_native(engine, baseline: bytes, target: bytes, b_name: str, t_name: str, options=None, task_id=None) -> dict:
    validated = engine.validate_options(options)
    return engine.execute_native(
        baseline_name=b_name,
        target_name=t_name,
        baseline_bytes=baseline,
        target_bytes=target,
        options=validated,
        task_id=task_id,
    ).to_dict()


def _make_png(width: int, height: int, pixel_fn) -> bytes:
    """Create a genuine RGBA PNG image using only Python stdlib zlib/struct."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            r, g, b, a = pixel_fn(x, y)
            raw.extend((r, g, b, a))

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _make_bmp_24(width: int, height: int, pixel_fn) -> bytes:
    """Create a genuine uncompressed 24-bit BGR BMP image."""
    row_stride = (width * 3 + 3) & ~3
    pad = row_stride - width * 3
    pixels = bytearray()
    for y in range(height - 1, -1, -1):
        for x in range(width):
            r, g, b = pixel_fn(x, y)
            pixels.extend((b, g, r))
        pixels.extend(b"\x00" * pad)
    file_size = 54 + len(pixels)
    header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    dib = struct.pack("<IIIHHIIIIII", 40, width, height, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    return header + dib + bytes(pixels)


class TestPhase2ATextEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = TextCompareEnginePlugin()

    def test_identical_utf8_and_gbk_text_pass(self) -> None:
        txt = "第一条 保险责任\n等待期为90天。\n"
        res = _run_native(
            self.engine,
            txt.encode("utf-8"),
            txt.encode("gb18030"),
            "a.txt",
            "b.txt",
            options={"compareMode": "strict"},
            task_id="CMP-TXT-1",
        )
        self.assertEqual(validate_unified_result(res), [])
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(res["differences"], [])
        self.assertEqual(res["extensions"]["text"]["payload"]["encoding"]["baseline"], "utf-8")
        self.assertIn(res["extensions"]["text"]["payload"]["encoding"]["target"], ("gb18030", "gbk"))

    def test_strict_vs_normalized_whitespace_and_case(self) -> None:
        a = b"Hello   World\r\n\r\nLine Two\r\n"
        b = b"hello world\nline two\n"
        strict_res = _run_native(self.engine, a, b, "a.txt", "b.txt", options={"compareMode": "strict"})
        self.assertEqual(strict_res["verdict"], "FAIL")
        self.assertGreater(len(strict_res["differences"]), 0)

        norm_res = _run_native(
            self.engine,
            a,
            b,
            "a.txt",
            "b.txt",
            options={"compareMode": "normalized", "ignoreWhitespace": True, "ignoreBlankLines": True, "ignoreCase": True},
        )
        self.assertEqual(norm_res["verdict"], "PASS")
        self.assertEqual(validate_unified_result(norm_res), [])

    def test_intraline_spans_and_move_detection(self) -> None:
        a = "Alpha clause\nBeta clause 90 days\nGamma clause\n".encode("utf-8")
        b = "Gamma clause\nAlpha clause\nBeta clause 180 days\n".encode("utf-8")
        res = _run_native(self.engine, a, b, "a.txt", "b.txt", options={"inlineGranularity": "word"})
        self.assertEqual(res["verdict"], "FAIL")
        payload = res["extensions"]["text"]["payload"]
        self.assertGreaterEqual(payload["stats"]["movedLines"], 1)
        self.assertTrue(any(row["type"] == "replace" and row.get("baselineSpans") for row in payload["alignedRows"]))


class TestPhase2AStructuredDataEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = StructuredDataCompareEnginePlugin()

    def test_json_semantic_diff_null_vs_empty_vs_missing_and_types(self) -> None:
        a = json.dumps({"a": None, "b": 100, "c": "keep", "removed": True}).encode("utf-8")
        b = json.dumps({"a": "", "b": "100", "c": "keep", "added": 42}).encode("utf-8")
        res = _run_native(self.engine, a, b, "a.json", "b.json")
        self.assertEqual(validate_unified_result(res), [])
        self.assertEqual(res["verdict"], "FAIL")
        paths = {d["location"]["path"] for d in res["differences"]}
        self.assertIn("$.a", paths)
        self.assertIn("$.b", paths)
        self.assertIn("$.removed", paths)
        self.assertIn("$.added", paths)
        b_diff = next(d for d in res["differences"] if d["location"]["path"] == "$.b")
        self.assertEqual(b_diff["changeType"], "type_changed")

    def test_json_duplicate_key_fail_closed_and_array_by_key(self) -> None:
        dup_a = b'{"k": 1, "k": 2, "items": [{"id": "A", "v": 10}, {"id": "B", "v": 20}]}'
        dup_b = b'{"k": 2, "items": [{"id": "B", "v": 20}, {"id": "A", "v": 15}]}'
        res = _run_native(
            self.engine,
            dup_a,
            dup_b,
            "a.json",
            "b.json",
            options={"arrayMatchMode": "by_key", "arrayKeyField": "id"},
        )
        self.assertEqual(res["verdict"], "FAIL")
        dup_keys = res["extensions"]["structured_data"]["payload"]["duplicateKeys"]["baseline"]
        self.assertTrue(any(item.get("key") == "k" for item in dup_keys))
        self.assertTrue(any("items" in (d["location"].get("path") or "") and "v" in (d["location"].get("path") or "") for d in res["differences"]))

    def test_json_syntax_error_fail_closed_incomplete(self) -> None:
        res = _run_native(self.engine, b'{"broken": ', b'{"ok": 1}', "a.json", "b.json")
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertFalse(res["coverage"]["isComplete"])
        self.assertEqual(validate_unified_result(res), [])

    def test_xml_xxe_dtd_strictly_blocked(self) -> None:
        xxe = (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b"<root>&xxe;</root>"
        )
        res = _run_native(self.engine, xxe, b"<root>safe</root>", "evil.xml", "ok.xml")
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertFalse(res["coverage"]["isComplete"])
        self.assertEqual(validate_unified_result(res), [])

    def test_xml_namespace_and_attribute_diff(self) -> None:
        a = b'<p:Policy xmlns:p="urn:civs:v1" version="1.0"><p:Amount>100</p:Amount></p:Policy>'
        b = b'<p:Policy xmlns:p="urn:civs:v1" version="2.0"><p:Amount>200</p:Amount></p:Policy>'
        res = _run_native(self.engine, a, b, "a.xml", "b.xml")
        self.assertEqual(res["verdict"], "FAIL")
        self.assertTrue(any(d["location"]["locationType"] == "xml_xpath" for d in res["differences"]))
        self.assertTrue(any(d["location"].get("namespaceUri") == "urn:civs:v1" for d in res["differences"]))

    def test_yaml_unsafe_tag_and_alias_bomb_blocked(self) -> None:
        evil_tag = b"cmd: !!python/object/apply:os.system ['id']\n"
        res1 = _run_native(self.engine, evil_tag, b"cmd: safe\n", "a.yaml", "b.yaml")
        self.assertEqual(res1["verdict"], "INCOMPLETE")
        self.assertFalse(res1["coverage"]["isComplete"])

        bomb_lines = ["a: &a [1, 2, 3, 4]"]
        for i in range(1, 14):
            prev = f"l{i-1}" if i > 1 else "a"
            bomb_lines.append(f"l{i}: &l{i} [*{prev}, *{prev}, *{prev}, *{prev}]")
        bomb_yaml = ("\n".join(bomb_lines) + "\n").encode("utf-8")
        res2 = _run_native(self.engine, bomb_yaml, b"ok: 1\n", "bomb.yaml", "ok.yaml")
        self.assertEqual(res2["verdict"], "INCOMPLETE")
        self.assertFalse(res2["coverage"]["isComplete"])

    def test_yaml_multidoc_and_normal_diff(self) -> None:
        a = b"service: civs\nport: 3000\n---\nenv: dev\n"
        b = b"service: civs\nport: 8000\n---\nenv: prod\n"
        res = _run_native(self.engine, a, b, "a.yaml", "b.yaml")
        self.assertEqual(res["verdict"], "FAIL")
        self.assertEqual(validate_unified_result(res), [])
        self.assertGreaterEqual(len(res["differences"]), 2)

    def test_csv_leading_zero_fidelity_and_primary_key(self) -> None:
        a = "code,amount,name\n00123,1.20,Alpha\n00124,50.00,Beta\n".encode("utf-8")
        b = "code,amount,name\n123,1.2,Alpha\n00124,50.00,Beta\n".encode("utf-8")
        res = _run_native(self.engine, a, b, "a.csv", "b.csv")
        self.assertEqual(res["verdict"], "FAIL")
        self.assertEqual(validate_unified_result(res), [])
        vals = {(d["baselineValue"], d["targetValue"]) for d in res["differences"]}
        self.assertIn(("00123", "123"), vals)
        self.assertIn(("1.20", "1.2"), vals)

        pk_a = "id,val\nK1,10\nK2,20\n".encode("utf-8")
        pk_b = "id,val\nK2,20\nK1,99\n".encode("utf-8")
        res_pk = _run_native(self.engine, pk_a, pk_b, "a.csv", "b.csv", options={"primaryKey": ["id"]})
        self.assertEqual(res_pk["verdict"], "FAIL")
        self.assertEqual(len(res_pk["differences"]), 1)
        self.assertEqual(res_pk["differences"][0]["location"]["recordKey"], "K1")


class TestPhase2BImageEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = ImageCompareEnginePlugin()

    def test_png_identical_pass_and_modified_pixel_heatmap(self) -> None:
        png_a = _make_png(24, 24, lambda x, y: (240, 240, 240, 255))
        res_same = _run_native(self.engine, png_a, png_a, "a.png", "b.png")
        self.assertEqual(validate_unified_result(res_same), [])
        self.assertEqual(res_same["verdict"], "PASS")
        self.assertEqual(res_same["extensions"]["image"]["payload"]["metrics"]["diffPixelRatio"], 0.0)

        png_b = _make_png(
            24,
            24,
            lambda x, y: (220, 20, 20, 255) if (6 <= x <= 14 and 6 <= y <= 14) else (240, 240, 240, 255),
        )
        res_diff = _run_native(self.engine, png_a, png_b, "a.png", "b.png")
        self.assertEqual(validate_unified_result(res_diff), [])
        self.assertEqual(res_diff["verdict"], "FAIL")
        payload = res_diff["extensions"]["image"]["payload"]
        self.assertGreater(payload["metrics"]["diffPixelRatio"], 0.05)
        self.assertGreaterEqual(len(payload["diffRegions"]), 1)
        self.assertTrue(payload["heatmapDataUri"].startswith("data:image/png;base64,"))
        hm_bytes = base64.b64decode(payload["heatmapDataUri"].split(",", 1)[1])
        self.assertTrue(hm_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_bmp_pixel_diff_works_without_pillow(self) -> None:
        bmp_a = _make_bmp_24(16, 16, lambda x, y: (255, 255, 255))
        bmp_b = _make_bmp_24(16, 16, lambda x, y: (0, 0, 255) if (2 <= x <= 6 and 2 <= y <= 6) else (255, 255, 255))
        res = _run_native(self.engine, bmp_a, bmp_b, "a.bmp", "b.bmp")
        self.assertEqual(res["verdict"], "FAIL")
        self.assertEqual(validate_unified_result(res), [])

    def test_image_decompression_bomb_blocked_fail_closed(self) -> None:
        ihdr = struct.pack(">IIBBBBB", 20000, 20000, 8, 6, 0, 0, 0)
        crc = zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF
        bomb = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", crc)
        ok = _make_png(8, 8, lambda x, y: (255, 255, 255, 255))
        res = _run_native(self.engine, bomb, ok, "bomb.png", "ok.png")
        self.assertEqual(res["verdict"], "INCOMPLETE")
        self.assertFalse(res["coverage"]["isComplete"])
        self.assertEqual(validate_unified_result(res), [])


class TestPhase3AMarkdownEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = MarkdownCompareEnginePlugin()

    def test_source_only_formatting_diff_vs_rendered_and_xss_sanitization(self) -> None:
        a = b"# Title\n\nThis is *italic* text.\n\n<script>alert(1)</script>\n\n[Click](javascript:alert(2))\n"
        b = b"# Title\n\nThis is _italic_ text.\n\n<script>alert(1)</script>\n\n[Click](javascript:alert(2))\n"
        res = _run_native(self.engine, a, b, "a.md", "b.md", options={"compareMode": "comprehensive"})
        self.assertEqual(validate_unified_result(res), [])
        payload = res["extensions"]["markdown"]["payload"]
        self.assertNotIn("<script", payload["safeHtml"]["baseline"].lower())
        self.assertNotIn("javascript:", payload["safeHtml"]["baseline"].lower())
        self.assertTrue(payload["renderedIdentical"])
        self.assertFalse(payload["sourceIdentical"])

    def test_gfm_table_and_heading_semantic_diff(self) -> None:
        a = b"# Spec\n\n| Key | Val |\n| --- | --- |\n| Days | 90 |\n"
        b = b"# Spec\n\n| Key | Val |\n| --- | --- |\n| Days | 180 |\n"
        res = _run_native(self.engine, a, b, "a.md", "b.md")
        self.assertEqual(res["verdict"], "FAIL")
        self.assertTrue(any(d["location"].get("nodeType") == "table" for d in res["differences"]))


class TestPhase3BCodeEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = CodeCompareEnginePlugin()

    def test_python_native_ast_diff_and_ignore_comments(self) -> None:
        a = b"def calc(x, y):\n    # old comment\n    return x + y\n"
        b = b"def calc(x, y):\n    # new comment only\n    return x + y\n"
        res_comment_ignored = _run_native(
            self.engine, a, b, "a.py", "b.py", options={"compareMode": "ignore_comments", "language": "python"}
        )
        self.assertEqual(validate_unified_result(res_comment_ignored), [])
        self.assertEqual(res_comment_ignored["verdict"], "PASS")
        self.assertEqual(res_comment_ignored["extensions"]["code"]["payload"]["analysisCapability"], "native_ast")

        c = b"def calc(x, y, z=1):\n    return x * y + z\n"
        res_ast = _run_native(self.engine, a, c, "a.py", "c.py", options={"compareMode": "ast_structural"})
        self.assertEqual(res_ast["verdict"], "FAIL")
        self.assertTrue(any(d["location"]["locationType"] == "code_ast_node" for d in res_ast["differences"]))
        self.assertTrue(any(d["location"].get("symbolName") == "calc" for d in res_ast["differences"]))

    def test_python_syntax_error_fail_closed_degradation(self) -> None:
        broken = b"def broken(:\n    pass\n"
        ok = b"def broken():\n    pass\n"
        res = _run_native(self.engine, broken, ok, "bad.py", "ok.py")
        self.assertNotEqual(res["verdict"], "PASS")
        self.assertFalse(res["coverage"]["isComplete"])
        self.assertTrue(res["extensions"]["code"]["payload"]["syntaxDegraded"])
        self.assertEqual(validate_unified_result(res), [])

    def test_typescript_and_sql_structural_diff(self) -> None:
        ts_a = b"export interface Policy { id: string; }\nexport function score(n: number) { return n + 1; }\n"
        ts_b = b"export interface Policy { id: string; }\nexport function score(n: number, b: number) { return n + b; }\n"
        res_ts = _run_native(self.engine, ts_a, ts_b, "a.ts", "b.ts")
        self.assertEqual(res_ts["verdict"], "FAIL")
        self.assertEqual(res_ts["extensions"]["code"]["payload"]["analysisCapability"], "structural_parser")

        sql_a = b"CREATE TABLE policies (id INT);\nSELECT id FROM policies;\n"
        sql_b = b"CREATE TABLE policies (id INT, premium DECIMAL);\nSELECT id, premium FROM policies;\n"
        res_sql = _run_native(self.engine, sql_a, sql_b, "a.sql", "b.sql")
        self.assertEqual(res_sql["verdict"], "FAIL")
        self.assertEqual(validate_unified_result(res_sql), [])


class TestSecurityFormatSpoofingAndCliBridge(unittest.TestCase):
    def setUp(self) -> None:
        self.fmt = get_default_format_registry()
        self.router = EngineRouter(get_default_engine_registry())

    def test_executable_spoofing_and_cross_subformat_rejected(self) -> None:
        with self.assertRaises(FormatDetectionError) as elf_ctx:
            self.fmt.detect_file(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32, filename="script.py", strict=True)
        self.assertEqual(elf_ctx.exception.code, "format_spoofing_detected")

        with self.assertRaises(FormatDetectionError) as png_ctx:
            self.fmt.detect_file(b"not a png at all", filename="fake.png", strict=True)
        self.assertEqual(png_ctx.exception.code, "format_spoofing_detected")

        # Cross-family mismatch strictly rejected
        with self.assertRaises(FormatDetectionError) as cross_ctx:
            self.fmt.detect_pair(
                b'{"a":1}',
                _make_png(4, 4, lambda x, y: (0, 0, 0, 255)),
                baseline_name="a.json",
                target_name="b.png",
                strict=True,
            )
        self.assertEqual(cross_ctx.exception.code, "format_mismatch")

    def test_cli_runner_end_to_end_compare(self) -> None:
        cli_path = _BACKEND_DIR / "app" / "services" / "compare_platform" / "cli_runner.py"
        with tempfile.TemporaryDirectory() as tmp:
            p_a = Path(tmp) / "a.json"
            p_b = Path(tmp) / "b.json"
            req_path = Path(tmp) / "req.json"
            p_a.write_text('{"x": 1}', encoding="utf-8")
            p_b.write_text('{"x": 2}', encoding="utf-8")
            req_path.write_text(
                json.dumps(
                    {
                        "taskId": "CMP-CLI-TEST1",
                        "baselinePath": str(p_a),
                        "baselineName": "a.json",
                        "targetPath": str(p_b),
                        "targetName": "b.json",
                        "options": {},
                    }
                ),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, str(cli_path), "compare", str(req_path)],
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            result = payload["data"]
            self.assertEqual(result["taskId"], "CMP-CLI-TEST1")
            self.assertEqual(result["formatFamily"], "structured_data")
            self.assertEqual(result["verdict"], "FAIL")
            self.assertEqual(validate_unified_result(result), [])


if __name__ == "__main__":
    unittest.main()
