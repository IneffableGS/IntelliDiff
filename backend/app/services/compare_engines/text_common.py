"""Shared Text Decoding, Normalization, Line/Word/Char Diff & Move Detection Engine.

Reused across:
- `text_engine.py` (TXT / LOG plain text)
- `markdown_engine.py` (Markdown source diff)
- `code_engine.py` (Code line/intraline diff)
- `structured_engine.py` (Raw source diff fallback for JSON/XML/YAML/CSV)

Zero external dependencies (Python 3.11 stdlib only).
Preserves original line numbers, column numbers, and character offsets even when
normalization options (whitespace, case, line endings, Unicode NFC/NFKC) are enabled.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

from app.services.compare_platform.cancellation import check_cancelled

MAX_TEXT_BYTES = 20 * 1024 * 1024  # 20 MiB per side
MAX_DIFF_LINES = 25000  # Bounded line cap for responsive O(ND) diff
MAX_PREVIEW_LINES = 6000  # Max aligned rows serialized to frontend viewer

_WORD_TOKEN_RE = re.compile(r"\s+|[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\sA-Za-z0-9_\u4e00-\u9fff]")


@dataclass(frozen=True)
class DecodedText:
    text: str
    encoding: str
    hasBom: bool
    newlineStyle: str  # "LF" | "CRLF" | "CR" | "MIXED" | "NONE"
    hadDecodeErrors: bool
    binarySuspected: bool
    sizeBytes: int
    warnings: list[str] = field(default_factory=list)


def detect_newline_style(text: str) -> str:
    crlf = text.count("\r\n")
    stripped = text.replace("\r\n", "")
    lf = stripped.count("\n")
    cr = stripped.count("\r")
    present = sum(1 for c in (crlf, lf, cr) if c > 0)
    if present == 0:
        return "NONE"
    if present > 1:
        return "MIXED"
    if crlf > 0:
        return "CRLF"
    if lf > 0:
        return "LF"
    return "CR"


def is_likely_binary(data: bytes) -> bool:
    if not data:
        return False
    # UTF-16 BOM is text, not binary
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    sample = data[:8192]
    if b"\x00" in sample:
        return True
    non_text = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return (non_text / max(1, len(sample))) > 0.25


def decode_text_bytes(data: bytes, preferred_encoding: str | None = None) -> DecodedText:
    """Detect encoding & BOM deterministically (UTF-8 BOM, UTF-16, UTF-8, GB18030, GBK, Latin-1)."""
    warnings: list[str] = []
    size = len(data)
    if size == 0:
        return DecodedText(
            text="",
            encoding="utf-8",
            hasBom=False,
            newlineStyle="NONE",
            hadDecodeErrors=False,
            binarySuspected=False,
            sizeBytes=0,
        )

    binary = is_likely_binary(data)

    # 1. Explicit BOM checks
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            txt = data.decode("utf-8-sig")
            return DecodedText(txt, "utf-8-sig", True, detect_newline_style(txt), False, binary, size, warnings)
        except UnicodeDecodeError:
            pass
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            txt = data.decode("utf-16")
            return DecodedText(txt, "utf-16", True, detect_newline_style(txt), False, False, size, warnings)
        except UnicodeDecodeError:
            pass

    # 2. Candidate encoding cascade
    candidates: list[str] = []
    if preferred_encoding:
        candidates.append(preferred_encoding)
    for enc in ("utf-8", "gb18030", "gbk", "utf-16-le", "utf-16-be"):
        if enc not in candidates:
            candidates.append(enc)

    for enc in candidates:
        try:
            txt = data.decode(enc)
            # Avoid false UTF-16 decoding of ASCII/UTF-8 text
            if enc.startswith("utf-16") and "\x00" not in data[:256].decode("latin-1"):
                continue
            return DecodedText(txt, enc, False, detect_newline_style(txt), False, binary, size, warnings)
        except (UnicodeDecodeError, LookupError):
            continue

    # 3. Fallback with replacement characters (triggers Fail-Closed coverage warning)
    txt = data.decode("utf-8", errors="replace")
    warnings.append("文件包含无法无损解码的字节序列，已降级为 UTF-8 替换解码（需人工复核）")
    return DecodedText(txt, "utf-8(lossy)", False, detect_newline_style(txt), True, binary, size, warnings)


@dataclass(frozen=True)
class SourceLine:
    lineNumber: int  # 1-indexed original line number
    raw: str  # original line without line ending
    rawEnding: str  # original line ending ("\r\n", "\n", "\r", or "")
    normalized: str  # normalized form used for matching
    charStart: int  # 0-indexed char offset in decoded text
    charEnd: int  # exclusive char offset (excluding line ending)


def normalize_line_text(
    line: str,
    *,
    unicode_norm: str = "none",
    ignore_whitespace: bool = False,
    ignore_case: bool = False,
) -> str:
    out = line
    if unicode_norm in {"NFC", "NFKC", "NFD", "NFKD"}:
        out = unicodedata.normalize(unicode_norm, out)
    if ignore_whitespace:
        out = re.sub(r"[ \t]+", " ", out).strip()
    if ignore_case:
        out = out.casefold()
    return out


def split_source_lines(
    text: str,
    *,
    unicode_norm: str = "none",
    ignore_whitespace: bool = False,
    ignore_case: bool = False,
    ignore_blank_lines: bool = False,
) -> tuple[list[SourceLine], list[SourceLine]]:
    """Split decoded text into `all_lines` and `active_lines` (filtered if ignore_blank_lines)."""
    all_lines: list[SourceLine] = []
    active_lines: list[SourceLine] = []
    offset = 0
    raw_chunks = text.splitlines(keepends=True)
    for idx, chunk in enumerate(raw_chunks, start=1):
        if chunk.endswith("\r\n"):
            body, ending = chunk[:-2], "\r\n"
        elif chunk.endswith("\n"):
            body, ending = chunk[:-1], "\n"
        elif chunk.endswith("\r"):
            body, ending = chunk[:-1], "\r"
        else:
            body, ending = chunk, ""
        norm = normalize_line_text(
            body,
            unicode_norm=unicode_norm,
            ignore_whitespace=ignore_whitespace,
            ignore_case=ignore_case,
        )
        sl = SourceLine(
            lineNumber=idx,
            raw=body,
            rawEnding=ending,
            normalized=norm,
            charStart=offset,
            charEnd=offset + len(body),
        )
        all_lines.append(sl)
        offset += len(chunk)
        if ignore_blank_lines and not norm.strip():
            continue
        active_lines.append(sl)
    return all_lines, active_lines


def compute_inline_spans(
    baseline_line: str,
    target_line: str,
    *,
    granularity: str = "word",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute character/word-level highlighted spans on a modified line pair."""
    if baseline_line == target_line:
        return [], []
    # Cap very long lines to prevent O(N^2) slowdown on minified lines
    if len(baseline_line) > 2000 or len(target_line) > 2000:
        return (
            [{"start": 0, "end": len(baseline_line), "type": "replace"}],
            [{"start": 0, "end": len(target_line), "type": "replace"}],
        )

    if granularity == "char":
        sm = difflib.SequenceMatcher(a=baseline_line, b=target_line, autojunk=False)
        left_spans: list[dict[str, Any]] = []
        right_spans: list[dict[str, Any]] = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            if i2 > i1:
                left_spans.append({"start": i1, "end": i2, "type": tag})
            if j2 > j1:
                right_spans.append({"start": j1, "end": j2, "type": tag})
        return left_spans, right_spans

    # Word/CJK-aware tokenization preserving exact char offsets
    a_tokens = [(m.start(), m.end(), m.group(0)) for m in _WORD_TOKEN_RE.finditer(baseline_line)]
    b_tokens = [(m.start(), m.end(), m.group(0)) for m in _WORD_TOKEN_RE.finditer(target_line)]
    a_strs = [t[2] for t in a_tokens]
    b_strs = [t[2] for t in b_tokens]
    sm = difflib.SequenceMatcher(a=a_strs, b=b_strs, autojunk=False)

    left_spans = []
    right_spans = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if i2 > i1:
            left_spans.append({"start": a_tokens[i1][0], "end": a_tokens[i2 - 1][1], "type": tag})
        if j2 > j1:
            right_spans.append({"start": b_tokens[j1][0], "end": b_tokens[j2 - 1][1], "type": tag})
    return left_spans, right_spans


def compute_line_diff(
    baseline_text: str,
    target_text: str,
    *,
    unicode_norm: str = "none",
    ignore_whitespace: bool = False,
    ignore_case: bool = False,
    ignore_blank_lines: bool = False,
    inline_granularity: str = "word",
    detect_moves: bool = True,
    max_lines: int = MAX_DIFF_LINES,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Compute aligned line diff, hunks, intraline spans, move links, and duplicate stats."""
    check_cancelled(cancel_check, stage="line_diff_split")
    all_a, active_a = split_source_lines(
        baseline_text,
        unicode_norm=unicode_norm,
        ignore_whitespace=ignore_whitespace,
        ignore_case=ignore_case,
        ignore_blank_lines=ignore_blank_lines,
    )
    all_b, active_b = split_source_lines(
        target_text,
        unicode_norm=unicode_norm,
        ignore_whitespace=ignore_whitespace,
        ignore_case=ignore_case,
        ignore_blank_lines=ignore_blank_lines,
    )

    truncated = False
    if len(active_a) > max_lines or len(active_b) > max_lines:
        truncated = True
        active_a = active_a[:max_lines]
        active_b = active_b[:max_lines]

    seq_a = [ln.normalized for ln in active_a]
    seq_b = [ln.normalized for ln in active_b]

    # Fast O(N) common prefix/suffix trimming to avoid O(N^2) SequenceMatcher cliff on large files
    len_a = len(seq_a)
    len_b = len(seq_b)
    prefix = 0
    min_len = min(len_a, len_b)
    while prefix < min_len and seq_a[prefix] == seq_b[prefix]:
        prefix += 1

    suffix = 0
    max_suffix = min_len - prefix
    while suffix < max_suffix and seq_a[len_a - 1 - suffix] == seq_b[len_b - 1 - suffix]:
        suffix += 1

    mid_a = seq_a[prefix : len_a - suffix]
    mid_b = seq_b[prefix : len_b - suffix]

    opcodes: list[tuple[str, int, int, int, int]] = []
    if prefix > 0:
        opcodes.append(("equal", 0, prefix, 0, prefix))
    check_cancelled(cancel_check, stage="line_diff_match")
    if mid_a or mid_b:
        sm = difflib.SequenceMatcher(a=mid_a, b=mid_b, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            opcodes.append((tag, prefix + i1, prefix + i2, prefix + j1, prefix + j2))
        mid_matches = sum(block.size for block in sm.get_matching_blocks())
    else:
        mid_matches = 0
    check_cancelled(cancel_check, stage="line_diff_align")
    if suffix > 0:
        opcodes.append(("equal", len_a - suffix, len_a, len_b - suffix, len_b))

    total_seq = len_a + len_b
    similarity_ratio = (2.0 * (prefix + mid_matches + suffix) / total_seq) if total_seq > 0 else 1.0

    aligned_rows: list[dict[str, Any]] = []
    hunks: list[dict[str, Any]] = []
    deleted_indices: list[int] = []  # index in aligned_rows
    inserted_indices: list[int] = []

    added_lines = 0
    removed_lines = 0
    modified_lines = 0
    unchanged_lines = 0

    rows_processed = 0
    for tag, i1, i2, j1, j2 in opcodes:
        if cancel_check is not None and (rows_processed & 255) == 0:
            check_cancelled(cancel_check, stage="line_diff_rows")
        if tag == "equal":
            for la, lb in zip(active_a[i1:i2], active_b[j1:j2]):
                rows_processed += 1
                if cancel_check is not None and (rows_processed & 255) == 0:
                    check_cancelled(cancel_check, stage="line_diff_rows")
                unchanged_lines += 1
                aligned_rows.append(
                    {
                        "type": "equal",
                        "baselineLine": la.lineNumber,
                        "targetLine": lb.lineNumber,
                        "baselineText": la.raw,
                        "targetText": lb.raw,
                        "baselineCharStart": la.charStart,
                        "baselineCharEnd": la.charEnd,
                        "targetCharStart": lb.charStart,
                        "targetCharEnd": lb.charEnd,
                        "baselineSpans": [],
                        "targetSpans": [],
                    }
                )
        elif tag == "delete":
            hunk_rows: list[int] = []
            for la in active_a[i1:i2]:
                removed_lines += 1
                row_idx = len(aligned_rows)
                deleted_indices.append(row_idx)
                hunk_rows.append(row_idx)
                aligned_rows.append(
                    {
                        "type": "delete",
                        "baselineLine": la.lineNumber,
                        "targetLine": None,
                        "baselineText": la.raw,
                        "targetText": "",
                        "baselineCharStart": la.charStart,
                        "baselineCharEnd": la.charEnd,
                        "targetCharStart": None,
                        "targetCharEnd": None,
                        "baselineSpans": [{"start": 0, "end": len(la.raw), "type": "delete"}] if la.raw else [],
                        "targetSpans": [],
                    }
                )
            hunks.append(
                {
                    "changeType": "removed",
                    "baselineStart": active_a[i1].lineNumber,
                    "baselineEnd": active_a[i2 - 1].lineNumber,
                    "targetStart": active_b[j1].lineNumber if j1 < len(active_b) else (len(all_b) + 1),
                    "targetEnd": active_b[j1].lineNumber if j1 < len(active_b) else (len(all_b) + 1),
                    "baselineCharStart": active_a[i1].charStart,
                    "baselineCharEnd": active_a[i2 - 1].charEnd,
                    "baselineLines": [ln.raw for ln in active_a[i1:i2]],
                    "targetLines": [],
                    "rowIndices": hunk_rows,
                }
            )
        elif tag == "insert":
            hunk_rows = []
            for lb in active_b[j1:j2]:
                added_lines += 1
                row_idx = len(aligned_rows)
                inserted_indices.append(row_idx)
                hunk_rows.append(row_idx)
                aligned_rows.append(
                    {
                        "type": "insert",
                        "baselineLine": None,
                        "targetLine": lb.lineNumber,
                        "baselineText": "",
                        "targetText": lb.raw,
                        "baselineCharStart": None,
                        "baselineCharEnd": None,
                        "targetCharStart": lb.charStart,
                        "targetCharEnd": lb.charEnd,
                        "baselineSpans": [],
                        "targetSpans": [{"start": 0, "end": len(lb.raw), "type": "insert"}] if lb.raw else [],
                    }
                )
            hunks.append(
                {
                    "changeType": "added",
                    "baselineStart": active_a[i1].lineNumber if i1 < len(active_a) else (len(all_a) + 1),
                    "baselineEnd": active_a[i1].lineNumber if i1 < len(active_a) else (len(all_a) + 1),
                    "targetStart": active_b[j1].lineNumber,
                    "targetEnd": active_b[j2 - 1].lineNumber,
                    "targetCharStart": active_b[j1].charStart,
                    "targetCharEnd": active_b[j2 - 1].charEnd,
                    "baselineLines": [],
                    "targetLines": [ln.raw for ln in active_b[j1:j2]],
                    "rowIndices": hunk_rows,
                }
            )
        elif tag == "replace":
            a_slice = active_a[i1:i2]
            b_slice = active_b[j1:j2]
            paired = min(len(a_slice), len(b_slice))
            hunk_rows = []
            for k in range(paired):
                rows_processed += 1
                if cancel_check is not None and (rows_processed & 255) == 0:
                    check_cancelled(cancel_check, stage="line_diff_replace")
                la = a_slice[k]
                lb = b_slice[k]
                modified_lines += 1
                l_spans, r_spans = compute_inline_spans(la.raw, lb.raw, granularity=inline_granularity)
                row_idx = len(aligned_rows)
                hunk_rows.append(row_idx)
                aligned_rows.append(
                    {
                        "type": "replace",
                        "baselineLine": la.lineNumber,
                        "targetLine": lb.lineNumber,
                        "baselineText": la.raw,
                        "targetText": lb.raw,
                        "baselineCharStart": la.charStart,
                        "baselineCharEnd": la.charEnd,
                        "targetCharStart": lb.charStart,
                        "targetCharEnd": lb.charEnd,
                        "baselineSpans": l_spans,
                        "targetSpans": r_spans,
                    }
                )
            for la in a_slice[paired:]:
                removed_lines += 1
                row_idx = len(aligned_rows)
                deleted_indices.append(row_idx)
                hunk_rows.append(row_idx)
                aligned_rows.append(
                    {
                        "type": "delete",
                        "baselineLine": la.lineNumber,
                        "targetLine": None,
                        "baselineText": la.raw,
                        "targetText": "",
                        "baselineCharStart": la.charStart,
                        "baselineCharEnd": la.charEnd,
                        "targetCharStart": None,
                        "targetCharEnd": None,
                        "baselineSpans": [{"start": 0, "end": len(la.raw), "type": "delete"}] if la.raw else [],
                        "targetSpans": [],
                    }
                )
            for lb in b_slice[paired:]:
                added_lines += 1
                row_idx = len(aligned_rows)
                inserted_indices.append(row_idx)
                hunk_rows.append(row_idx)
                aligned_rows.append(
                    {
                        "type": "insert",
                        "baselineLine": None,
                        "targetLine": lb.lineNumber,
                        "baselineText": "",
                        "targetText": lb.raw,
                        "baselineCharStart": None,
                        "baselineCharEnd": None,
                        "targetCharStart": lb.charStart,
                        "targetCharEnd": lb.charEnd,
                        "baselineSpans": [],
                        "targetSpans": [{"start": 0, "end": len(lb.raw), "type": "insert"}] if lb.raw else [],
                    }
                )
            hunks.append(
                {
                    "changeType": "modified",
                    "baselineStart": a_slice[0].lineNumber,
                    "baselineEnd": a_slice[-1].lineNumber,
                    "targetStart": b_slice[0].lineNumber,
                    "targetEnd": b_slice[-1].lineNumber,
                    "baselineCharStart": a_slice[0].charStart,
                    "baselineCharEnd": a_slice[-1].charEnd,
                    "targetCharStart": b_slice[0].charStart,
                    "targetCharEnd": b_slice[-1].charEnd,
                    "baselineLines": [ln.raw for ln in a_slice],
                    "targetLines": [ln.raw for ln in b_slice],
                    "rowIndices": hunk_rows,
                }
            )

    # Move detection across deleted and inserted rows (exact normalized non-empty lines)
    moves: list[dict[str, Any]] = []
    if detect_moves and deleted_indices and inserted_indices:
        ins_by_norm: dict[str, list[int]] = {}
        for r_idx in inserted_indices:
            txt = normalize_line_text(
                aligned_rows[r_idx]["targetText"],
                unicode_norm=unicode_norm,
                ignore_whitespace=ignore_whitespace,
                ignore_case=ignore_case,
            ).strip()
            if len(txt) < 3:
                continue
            ins_by_norm.setdefault(txt, []).append(r_idx)

        matched_del: set[int] = set()
        matched_ins: set[int] = set()
        for d_idx in deleted_indices:
            txt = normalize_line_text(
                aligned_rows[d_idx]["baselineText"],
                unicode_norm=unicode_norm,
                ignore_whitespace=ignore_whitespace,
                ignore_case=ignore_case,
            ).strip()
            if len(txt) < 3:
                continue
            candidates = ins_by_norm.get(txt)
            if candidates:
                i_idx = candidates.pop(0)
                matched_del.add(d_idx)
                matched_ins.add(i_idx)
                aligned_rows[d_idx]["movedToLine"] = aligned_rows[i_idx]["targetLine"]
                aligned_rows[i_idx]["movedFromLine"] = aligned_rows[d_idx]["baselineLine"]
                moves.append(
                    {
                        "baselineLine": aligned_rows[d_idx]["baselineLine"],
                        "targetLine": aligned_rows[i_idx]["targetLine"],
                        "text": aligned_rows[d_idx]["baselineText"],
                    }
                )

    # Duplicate line statistics (non-empty lines occurring > 1 time)
    def _dup_count(lines: list[SourceLine]) -> int:
        seen: dict[str, int] = {}
        for ln in lines:
            key = ln.normalized.strip()
            if not key:
                continue
            seen[key] = seen.get(key, 0) + 1
        return sum(1 for c in seen.values() if c > 1)

    preview_truncated = len(aligned_rows) > MAX_PREVIEW_LINES
    return {
        "alignedRows": aligned_rows[:MAX_PREVIEW_LINES],
        "previewTruncated": preview_truncated,
        "totalAlignedRows": len(aligned_rows),
        "hunks": hunks,
        "moves": moves,
        "truncated": truncated,
        "stats": {
            "baselineLines": len(all_a),
            "targetLines": len(all_b),
            "addedLines": added_lines,
            "removedLines": removed_lines,
            "modifiedLines": modified_lines,
            "unchangedLines": unchanged_lines,
            "movedLines": len(moves),
            "baselineDuplicateGroups": _dup_count(active_a),
            "targetDuplicateGroups": _dup_count(active_b),
            "similarityRatio": round(similarity_ratio, 4),
        },
    }


def split_paragraphs(text: str) -> list[dict[str, Any]]:
    """Split text into blank-line-delimited paragraphs preserving 1-indexed line ranges."""
    lines = text.splitlines()
    paragraphs: list[dict[str, Any]] = []
    buf: list[str] = []
    start_line = 1
    for idx, ln in enumerate(lines, start=1):
        if not ln.strip():
            if buf:
                paragraphs.append(
                    {
                        "index": len(paragraphs) + 1,
                        "lineStart": start_line,
                        "lineEnd": idx - 1,
                        "text": "\n".join(buf),
                    }
                )
                buf = []
        else:
            if not buf:
                start_line = idx
            buf.append(ln)
    if buf:
        paragraphs.append(
            {
                "index": len(paragraphs) + 1,
                "lineStart": start_line,
                "lineEnd": len(lines),
                "text": "\n".join(buf),
            }
        )
    return paragraphs
