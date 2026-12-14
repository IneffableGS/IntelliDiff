"""Engine v3.1 Inspection Ledger & Coverage Contract (L2 Deterministic Layer).

Replaces ad-hoc unweighted module averages and duplicate region penalties with a
traceable, unit-level 10-channel Inspection Ledger (`text`, `tables`, `vectors`,
`stamps`, `images`, `qr`, `visual`, `ocr`, `objects`, `integrity`).

Hard Honesty Invariants:
1. No channel may be marked `verified` if `missingCapabilities` is non-empty,
   `uninspectedUnits > 0`, `partialUnits > 0`, `failedUnits > 0`, or `unknownUnits > 0`.
2. Weighted coverage ratios (`overallRatio`, `contentCoverageRatio`, `pixelCoverageRatio`)
   are descriptive telemetry ONLY and NEVER grant PASS eligibility.
3. Local ROI visual verification is tracked separately from full-page raster verification
   and never masquerades as full-page `verified`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

CONTRACT_VERSION = "coverage-contract-v3.1"

TEN_CHANNELS: tuple[str, ...] = (
    "text",
    "tables",
    "vectors",
    "stamps",
    "images",
    "qr",
    "visual",
    "ocr",
    "objects",
    "integrity",
)

CONTENT_CHANNELS = frozenset({"text", "tables", "vectors", "stamps", "images", "qr", "objects", "integrity"})
PIXEL_CHANNELS = frozenset({"visual"})

# Transparent, documented channel weights for descriptive overallRatio (NEVER used for PASS gating)
CHANNEL_WEIGHTS: dict[str, float] = {
    "text": 0.24,
    "tables": 0.16,
    "visual": 0.16,
    "vectors": 0.08,
    "stamps": 0.06,
    "images": 0.08,
    "qr": 0.06,
    "objects": 0.08,
    "ocr": 0.04,
    "integrity": 0.04,
}


@dataclass
class ChannelReceipt:
    """Execution receipt for a single inspection channel."""

    channel: str
    total_units: int = 0
    verified_consistent_units: int = 0
    verified_diff_units: int = 0
    partial_units: int = 0
    roi_verified_units: int = 0  # local ROI pixel checks (never masquerades as full-page verified)
    not_executed_units: int = 0
    failed_units: int = 0
    unknown_units: int = 0
    not_applicable_confirmed: bool = False
    missing_capabilities: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    legacy_hint: str | None = None

    @property
    def verified_units(self) -> int:
        return self.verified_consistent_units + self.verified_diff_units

    @property
    def uninspected_units(self) -> int:
        return self.not_executed_units + self.failed_units + self.unknown_units

    def derive_contract_status(self) -> tuple[str, str]:
        """Return (contract_outcome, legacy_coverage_state) strictly from execution receipts."""
        if self.failed_units > 0 or self.legacy_hint == "failed":
            return "execution_failed", "failed"
        if self.unknown_units > 0:
            return "presence_unknown", "degraded"
        if self.total_units == 0:
            if self.not_applicable_confirmed or self.legacy_hint in {"not_present", "not_needed"}:
                legacy = self.legacy_hint if self.legacy_hint in {"not_present", "not_needed"} else (
                    "not_needed" if self.channel in {"ocr", "text"} else "not_present"
                )
                return "not_applicable", legacy
            if self.legacy_hint in {"verified", "partial_gm"} and not self.missing_capabilities:
                return ("verified_consistent" if self.legacy_hint == "verified" else "partially_verified"), self.legacy_hint
            if self.legacy_hint in {"skipped_by_mode", "partially_verified", "degraded"}:
                return (
                    "not_executed" if self.legacy_hint == "skipped_by_mode" else "partially_verified",
                    self.legacy_hint,
                )
            return "not_applicable", ("not_needed" if self.channel == "ocr" else "not_present")

        # Hard honesty guardrail: missing capabilities or any partial/ROI/uninspected unit FORBIDS verified
        effective_partial = self.partial_units + self.roi_verified_units
        if self.verified_units == self.total_units and effective_partial == 0 and self.uninspected_units == 0 and not self.missing_capabilities:
            if self.legacy_hint == "partial_gm":
                return "partially_verified", "partial_gm"
            outcome = "verified_with_diffs" if self.verified_diff_units > 0 else "verified_consistent"
            return outcome, "verified"

        if self.verified_units == 0 and effective_partial == 0 and self.not_executed_units > 0:
            return "not_executed", "skipped_by_mode"

        if self.legacy_hint == "degraded":
            return "partially_verified", "degraded"
        return "partially_verified", "partially_verified"

    def unit_coverage_ratio(self) -> float:
        if self.total_units <= 0:
            outcome, legacy = self.derive_contract_status()
            if outcome in {"not_applicable", "verified_consistent", "verified_with_diffs"}:
                return 1.0
            if legacy == "partial_gm":
                return 0.85
            return 0.0
        # Full verified = 1.0, local ROI verified = 0.70, partial = 0.50 (capped at 0.85 if capabilities missing)
        full_score = float(self.verified_units)
        if self.missing_capabilities:
            full_score *= 0.75
        raw = (full_score + 0.70 * float(self.roi_verified_units) + 0.50 * float(self.partial_units)) / float(self.total_units)
        return round(max(0.0, min(1.0, raw)), 4)

    def to_dict(self) -> dict[str, Any]:
        outcome, legacy_status = self.derive_contract_status()
        return {
            "channel": self.channel,
            "status": legacy_status,
            "contractOutcome": outcome,
            "totalUnits": self.total_units,
            "verifiedUnits": self.verified_units,
            "verifiedConsistentUnits": self.verified_consistent_units,
            "verifiedDiffUnits": self.verified_diff_units,
            "partialUnits": self.partial_units,
            "roiVerifiedUnits": self.roi_verified_units,
            "notExecutedUnits": self.not_executed_units,
            "failedUnits": self.failed_units,
            "unknownUnits": self.unknown_units,
            "uninspectedUnits": self.uninspected_units,
            "missingCapabilities": sorted(set(self.missing_capabilities)),
            "coverageRatio": self.unit_coverage_ratio(),
            "notes": list(self.notes),
        }


def deduplicate_uninspected_regions(regions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate uninspected regions by canonical (module, side, page/pair, reason) while upgrading blocking=True."""
    by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    order: list[tuple[Any, ...]] = []
    for reg in regions or []:
        if not isinstance(reg, dict):
            continue
        mod = str(reg.get("module") or "")
        side = str(reg.get("side") or "")
        reason = str(reg.get("reason") or "")
        if side == "pair":
            old_ps = tuple(int(p) for p in (reg.get("oldPages") or ([reg["oldPage"]] if reg.get("oldPage") is not None else [])))
            new_ps = tuple(int(p) for p in (reg.get("newPages") or ([reg["newPage"]] if reg.get("newPage") is not None else [])))
            key = (mod, side, old_ps, new_ps, reason)
        else:
            key = (mod, side, reg.get("page"), reg.get("tableIndex"), reason)
        if key not in by_key:
            by_key[key] = dict(reg)
            order.append(key)
        else:
            if reg.get("blocking"):
                by_key[key]["blocking"] = True
    return [by_key[k] for k in order]


class InspectionLedger:
    """Central Engine v3.1 inspection ledger collecting real execution receipts across all 10 channels."""

    def __init__(self) -> None:
        self._receipts: dict[str, ChannelReceipt] = {
            ch: ChannelReceipt(channel=ch) for ch in TEN_CHANNELS
        }

    def set_receipt(self, receipt: ChannelReceipt) -> None:
        self._receipts[receipt.channel] = receipt

    def get_receipt(self, channel: str) -> ChannelReceipt:
        return self._receipts[channel]

    def build_contract_report(
        self,
        *,
        uninspected_regions: list[dict[str, Any]],
        pass_eligible: bool,
    ) -> dict[str, Any]:
        deduped = deduplicate_uninspected_regions(uninspected_regions)
        channels_out: dict[str, dict[str, Any]] = {}
        by_module: dict[str, str] = {}

        weighted_num = 0.0
        weighted_den = 0.0
        content_num = 0.0
        content_den = 0.0
        pixel_num = 0.0
        pixel_den = 0.0

        total_units_all = 0
        full_verified_all = 0
        partial_verified_all = 0
        uninspected_units_all = 0
        unknown_scope_all = 0

        for ch in TEN_CHANNELS:
            rec = self._receipts[ch]
            d = rec.to_dict()
            channels_out[ch] = d
            by_module[ch] = d["status"]

            # Applicable channels contribute to weighted coverage ratios
            if d["contractOutcome"] != "not_applicable":
                w = CHANNEL_WEIGHTS.get(ch, 0.05)
                ratio = float(d["coverageRatio"])
                weighted_num += w * ratio
                weighted_den += w
                if ch in CONTENT_CHANNELS:
                    content_num += w * ratio
                    content_den += w
                if ch in PIXEL_CHANNELS:
                    pixel_num += w * ratio
                    pixel_den += w

            total_units_all += rec.total_units
            if not rec.missing_capabilities:
                full_verified_all += rec.verified_units
                partial_verified_all += rec.partial_units + rec.roi_verified_units
            else:
                partial_verified_all += rec.verified_units + rec.partial_units + rec.roi_verified_units
            uninspected_units_all += rec.uninspected_units
            unknown_scope_all += rec.unknown_units

        overall_ratio = round(weighted_num / weighted_den, 4) if weighted_den > 0 else 1.0
        content_ratio = round(content_num / content_den, 4) if content_den > 0 else 1.0
        pixel_ratio = round(pixel_num / pixel_den, 4) if pixel_den > 0 else 1.0

        denom_units = max(1, total_units_all)
        full_ratio = round(full_verified_all / denom_units, 4) if total_units_all > 0 else 1.0
        partial_ratio = round(partial_verified_all / denom_units, 4) if total_units_all > 0 else 0.0
        uninsp_ratio = round(uninspected_units_all / denom_units, 4) if total_units_all > 0 else 0.0
        blocking_cnt = sum(1 for r in deduped if r.get("blocking"))

        return {
            "contractVersion": CONTRACT_VERSION,
            "overallRatio": overall_ratio,
            "fullVerifiedRatio": full_ratio,
            "partialVerifiedRatio": partial_ratio,
            "uninspectedRatio": uninsp_ratio,
            "unknownScopeCount": unknown_scope_all,
            "contentCoverageRatio": content_ratio,
            "pixelCoverageRatio": pixel_ratio,
            "passEligible": bool(pass_eligible),
            "passGatingNote": "Weighted ratios are descriptive only; PASS eligibility is strictly governed by Fail-Closed verdict_contract.",
            "byModule": by_module,
            "channels": channels_out,
            "uninspectedRegions": deduped[:200],
            "uninspectedTotalCount": len(deduped),
            "blockingUninspectedCount": blocking_cnt,
        }
