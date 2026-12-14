"""Engine v3.1 Difference-level Ground Truth & Evaluation Protocol (pm-diff-gt-v1.0.0).

Strictly isolated from frozen `backend/tests/ground_truth/` (`gt-v1.0.0`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

SCHEMA_VERSION = "pm-diff-gt-v1.0.0"

DatasetSplit = Literal[
    "dev_regression",
    "controlled_perturbation",
    "real_annotated",
    "frozen_blind_test",
]

SeverityLevel = Literal["critical", "high", "medium", "low"]


@dataclass(frozen=True)
class GroundTruthDiff:
    """Single canonical ground-truth difference entry for 1:1 evaluation."""

    gt_id: str
    category: str  # text | numeric | table_data | formula | graphic | stamp | qr | pdf_object | page_structure | shading
    sub_type: str  # e.g. cell_value_change, white_box_occlusion, text_shading_removed, checkbox_state_changed
    old_content: str = ""
    new_content: str = ""
    expected_change: str = ""
    old_page: int | None = None
    new_page: int | None = None
    old_bbox: tuple[float, float, float, float] | None = None
    new_bbox: tuple[float, float, float, float] | None = None
    key_tokens: tuple[str, ...] = ()
    severity: SeverityLevel = "high"
    must_detect: bool = True
    acceptable_equivalents: tuple[str, ...] = ()  # compatible diffType / evidence.kind values
    expected_coverage_channels: tuple[str, ...] = ()
    expected_verdict: str = "FAIL"  # PASS | FAIL | REVIEW_REQUIRED | INCOMPLETE


@dataclass(frozen=True)
class GroundTruthEvent:
    """Independent Difference-Event-level ground truth entry for 1:1 event evaluation."""

    event_gt_id: str
    event_type: str  # text_change | numeric_change | table_change | formula_change | vector_occlusion | stamp_change | image_change | shading_change | checkbox_change | hyperlink_change | pdf_object_change | qr_change | page_structure_change | visual_residual | graphic_change
    root_cause: str = ""
    old_content: str = ""
    new_content: str = ""
    old_pages: tuple[int, ...] = ()
    new_pages: tuple[int, ...] = ()
    old_bbox: tuple[float, float, float, float] | None = None
    new_bbox: tuple[float, float, float, float] | None = None
    key_tokens: tuple[str, ...] = ()
    min_severity: SeverityLevel = "high"
    must_remain_independent: bool = True  # Must NEVER be merged with any other GroundTruthEvent
    acceptable_event_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class SamplePairSpec:
    """Versioned evaluation sample pair with strict lineage & split separation."""

    sample_id: str
    dataset_split: DatasetSplit
    source_document_id: str  # lineage root; prevents pseudo-replication across derived perturbations
    document_type: str = "product_manual"
    expected_verdict: str = "FAIL"  # PASS | FAIL | REVIEW_REQUIRED | INCOMPLETE
    expected_diffs: tuple[GroundTruthDiff, ...] = ()
    expected_events: tuple[GroundTruthEvent, ...] = ()  # If empty, derived 1:1 from expected_diffs
    expected_page_groups: tuple[tuple[tuple[int, ...], tuple[int, ...]], ...] = ()
    expected_core_checks: dict[str, str] = field(default_factory=dict)  # fieldKey -> expected status
    is_true_negative: bool = False  # True ONLY when genuinely zero substantive differences exist
    description: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
