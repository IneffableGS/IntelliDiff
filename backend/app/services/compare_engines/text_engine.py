"""Plain Text (TXT / LOG) Comparison Engine (`text_v1`).

Capabilities:
- Encoding detection (UTF-8, UTF-8 BOM, UTF-16, GB18030, GBK, fallback with Fail-Closed warning).
- BOM / newline (`LF`/`CRLF`/`CR`/`MIXED`) metadata comparison.
- Strict, Normalized, and Paragraph compare modes.
- Line, word, and character-level inline diff spans with original line/col/char offsets.
- Duplicate-line metrics and moved-line detection.
"""

from __future__ import annotations

import difflib
import time
from typing import Any, Callable

from app.services.compare_platform.cancellation import check_cancelled

from app.services.compare_engines.base_native import (
    NativeCompareEnginePlugin,
    Provenance,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    build_artifact_meta,
    build_unified_result,
    deterministic_confidence,
    make_diff_id,
)
from app.services.compare_engines.text_common import (
    MAX_DIFF_LINES,
    MAX_TEXT_BYTES,
    compute_line_diff,
    decode_text_bytes,
    normalize_line_text,
    split_paragraphs,
)
from app.services.compare_platform.protocol import ComparisonResult
from app.services.compare_platform.registry import (
    EngineCapability,
    EngineRouteError,
    ResourceProfile,
)

ENGINE_ID = "text_v1"
ENGINE_VERSION = "2.0.0"

ALLOWED_COMPARE_MODES = ("strict", "normalized", "paragraph")
ALLOWED_UNICODE_NORMS = ("none", "NFC", "NFKC")
ALLOWED_INLINE_GRANULARITY = ("word", "char")


class TextCompareEnginePlugin(NativeCompareEnginePlugin):
    """Production plain-text comparison engine."""

    def capability(self) -> EngineCapability:
        return EngineCapability(
            engineId=ENGINE_ID,
            engineVersion=ENGINE_VERSION,
            displayName="纯文本专业对比引擎 (TXT / LOG)",
            formatFamilies=("text",),
            resourceProfile=ResourceProfile.LIGHT_INLINE.value,
            supportsAsync=True,
            supportsCancel=True,
            supportsReview=True,
            supportsVisualOverlay=False,
            supportsCoreFieldMatrix=False,
            allowedCompareModes=ALLOWED_COMPARE_MODES,
            allowedDocumentTypes=("auto", "plain_text", "log"),
            extraCapabilities={
                "encodings": ["utf-8", "utf-8-sig", "utf-16", "gb18030", "gbk"],
                "supportsMoveDetection": True,
                "supportsInlineCharDiff": True,
                "supportsParagraphMode": True,
                "maxDiffLines": MAX_DIFF_LINES,
            },
        )

    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = dict(options or {})
        mode = str(opts.get("compareMode") or "strict").strip().lower()
        if mode == "standard":
            mode = "strict"
        if mode not in ALLOWED_COMPARE_MODES:
            raise EngineRouteError(
                "invalid_compare_mode",
                f"TXT 引擎不支持的比对模式：{mode}（允许：{', '.join(ALLOWED_COMPARE_MODES)}）",
                status_code=400,
            )
        unicode_norm = str(opts.get("unicodeNorm") or ("NFC" if mode == "normalized" else "none")).strip()
        if unicode_norm not in ALLOWED_UNICODE_NORMS:
            raise EngineRouteError(
                "invalid_option",
                f"unicodeNorm 无效：{unicode_norm}（允许：none / NFC / NFKC）",
                status_code=400,
            )
        granularity = str(opts.get("inlineGranularity") or "word").strip().lower()
        if granularity not in ALLOWED_INLINE_GRANULARITY:
            raise EngineRouteError(
                "invalid_option",
                f"inlineGranularity 无效：{granularity}（允许：word / char）",
                status_code=400,
            )

        return {
            "compareMode": mode,
            "unicodeNorm": unicode_norm,
            "ignoreWhitespace": bool(opts.get("ignoreWhitespace", mode == "normalized")),
            "ignoreBlankLines": bool(opts.get("ignoreBlankLines", False)),
            "ignoreCase": bool(opts.get("ignoreCase", False)),
            "ignoreLineEndings": bool(opts.get("ignoreLineEndings", mode != "strict")),
            "ignoreBom": bool(opts.get("ignoreBom", mode != "strict")),
            "inlineGranularity": granularity,
            "detectMoves": bool(opts.get("detectMoves", True)),
        }

    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any] | None = None,
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ComparisonResult:
        t0 = time.perf_counter()
        check_cancelled(cancel_check, stage="init")
        opts = self.validate_options(options)
        mode = opts["compareMode"]

        if len(baseline_bytes) > MAX_TEXT_BYTES or len(target_bytes) > MAX_TEXT_BYTES:
            raise EngineRouteError(
                "file_too_large",
                f"文本文件超过单文件大小上限（{MAX_TEXT_BYTES // (1024 * 1024)} MiB）",
                status_code=413,
            )

        dec_a = decode_text_bytes(baseline_bytes)
        dec_b = decode_text_bytes(target_bytes)
        check_cancelled(cancel_check, stage="decode")

        uninspected: list[dict[str, Any]] = []
        limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
        has_blocking_error = False
        error_reasons: list[str] = []

        if dec_a.binarySuspected:
            has_blocking_error = True
            msg = "基准文件疑似包含二进制内容（含 NUL 或高比例控制字节），拒绝作为纯文本静默判定"
            error_reasons.append(msg)
            limitations.append(msg)
            uninspected.append({"side": "baseline", "reason": "binary_content_suspected", "detail": msg})
        if dec_b.binarySuspected:
            has_blocking_error = True
            msg = "目标文件疑似包含二进制内容（含 NUL 或高比例控制字节），拒绝作为纯文本静默判定"
            error_reasons.append(msg)
            limitations.append(msg)
            uninspected.append({"side": "target", "reason": "binary_content_suspected", "detail": msg})

        if dec_a.hadDecodeErrors:
            uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准文件包含无法无损解码的字节"})
        if dec_b.hadDecodeErrors:
            uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标文件包含无法无损解码的字节"})

        line_diff = compute_line_diff(
            dec_a.text,
            dec_b.text,
            unicode_norm=opts["unicodeNorm"],
            ignore_whitespace=opts["ignoreWhitespace"],
            ignore_case=opts["ignoreCase"],
            ignore_blank_lines=opts["ignoreBlankLines"],
            inline_granularity=opts["inlineGranularity"],
            detect_moves=opts["detectMoves"],
            cancel_check=cancel_check,
        )
        check_cancelled(cancel_check, stage="line_diff")

        if line_diff["truncated"]:
            limitations.append(f"文件行数超过单次精算上限（{MAX_DIFF_LINES} 行），超出部分未参与行级对比")
            uninspected.append(
                {
                    "side": "both",
                    "reason": "line_limit_exceeded",
                    "detail": f"仅对比前 {MAX_DIFF_LINES} 行",
                }
            )

        differences: list[UnifiedDifference] = []
        diff_seq = 0

        # 1. Encoding / BOM / Newline differences in strict mode (or as info in normalized mode)
        if dec_a.hasBom != dec_b.hasBom:
            diff_seq += 1
            is_strict = not opts["ignoreBom"]
            did = make_diff_id("txt", diff_seq, "bom")
            differences.append(
                UnifiedDifference(
                    diffId=did,
                    category="encoding",
                    changeType="modified",
                    severity="low" if is_strict else "info",
                    title="BOM 标记差异",
                    description=f"基准文件 BOM={'有' if dec_a.hasBom else '无'}，目标文件 BOM={'有' if dec_b.hasBom else '无'}",
                    baselineValue=f"BOM={dec_a.hasBom} ({dec_a.encoding})",
                    targetValue=f"BOM={dec_b.hasBom} ({dec_b.encoding})",
                    location=UnifiedLocation(side="both", locationType="document", regionLabel="文件头/BOM"),
                    provenance=Provenance(engineId=ENGINE_ID, engineVersion=ENGINE_VERSION, detector="text_encoding", channel="metadata"),
                    confidence=deterministic_confidence(),
                    noiseTier=None if is_strict else "ignorable",
                    evidences=[
                        UnifiedEvidence(
                            evidenceId=f"ev-{did}",
                            evidenceType="metadata",
                            detector="text_encoding",
                            summary="BOM / 编码头比对",
                            baselineSnippet=dec_a.encoding,
                            targetSnippet=dec_b.encoding,
                        )
                    ],
                )
            )

        has_trailing_a = dec_a.text.endswith(("\n", "\r"))
        has_trailing_b = dec_b.text.endswith(("\n", "\r"))
        newline_style_diff = dec_a.newlineStyle != dec_b.newlineStyle and (
            not opts["ignoreLineEndings"] or (dec_a.newlineStyle != "NONE" and dec_b.newlineStyle != "NONE")
        )
        trailing_nl_diff = (
            not opts["ignoreLineEndings"]
            and bool(dec_a.text)
            and bool(dec_b.text)
            and has_trailing_a != has_trailing_b
        )
        if newline_style_diff or trailing_nl_diff:
            diff_seq += 1
            is_strict = not opts["ignoreLineEndings"]
            did = make_diff_id("txt", diff_seq, "newline")
            desc_parts: list[str] = []
            if dec_a.newlineStyle != dec_b.newlineStyle:
                desc_parts.append(f"基准换行符为 {dec_a.newlineStyle}，目标换行符为 {dec_b.newlineStyle}")
            if trailing_nl_diff:
                desc_parts.append(
                    f"文件末尾换行符不一致（基准={'有' if has_trailing_a else '无'}，目标={'有' if has_trailing_b else '无'}）"
                )
            differences.append(
                UnifiedDifference(
                    diffId=did,
                    category="formatting",
                    changeType="modified",
                    severity="low" if is_strict else "info",
                    title="换行符风格/尾换行差异",
                    description="；".join(desc_parts),
                    baselineValue=f"{dec_a.newlineStyle} (trailingNL={has_trailing_a})",
                    targetValue=f"{dec_b.newlineStyle} (trailingNL={has_trailing_b})",
                    location=UnifiedLocation(side="both", locationType="document", regionLabel="换行符"),
                    provenance=Provenance(engineId=ENGINE_ID, engineVersion=ENGINE_VERSION, detector="text_newline", channel="formatting"),
                    confidence=deterministic_confidence(),
                    noiseTier=None if is_strict else "ignorable",
                    evidences=[
                        UnifiedEvidence(
                            evidenceId=f"ev-{did}",
                            evidenceType="metadata",
                            detector="text_newline",
                            summary="换行符及尾换行统计",
                            baselineSnippet=dec_a.newlineStyle,
                            targetSnippet=dec_b.newlineStyle,
                        )
                    ],
                )
            )

        # 2. Paragraph mode diffs or Line-hunk diffs
        if mode == "paragraph":
            paras_a = split_paragraphs(dec_a.text)
            paras_b = split_paragraphs(dec_b.text)
            norm_a = [
                normalize_line_text(
                    p["text"],
                    unicode_norm=opts["unicodeNorm"],
                    ignore_whitespace=opts["ignoreWhitespace"],
                    ignore_case=opts["ignoreCase"],
                )
                for p in paras_a
            ]
            norm_b = [
                normalize_line_text(
                    p["text"],
                    unicode_norm=opts["unicodeNorm"],
                    ignore_whitespace=opts["ignoreWhitespace"],
                    ignore_case=opts["ignoreCase"],
                )
                for p in paras_b
            ]
            sm_p = difflib.SequenceMatcher(a=norm_a, b=norm_b, autojunk=False)
            for tag, i1, i2, j1, j2 in sm_p.get_opcodes():
                if tag == "equal":
                    continue
                diff_seq += 1
                a_chunk = paras_a[i1:i2]
                b_chunk = paras_b[j1:j2]
                old_val = "\n\n".join(p["text"] for p in a_chunk)
                new_val = "\n\n".join(p["text"] for p in b_chunk)
                change_type = {"delete": "removed", "insert": "added", "replace": "modified"}[tag]
                side = "baseline" if tag == "delete" else ("target" if tag == "insert" else "both")
                line_start = a_chunk[0]["lineStart"] if a_chunk else (b_chunk[0]["lineStart"] if b_chunk else 1)
                line_end = a_chunk[-1]["lineEnd"] if a_chunk else (b_chunk[-1]["lineEnd"] if b_chunk else 1)
                did = make_diff_id("txt-para", diff_seq, f"{line_start}:{line_end}:{change_type}")
                differences.append(
                    UnifiedDifference(
                        diffId=did,
                        category="text",
                        changeType=change_type,
                        severity="medium",
                        title=f"段落{ {'added': '新增', 'removed': '删除', 'modified': '修改'}[change_type] }（第 {line_start}–{line_end} 行）",
                        description=f"段落级差异：{len(a_chunk)} 段 -> {len(b_chunk)} 段",
                        baselineValue=old_val[:1200],
                        targetValue=new_val[:1200],
                        location=UnifiedLocation(
                            side=side,
                            locationType="line_range",
                            lineStart=line_start,
                            lineEnd=line_end,
                            regionLabel=f"段落 #{(a_chunk[0]['index'] if a_chunk else b_chunk[0]['index'])}",
                        ),
                        provenance=Provenance(engineId=ENGINE_ID, engineVersion=ENGINE_VERSION, detector="text_paragraph_diff", channel="text"),
                        confidence=deterministic_confidence(),
                        evidences=[
                            UnifiedEvidence(
                                evidenceId=f"ev-{did}",
                                evidenceType="text_snippet",
                                detector="text_paragraph_diff",
                                summary=f"第 {line_start}-{line_end} 行段落变更",
                                baselineSnippet=old_val[:600] or None,
                                targetSnippet=new_val[:600] or None,
                            )
                        ],
                    )
                )
        else:
            # Build map of moved lines so pure moves are clearly annotated
            moved_from = {m["baselineLine"]: m["targetLine"] for m in line_diff["moves"]}
            moved_to = {m["targetLine"]: m["baselineLine"] for m in line_diff["moves"]}

            for hunk in line_diff["hunks"]:
                diff_seq += 1
                ctype = hunk["changeType"]
                b_start, b_end = hunk["baselineStart"], hunk["baselineEnd"]
                t_start, t_end = hunk["targetStart"], hunk["targetEnd"]
                old_val = "\n".join(hunk["baselineLines"])
                new_val = "\n".join(hunk["targetLines"])

                is_move = (
                    (ctype == "removed" and b_start == b_end and b_start in moved_from)
                    or (ctype == "added" and t_start == t_end and t_start in moved_to)
                )
                eff_type = "moved" if is_move else ctype
                label_map = {"added": "新增文本", "removed": "删除文本", "modified": "文本修改", "moved": "文本移动"}
                side = "baseline" if ctype == "removed" else ("target" if ctype == "added" else "both")
                loc_start = b_start if side != "target" else t_start
                loc_end = b_end if side != "target" else t_end
                desc = (
                    f"基准第 {b_start}–{b_end} 行 -> 目标第 {t_start}–{t_end} 行"
                    if not is_move
                    else (
                        f"内容从第 {b_start} 行移动至第 {moved_from[b_start]} 行"
                        if b_start in moved_from
                        else f"内容从第 {moved_to[t_start]} 行移动至此（第 {t_start} 行）"
                    )
                )
                did = make_diff_id("txt", diff_seq, f"{b_start}:{t_start}:{eff_type}")
                differences.append(
                    UnifiedDifference(
                        diffId=did,
                        category="move" if is_move else "text",
                        changeType=eff_type,
                        severity="low" if is_move else "medium",
                        title=f"{label_map[eff_type]}（第 {loc_start}" + (f"–{loc_end}" if loc_end != loc_start else "") + " 行）",
                        description=desc,
                        baselineValue=old_val[:1200],
                        targetValue=new_val[:1200],
                        location=UnifiedLocation(
                            side=side,
                            locationType="line_range",
                            lineStart=loc_start,
                            lineEnd=loc_end,
                            charStart=hunk.get("baselineCharStart") if side != "target" else hunk.get("targetCharStart"),
                            charEnd=hunk.get("baselineCharEnd") if side != "target" else hunk.get("targetCharEnd"),
                            regionLabel=f"基准 L{b_start}-L{b_end} / 目标 L{t_start}-L{t_end}",
                        ),
                        provenance=Provenance(
                            engineId=ENGINE_ID,
                            engineVersion=ENGINE_VERSION,
                            detector="text_move_detector" if is_move else "text_line_diff",
                            channel="text",
                        ),
                        confidence=deterministic_confidence(),
                        evidences=[
                            UnifiedEvidence(
                                evidenceId=f"ev-{did}",
                                evidenceType="text_snippet",
                                detector="text_line_diff",
                                summary=desc,
                                baselineSnippet=old_val[:500] or None,
                                targetSnippet=new_val[:500] or None,
                                metadata={"rowIndices": hunk["rowIndices"][:20]},
                            )
                        ],
                        extension={
                            "baselineLineStart": b_start,
                            "baselineLineEnd": b_end,
                            "targetLineStart": t_start,
                            "targetLineEnd": t_end,
                            "rowIndices": hunk["rowIndices"][:50],
                        },
                    )
                )

        is_complete = (not uninspected) and (not has_blocking_error)
        completeness = "incomplete" if has_blocking_error else ("complete" if is_complete else "partial")
        total_lines = max(line_diff["stats"]["baselineLines"], line_diff["stats"]["targetLines"])
        inspected_lines = 0 if has_blocking_error else min(total_lines, MAX_DIFF_LINES)

        coverage = UnifiedCoverageLedger(
            completeness=completeness,
            isComplete=is_complete,
            inspectedUnits=inspected_lines,
            totalUnits=total_lines,
            uninspectedRegions=uninspected,
            channels={
                "encoding": {"baseline": dec_a.encoding, "target": dec_b.encoding},
                "newline": {"baseline": dec_a.newlineStyle, "target": dec_b.newlineStyle},
                "lineDiff": "blocked" if has_blocking_error else ("complete" if not line_diff["truncated"] else "partial"),
            },
            limitations=limitations,
        )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        return build_unified_result(
            task_id=task_id,
            format_family="text",
            engine_id=ENGINE_ID,
            engine_version=ENGINE_VERSION,
            baseline_artifact=build_artifact_meta(
                baseline_name,
                baseline_bytes,
                mime="text/plain",
                extra={"encoding": dec_a.encoding, "hasBom": dec_a.hasBom, "newlineStyle": dec_a.newlineStyle, "lineCount": line_diff["stats"]["baselineLines"]},
            ),
            target_artifact=build_artifact_meta(
                target_name,
                target_bytes,
                mime="text/plain",
                extra={"encoding": dec_b.encoding, "hasBom": dec_b.hasBom, "newlineStyle": dec_b.newlineStyle, "lineCount": line_diff["stats"]["targetLines"]},
            ),
            differences=differences,
            coverage=coverage,
            extension_payload={
                "compareMode": mode,
                "options": opts,
                "encoding": {
                    "baseline": dec_a.encoding,
                    "target": dec_b.encoding,
                    "baselineBom": dec_a.hasBom,
                    "targetBom": dec_b.hasBom,
                    "baselineNewline": dec_a.newlineStyle,
                    "targetNewline": dec_b.newlineStyle,
                },
                "stats": line_diff["stats"],
                "moves": line_diff["moves"][:200],
                "alignedRows": [] if has_blocking_error else line_diff["alignedRows"],
                "previewTruncated": line_diff["previewTruncated"],
                "totalAlignedRows": line_diff["totalAlignedRows"],
            },
            detector_name="text_line_diff",
            channel="text",
            has_blocking_error=has_blocking_error,
            error_message="；".join(error_reasons),
            extra_summary={"compareMode": mode, "stats": line_diff["stats"]},
            elapsed_ms=elapsed_ms,
        )
