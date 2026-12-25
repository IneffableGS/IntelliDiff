"""Exact quantitative metrics & resource telemetry for Document AI Benchmark (Phase 4A).

Pure Python stdlib (zero extra wheels):
- Character Error Rate (CER)
- Field Recognition Accuracy
- Numeric & Monetary Recognition Accuracy
- Table Structure & Cell Accuracy
- Diff Detection Precision / Recall / F1 / Miss Rate / False Positive Rate
- Difficult-Page Routing Precision / Recall / F1
- AI Call Coverage, Wasted Call Rate, Evidence Gain per Call
- Process CPU time, RSS memory & Linux Swap telemetry
"""

from __future__ import annotations

import ctypes
import os
import re
import time
from typing import Any

from app.services.document_ai.strategy.insurance_domain import extract_critical_numeric_tokens

_WS_COLLAPSE_RE = re.compile(r"\s+")


def _norm_chars(text: str) -> str:
    return _WS_COLLAPSE_RE.sub("", str(text or "").strip()).lower()


def levenshtein_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def compute_cer(reference_text: str, hypothesis_text: str) -> float:
    """Compute Character Error Rate = edit_distance(ref, hyp) / max(1, len(ref))."""
    ref = _norm_chars(reference_text)
    hyp = _norm_chars(hypothesis_text)
    if not ref:
        return 0.0 if not hyp else 1.0
    dist = levenshtein_distance(ref, hyp)
    return round(dist / float(len(ref)), 4)


def compute_field_accuracy(
    expected_fields: dict[str, str],
    observed_text_or_fields: str | dict[str, str],
) -> dict[str, Any]:
    """Compute core field recognition accuracy against ground-truth field values."""
    if not expected_fields:
        return {"total": 0, "matched": 0, "accuracy": 1.0, "misses": []}
    matched = 0
    misses: list[str] = []
    if isinstance(observed_text_or_fields, dict):
        for k, exp_val in expected_fields.items():
            obs_val = observed_text_or_fields.get(k, "")
            if _norm_chars(exp_val) and _norm_chars(exp_val) == _norm_chars(obs_val):
                matched += 1
            else:
                misses.append(k)
    else:
        obs_norm = _norm_chars(observed_text_or_fields)
        for k, exp_val in expected_fields.items():
            exp_norm = _norm_chars(exp_val)
            if exp_norm and exp_norm in obs_norm:
                matched += 1
            else:
                misses.append(k)
    total = len(expected_fields)
    return {
        "total": total,
        "matched": matched,
        "accuracy": round(matched / float(total), 4),
        "misses": misses,
    }


def compute_numeric_accuracy(
    expected_numeric_tokens: list[str],
    observed_text: str,
) -> dict[str, Any]:
    """Compute exact numeric/monetary/percentage/unit token recall & accuracy."""
    expected_norm = [t for tok in expected_numeric_tokens for t in extract_critical_numeric_tokens(tok)]
    if not expected_norm:
        return {"total": 0, "matched": 0, "accuracy": 1.0, "missingTokens": []}

    obs_tokens = extract_critical_numeric_tokens(observed_text)
    obs_counts: dict[str, int] = {}
    for t in obs_tokens:
        obs_counts[t] = obs_counts.get(t, 0) + 1

    matched = 0
    missing: list[str] = []
    for tok in expected_norm:
        if obs_counts.get(tok, 0) > 0:
            obs_counts[tok] -= 1
            matched += 1
        else:
            missing.append(tok)
    total = len(expected_norm)
    return {
        "total": total,
        "matched": matched,
        "accuracy": round(matched / float(total), 4),
        "missingTokens": missing,
    }


def compute_table_cell_accuracy(
    expected_rows: list[list[str]],
    observed_rows: list[list[str]],
) -> dict[str, Any]:
    """Compute cell-level and structural accuracy between expected and observed tables."""
    exp_cells = [
        (r_idx, c_idx, _norm_chars(cell))
        for r_idx, row in enumerate(expected_rows)
        for c_idx, cell in enumerate(row)
        if _norm_chars(cell)
    ]
    if not exp_cells:
        return {"totalCells": 0, "matchedCells": 0, "cellAccuracy": 1.0, "structureMatch": True}

    matched = 0
    for r_idx, c_idx, exp_norm in exp_cells:
        if r_idx < len(observed_rows) and c_idx < len(observed_rows[r_idx]):
            if _norm_chars(observed_rows[r_idx][c_idx]) == exp_norm:
                matched += 1

    structure_match = len(expected_rows) == len(observed_rows) and all(
        len(er) == len(orow) for er, orow in zip(expected_rows, observed_rows)
    )
    total = len(exp_cells)
    return {
        "totalCells": total,
        "matchedCells": matched,
        "cellAccuracy": round(matched / float(total), 4),
        "structureMatch": structure_match,
    }


def compute_diff_detection_metrics(
    expected_diff_keys: set[str],
    detected_diff_keys: set[str],
) -> dict[str, Any]:
    """Compute Precision, Recall, F1, Miss Rate (漏检率), and False Positive Rate (误报率)."""
    tp = len(expected_diff_keys & detected_diff_keys)
    fp = len(detected_diff_keys - expected_diff_keys)
    fn = len(expected_diff_keys - detected_diff_keys)

    if not expected_diff_keys and not detected_diff_keys:
        precision = 1.0
        recall = 1.0
        f1 = 1.0
        miss_rate = 0.0
        fpr = 0.0
    else:
        precision = (tp / float(tp + fp)) if (tp + fp) > 0 else (1.0 if not expected_diff_keys else 0.0)
        recall = (tp / float(tp + fn)) if (tp + fn) > 0 else 1.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        miss_rate = (fn / float(tp + fn)) if (tp + fn) > 0 else 0.0
        fpr = (fp / float(tp + fp)) if (tp + fp) > 0 else 0.0

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "missRate": round(miss_rate, 4),
        "falsePositiveRate": round(fpr, 4),
    }


def compute_routing_metrics(
    expected_difficult_pages: set[int],
    selected_ai_pages: set[int],
    total_pages: int,
) -> dict[str, Any]:
    """Compute difficult-page routing precision/recall/F1, AI coverage & wasted call rate."""
    tp = len(expected_difficult_pages & selected_ai_pages)
    fp = len(selected_ai_pages - expected_difficult_pages)
    fn = len(expected_difficult_pages - selected_ai_pages)

    precision = (tp / float(tp + fp)) if (tp + fp) > 0 else (1.0 if not expected_difficult_pages else 0.0)
    recall = (tp / float(tp + fn)) if (tp + fn) > 0 else 1.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    coverage = (len(selected_ai_pages) / float(total_pages)) if total_pages > 0 else 0.0
    wasted_rate = (fp / float(len(selected_ai_pages))) if selected_ai_pages else 0.0

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "aiCallCoverage": round(coverage, 4),
        "wastedCallRate": round(wasted_rate, 4),
    }


def sample_process_resources() -> dict[str, float]:
    """Sample current process CPU time, RSS (MiB) and Swap (MiB) cross-platform without extra deps."""
    cpu_sec = time.process_time()
    rss_mb = 0.0
    swap_mb = 0.0

    if os.name == "nt":
        try:
            class _PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_uint32),
                    ("PageFaultCount", ctypes.c_uint32),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            # Use isolated WinDLL instances + c_void_p so we NEVER mutate global ctypes.windll.psapi argtypes!
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            handle = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                rss_mb = pmc.WorkingSetSize / (1024.0 * 1024.0)
                swap_mb = max(0.0, (pmc.PagefileUsage - pmc.WorkingSetSize) / (1024.0 * 1024.0))
        except Exception:
            pass
    else:
        try:
            with open("/proc/self/status", "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("VmRSS:"):
                        rss_mb = float(line.split()[1]) / 1024.0
                    elif line.startswith("VmSwap:"):
                        swap_mb = float(line.split()[1]) / 1024.0
        except OSError:
            pass

    return {
        "cpuTimeMs": round(cpu_sec * 1000.0, 2),
        "rssMb": round(rss_mb, 2),
        "swapMb": round(swap_mb, 2),
    }
