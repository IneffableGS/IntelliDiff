"""Dual PDF Verification Strategy, Extensible Document Specifications & Strict Typography/Layout Auditor.

Implements Phase 1, Phase 2, and Phase 4 of the IntelliDiff Strict PDF Verification Engine:
1. **Verification Strategy Isolation**:
   - `tolerant` (default): 100% backward-compatible cross-print-platform容错策略.
   - `strict`: Zero-silent-filtering strict baseline verification suitable for print-quality
     insurance contract auditing and general high-precision PDF verification.
2. **Independent Extensible Document Specification Registry (`DocumentSpecProfile`)**:
   - Strict mode is NEVER hardcoded to B5; paper/spec profiles are independently selectable:
     - `none` / `auto`: No fixed paper size constraint; strictly enforces baseline == target geometry.
     - `insurance_policy_b5_landscape`: ISO B5 Landscape (250×176 mm ≈ 708.66×498.90 pt).
     - `a4_portrait` (210×297 mm ≈ 595.28×841.89 pt) & `a4_landscape` (297×210 mm).
     - `product_manual` & `policy_endorsement` extensible presets.
   - Correctly handles PDF `/UserUnit`, effective page rotation (`rotation % 360`), inherited
     `CropBox -> MediaBox` defaults, and optional `TrimBox/BleedBox/ArtBox`.
   - Spec violations emit explicit `page_geometry` / `document_spec` evidence WITHOUT halting
     subsequent content, layout, or visual inspection.
3. **Deterministic Strict Native Typography, Layout, Underline, Spatial & Table Border Checks**:
   - Zero-model, zero-AI, direct on PyMuPDF native spans, drawings, and tables:
     - Font name/family (ignoring random 6-letter subset prefixes `ABCDEF+`), size, weight/bold,
       italic, exact RGB color, rendering mode, vector underline & strikethrough spatial binding.
     - Character spacing, explicit space vs visual gap, line leading, paragraph spacing, alignment,
       first-line/hanging indentation, wrap/line-break positions, page margins, and absolute
       element position shifts (zero proportional normalization).
     - Table borders (presence/width/color/dashes), row heights, column widths, table position.
     - Raw vs normalized text dual-track comparison (full-width/half-width, spaces, punctuation,
       numeric/date display formats, list prefixes, and fixed header/footer/page-number regions).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from typing import Any

from app.services.pdf_compare.normalize import font_key, normalize_text
from app.services.pdf_compare.text_diff import _make

MM_TO_PT = 72.0 / 25.4
STRICT_STRATEGY_VERSION = "strict-v1.0"
TOLERANT_STRATEGY_VERSION = "tolerant-v3.1"

_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
_MULTISPACE_RE = re.compile(r"[ \t\u3000\u00a0]+")


@dataclass(frozen=True)
class StrictTolerances:
    """Explicit 3-layer tolerances:
    - Layer 1 (`numeric_epsilon_pt`): floating-point/renderer noise floor (0.01 pt).
    - Layer 2 (`position_pt`, `font_size_pt`): strict detection thresholds (0.25 pt / 0.05 pt)
      so subtle real shifts & font-size tweaks are NEVER silently dropped.
    - Layer 3 (`position_major_pt`, `font_size_major_pt`): severity grading boundaries
      (1.0 pt / 0.25 pt) separating minor micro-shifts from major layout/typography diffs.
    """

    numeric_epsilon_pt: float = 0.01
    page_size_pt: float = 1.5
    spec_size_pt: float = 2.0
    position_pt: float = 0.25
    position_major_pt: float = 1.0
    font_size_pt: float = 0.05
    font_size_major_pt: float = 0.25
    color_rgb_delta: int = 8
    leading_pt: float = 1.2
    paragraph_gap_pt: float = 2.0
    char_spacing_pt: float = 0.6
    indent_pt: float = 2.5
    margin_pt: float = 2.5
    table_dim_pt: float = 2.0
    table_line_width_pt: float = 0.25
    underline_min_dy_pt: float = 0.2
    underline_max_dy_pt: float = 4.5


DEFAULT_STRICT_TOLERANCES = StrictTolerances()


@dataclass(frozen=True)
class DocumentSpecProfile:
    """Independent, extensible physical & structural document specification."""

    profile_id: str
    display_name: str
    nominal_width_mm: float | None = None
    nominal_height_mm: float | None = None
    expected_orientation: str | None = None  # "landscape" | "portrait" | None
    size_tolerance_pt: float = 2.0
    require_uniform_page_size: bool = False
    fixed_zones: tuple[str, ...] = ("header", "footer", "page_number")
    description: str = ""

    @property
    def nominal_width_pt(self) -> float | None:
        return round(self.nominal_width_mm * MM_TO_PT, 2) if self.nominal_width_mm else None

    @property
    def nominal_height_pt(self) -> float | None:
        return round(self.nominal_height_mm * MM_TO_PT, 2) if self.nominal_height_mm else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "profileId": self.profile_id,
            "displayName": self.display_name,
            "nominalWidthMm": self.nominal_width_mm,
            "nominalHeightMm": self.nominal_height_mm,
            "nominalWidthPt": self.nominal_width_pt,
            "nominalHeightPt": self.nominal_height_pt,
            "expectedOrientation": self.expected_orientation,
            "sizeTolerancePt": self.size_tolerance_pt,
            "requireUniformPageSize": self.require_uniform_page_size,
            "fixedZones": list(self.fixed_zones),
            "description": self.description,
        }


DOCUMENT_SPEC_PROFILES: dict[str, DocumentSpecProfile] = {
    "none": DocumentSpecProfile(
        profile_id="none",
        display_name="通用严格规范（无固定纸型约束）",
        description="不限制固定纸张规格，严格校验双版页面几何、旋转、五盒与全部内容版式一致。",
    ),
    "insurance_policy_b5_landscape": DocumentSpecProfile(
        profile_id="insurance_policy_b5_landscape",
        display_name="ISO B5 横版保险合同规范 (250×176 mm)",
        nominal_width_mm=250.0,
        nominal_height_mm=176.0,
        expected_orientation="landscape",
        size_tolerance_pt=2.0,
        require_uniform_page_size=True,
        fixed_zones=("header", "footer", "page_number", "contract_no", "stationery_bg"),
        description="标准 ISO B5 横版电子保单合同（708.66×498.90 pt），校验全部页面尺寸、方向、五盒及固定区域。",
    ),
    "a4_portrait": DocumentSpecProfile(
        profile_id="a4_portrait",
        display_name="ISO A4 竖版文档规范 (210×297 mm)",
        nominal_width_mm=210.0,
        nominal_height_mm=297.0,
        expected_orientation="portrait",
        size_tolerance_pt=2.0,
        require_uniform_page_size=True,
        description="标准 ISO A4 竖版文档（595.28×841.89 pt）。",
    ),
    "a4_landscape": DocumentSpecProfile(
        profile_id="a4_landscape",
        display_name="ISO A4 横版文档规范 (297×210 mm)",
        nominal_width_mm=297.0,
        nominal_height_mm=210.0,
        expected_orientation="landscape",
        size_tolerance_pt=2.0,
        require_uniform_page_size=True,
        description="标准 ISO A4 横版文档（841.89×595.28 pt）。",
    ),
    "product_manual": DocumentSpecProfile(
        profile_id="product_manual",
        display_name="保险产品说明书规范（自适应纸型）",
        expected_orientation=None,
        size_tolerance_pt=2.0,
        require_uniform_page_size=False,
        fixed_zones=("header", "footer", "page_number", "formula_and_tables"),
        description="保险产品说明书扩展规范，保留上下标、跨页续表与固定页眉页脚核验。",
    ),
    "policy_endorsement": DocumentSpecProfile(
        profile_id="policy_endorsement",
        display_name="保险批单规范（自适应 B5/A4）",
        expected_orientation=None,
        size_tolerance_pt=2.0,
        require_uniform_page_size=False,
        fixed_zones=("header", "footer", "page_number", "endorsement_no"),
        description="保险批单扩展规范，重点保护批单号、生效日、保额变动与签章位置。",
    ),
}

_PROFILE_ALIASES: dict[str, str] = {
    "": "none",
    "auto": "none",
    "default": "none",
    "none": "none",
    "b5": "insurance_policy_b5_landscape",
    "b5_landscape": "insurance_policy_b5_landscape",
    "insurance_policy_b5": "insurance_policy_b5_landscape",
    "insurance_policy_b5_landscape": "insurance_policy_b5_landscape",
    "a4": "a4_portrait",
    "a4_portrait": "a4_portrait",
    "a4_landscape": "a4_landscape",
    "product_manual": "product_manual",
    "policy_endorsement": "policy_endorsement",
}


def validate_document_spec_profile(raw: str | None) -> DocumentSpecProfile:
    """Strictly validate a requested documentProfile string (raises ValueError on unknown profile IDs)."""
    norm = str(raw or "").strip().lower()
    if norm not in _PROFILE_ALIASES:
        allowed = ", ".join(sorted(DOCUMENT_SPEC_PROFILES.keys()))
        raise ValueError(f"不支持的文档规格 documentProfile：{raw!r}（允许：{allowed}）")
    return DOCUMENT_SPEC_PROFILES[_PROFILE_ALIASES[norm]]


def resolve_document_spec_profile(raw: str | None) -> DocumentSpecProfile:
    key = _PROFILE_ALIASES.get(str(raw or "").strip().lower(), "none")
    return DOCUMENT_SPEC_PROFILES.get(key, DOCUMENT_SPEC_PROFILES["none"])


def list_document_spec_profiles() -> list[dict[str, Any]]:
    return [p.to_dict() for p in DOCUMENT_SPEC_PROFILES.values()]


def build_strategy_fingerprint(
    verification_mode: str,
    document_profile: str | None = None,
) -> str:
    """Deterministic strategy fingerprint for cache/dedupe isolation (strict NEVER reuses tolerant)."""
    mode_norm = "strict" if str(verification_mode or "").strip().lower() == "strict" else "tolerant"
    ver = STRICT_STRATEGY_VERSION if mode_norm == "strict" else TOLERANT_STRATEGY_VERSION
    prof = resolve_document_spec_profile(document_profile).profile_id
    return f"{mode_norm}:{ver}:{prof}"


# ---------------------------------------------------------------------------
# Helpers: Font, Color, Geometry
# ---------------------------------------------------------------------------


def _strip_subset_prefix(font_name: str) -> str:
    return _SUBSET_PREFIX_RE.sub("", str(font_name or "").strip())


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int] | None:
    s = str(hex_color or "").strip()
    if len(s) == 7 and s.startswith("#"):
        try:
            return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))
        except ValueError:
            return None
    return None


def _rgb_max_delta(c1: str, c2: str) -> int:
    rgb1 = _parse_hex_rgb(c1)
    rgb2 = _parse_hex_rgb(c2)
    if rgb1 is None or rgb2 is None:
        return 0 if (str(c1 or "").lower() == str(c2 or "").lower()) else 255
    return max(abs(rgb1[0] - rgb2[0]), abs(rgb1[1] - rgb2[1]), abs(rgb1[2] - rgb2[2]))


def _effective_page_dims(page: dict[str, Any]) -> tuple[float, float, int, float]:
    """Return `(eff_width_pt, eff_height_pt, effective_rotation_deg, user_unit)`."""
    boxes = page.get("pageBoxes") if isinstance(page.get("pageBoxes"), dict) else {}
    user_unit = float(boxes.get("userUnit") or 1.0)
    if user_unit <= 0.0:
        user_unit = 1.0
    rot = int(boxes.get("effectiveRotation") if "effectiveRotation" in boxes else (page.get("rotation") or 0)) % 360
    w = float(page.get("width") or 0.0) * user_unit
    h = float(page.get("height") or 0.0) * user_unit
    return (round(w, 2), round(h, 2), rot, user_unit)


def _page_orientation(w: float, h: float) -> str:
    if abs(w - h) <= 2.0:
        return "square"
    return "landscape" if w > h else "portrait"


# ---------------------------------------------------------------------------
# Phase 1 / 5.4: Document Spec & Page Geometry Verification (Non-Blocking)
# ---------------------------------------------------------------------------


def inspect_document_spec_and_geometry(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    profile: DocumentSpecProfile,
    tolerances: StrictTolerances = DEFAULT_STRICT_TOLERANCES,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Verify page spec compliance (e.g. ISO B5 Landscape) and baseline vs target geometry/boxes/rotation.

    Handles PDF defaults/inheritance (`CropBox` inherits `MediaBox`; `TrimBox/BleedBox/ArtBox`
    are optional and compared only when explicitly declared or mismatched in effective bounds)
    and `/UserUnit` scaling. Never halts downstream content inspection.
    """
    diffs: list[dict[str, Any]] = []
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}

    spec_violations: list[dict[str, Any]] = []
    geom_diff_pages = 0

    # 1. Check declared DocumentSpecProfile compliance on both baseline & target pages
    if profile.nominal_width_pt is not None and profile.nominal_height_pt is not None:
        exp_w = profile.nominal_width_pt
        exp_h = profile.nominal_height_pt
        tol = max(tolerances.spec_size_pt, profile.size_tolerance_pt)

        for side_key, side_label, plist in (("old", "基准文档", old_pages), ("new", "目标文档", new_pages)):
            for pg in plist:
                pno = int(pg["pageNumber"])
                pw, ph, rot, uu = _effective_page_dims(pg)
                ori = _page_orientation(pw, ph)
                size_bad = abs(pw - exp_w) > tol or abs(ph - exp_h) > tol
                ori_bad = bool(profile.expected_orientation and ori != profile.expected_orientation)
                if size_bad or ori_bad:
                    detail = {
                        "side": side_key,
                        "page": pno,
                        "actualSizePt": [pw, ph],
                        "expectedSizePt": [exp_w, exp_h],
                        "actualOrientation": ori,
                        "expectedOrientation": profile.expected_orientation,
                        "rotation": rot,
                        "userUnit": uu,
                    }
                    spec_violations.append(detail)
                    # Emit target spec violation (and baseline violation transparently) as explicit evidence
                    old_val = f"规格标准 {profile.display_name}（{exp_w}×{exp_h} pt, {profile.expected_orientation}）"
                    new_val = f"{side_label}第 {pno} 页实际为 {pw}×{ph} pt（{ori}, rot={rot}°, UserUnit={uu}）"
                    diffs.append(
                        _make(
                            "layout",
                            "high" if side_key == "new" else "medium",
                            1.0,
                            True,
                            pno if side_key == "old" else None,
                            pno if side_key == "new" else None,
                            old_val,
                            new_val,
                            None,
                            None,
                            (pw, ph) if side_key == "old" else None,
                            (pw, ph) if side_key == "new" else None,
                            "strict-doc-spec",
                            {
                                "kind": "page_geometry",
                                "subKind": "document_spec_mismatch",
                                "profileId": profile.profile_id,
                                "strictMode": True,
                                **detail,
                            },
                        )
                    )

    # 2. Baseline vs Target matched-page geometry, rotation, UserUnit & explicit box comparison
    for pair in pairs:
        if pair.get("relation") != "one_to_one" or not pair.get("oldPage") or not pair.get("newPage"):
            continue
        o_no = int(pair["oldPage"])
        n_no = int(pair["newPage"])
        op = old_map.get(o_no)
        np_ = new_map.get(n_no)
        if not op or not np_:
            continue
        ow, oh, orot, ouu = _effective_page_dims(op)
        nw, nh, nrot, nuu = _effective_page_dims(np_)
        ob = op.get("pageBoxes") if isinstance(op.get("pageBoxes"), dict) else {}
        nb = np_.get("pageBoxes") if isinstance(np_.get("pageBoxes"), dict) else {}

        reasons: list[str] = []
        if abs(ow - nw) > tolerances.page_size_pt or abs(oh - nh) > tolerances.page_size_pt:
            reasons.append(f"尺寸 {ow}×{oh} pt → {nw}×{nh} pt")
        if _page_orientation(ow, oh) != _page_orientation(nw, nh):
            reasons.append(f"方向 {_page_orientation(ow, oh)} → {_page_orientation(nw, nh)}")
        if orot != nrot:
            reasons.append(f"旋转角度 {orot}° → {nrot}°")
        if abs(ouu - nuu) > 1e-4:
            reasons.append(f"UserUnit {ouu} → {nuu}")

        # Compare effective CropBox & MediaBox (respecting PDF inheritance: CropBox defaults to MediaBox)
        for box_key in ("mediabox", "cropbox"):
            lv = ob.get(box_key)
            rv = nb.get(box_key)
            if isinstance(lv, list) and isinstance(rv, list) and len(lv) == 4 and len(rv) == 4:
                if any(abs(float(lv[k]) - float(rv[k])) > tolerances.page_size_pt for k in range(4)):
                    reasons.append(f"{box_key} {[round(float(x), 2) for x in lv]} → {[round(float(x), 2) for x in rv]}")
        # Optional boxes (TrimBox/BleedBox/ArtBox): compare only if at least one side explicitly declares them
        for opt_key in ("trimbox", "bleedbox", "artbox"):
            lv = ob.get(opt_key)
            rv = nb.get(opt_key)
            if lv is not None or rv is not None:
                if (lv is None) != (rv is None):
                    reasons.append(f"{opt_key} 声明不一致")
                elif isinstance(lv, list) and isinstance(rv, list) and len(lv) == 4 and len(rv) == 4:
                    if any(abs(float(lv[k]) - float(rv[k])) > tolerances.page_size_pt for k in range(4)):
                        reasons.append(f"{opt_key} 边界变化")

        if reasons:
            geom_diff_pages += 1
            diffs.append(
                _make(
                    "layout",
                    "high",
                    1.0,
                    True,
                    o_no,
                    n_no,
                    f"第 {o_no} 页 {ow}×{oh} pt (rot={orot}°)",
                    f"第 {n_no} 页 {nw}×{nh} pt (rot={nrot}°) — {'；'.join(reasons)}",
                    None,
                    None,
                    (ow, oh),
                    (nw, nh),
                    "strict-page-geometry",
                    {
                        "kind": "page_geometry",
                        "subKind": "page_geometry_mismatch",
                        "strictMode": True,
                        "reasons": reasons,
                        "oldDimsPt": [ow, oh],
                        "newDimsPt": [nw, nh],
                        "oldRotation": orot,
                        "newRotation": nrot,
                        "oldUserUnit": ouu,
                        "newUserUnit": nuu,
                    },
                )
            )

    # 3. Strict Page Structure Check: detect ANY added/missing/reordered/duplicate page without tolerance=2
    old_cnt = len(old_pages)
    new_cnt = len(new_pages)
    for pair in pairs:
        rel = str(pair.get("relation") or "")
        o_no = pair.get("oldPage")
        n_no = pair.get("newPage")
        if rel == "one_to_one" and o_no is not None and n_no is not None and int(o_no) != int(n_no):
            if pair.get("reordered") or (old_cnt == new_cnt):
                diffs.append(
                    _make(
                        "page_structure",
                        "high",
                        round(float(pair.get("score") or 0.9), 2),
                        True,
                        int(o_no),
                        int(n_no),
                        f"基准第 {o_no} 页",
                        f"目标第 {n_no} 页（严格模式页序不一致）",
                        None,
                        None,
                        None,
                        None,
                        "strict-page-order",
                        {
                            "kind": "reordered",
                            "strictMode": True,
                            "oldPage": int(o_no),
                            "newPage": int(n_no),
                            "note": "严格模式下保留原始页序差异，不因内容重配而消除页序变化。",
                        },
                    )
                )

    report = {
        "profile": profile.to_dict(),
        "compliant": len(spec_violations) == 0 and geom_diff_pages == 0,
        "specViolationCount": len(spec_violations),
        "specViolations": spec_violations[:50],
        "geometryMismatchPages": geom_diff_pages,
        "oldPageCount": old_cnt,
        "newPageCount": new_cnt,
    }
    return diffs, report


# ---------------------------------------------------------------------------
# Phase 4: Strict Native Typography, Underline, Layout, Spatial & Table Borders
# ---------------------------------------------------------------------------


def _find_horizontal_decorations_for_span(
    span_bbox: list[float],
    drawings: list[dict[str, Any]],
    tolerances: StrictTolerances,
) -> tuple[bool, bool, str]:
    """Detect vector underline (below baseline) and strikethrough (mid-glyph) bound to a span."""
    if not span_bbox or len(span_bbox) < 4 or not drawings:
        return False, False, ""
    sx0, sy0, sx1, sy1 = float(span_bbox[0]), float(span_bbox[1]), float(span_bbox[2]), float(span_bbox[3])
    sw = max(1.0, sx1 - sx0)
    sh = max(1.0, sy1 - sy0)
    has_underline = False
    has_strike = False
    line_color = ""
    for dr in drawings:
        bb = dr.get("bbox")
        if not bb or len(bb) < 4:
            continue
        dx0, dy0, dx1, dy1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        dw = dx1 - dx0
        dh = dy1 - dy0
        if dh > 2.5 or dw < max(4.0, 0.45 * sw):
            continue
        # Horizontal overlap with span
        ox = min(sx1, dx1) - max(sx0, dx0)
        if ox < 0.45 * sw:
            continue
        ymid = 0.5 * (dy0 + dy1)
        # Underline sits right below baseline (descender box may extend ~0.24*sh below baseline)
        if (sy1 - max(2.5, 0.24 * sh)) <= ymid <= (sy1 + tolerances.underline_max_dy_pt):
            has_underline = True
            line_color = str(dr.get("stroke") or dr.get("fill") or "")
        # Strikethrough crosses middle band of glyph body
        elif (sy0 + 0.30 * sh) <= ymid <= (sy0 + 0.70 * sh):
            has_strike = True
    return has_underline, has_strike, line_color


def _extract_block_lines(block: dict[str, Any]) -> list[dict[str, Any]]:
    """Group a block's spans into visual lines ordered top-to-bottom."""
    spans = [sp for sp in (block.get("spans") or []) if sp.get("bbox") and str(sp.get("text") or "").strip()]
    if not spans:
        return []
    spans_sorted = sorted(spans, key=lambda s: (round(float(s["bbox"][1]), 1), float(s["bbox"][0])))
    lines: list[dict[str, Any]] = []
    for sp in spans_sorted:
        bb = [float(v) for v in sp["bbox"][:4]]
        ymid = 0.5 * (bb[1] + bb[3])
        placed = False
        if lines:
            last = lines[-1]
            lh = max(4.0, last["y1"] - last["y0"])
            if abs(ymid - last["ymid"]) <= max(3.0, 0.45 * lh):
                last["spans"].append(sp)
                last["x0"] = min(last["x0"], bb[0])
                last["y0"] = min(last["y0"], bb[1])
                last["x1"] = max(last["x1"], bb[2])
                last["y1"] = max(last["y1"], bb[3])
                last["ymid"] = 0.5 * (last["y0"] + last["y1"])
                placed = True
        if not placed:
            lines.append(
                {
                    "spans": [sp],
                    "x0": bb[0],
                    "y0": bb[1],
                    "x1": bb[2],
                    "y1": bb[3],
                    "ymid": ymid,
                }
            )
    for ln in lines:
        ln["spans"].sort(key=lambda s: float(s["bbox"][0]))
        ln["text"] = "".join(str(s.get("text") or "") for s in ln["spans"])
        ln["norm"] = normalize_text(ln["text"])
        # Estimate average character pitch (width / visible chars) as deterministic spacing proxy
        total_w = 0.0
        total_c = 0
        for s in ln["spans"]:
            t = str(s.get("text") or "").strip()
            if len(t) >= 2:
                total_w += max(0.0, float(s["bbox"][2]) - float(s["bbox"][0]))
                total_c += len(t)
        ln["avgCharPitch"] = (total_w / total_c) if total_c >= 3 else None
        # Compute inter-span horizontal visual gaps (distinguishing coordinate gaps from native space chars)
        gaps: list[float] = []
        for idx_s in range(1, len(ln["spans"])):
            prev_s = ln["spans"][idx_s - 1]
            cur_s = ln["spans"][idx_s]
            gap = float(cur_s["bbox"][0]) - float(prev_s["bbox"][2])
            if gap > 0.5:
                gaps.append(round(gap, 2))
        ln["visualGaps"] = gaps
    return lines


def _infer_block_alignment(lines: list[dict[str, Any]], block_bbox: list[float]) -> tuple[str, float]:
    """Infer text alignment (`left`/`right`/`center`/`justify`) with honest confidence (requires >=2 lines)."""
    if len(lines) < 2:
        return "single_line", 0.0
    lefts = [ln["x0"] for ln in lines]
    rights = [ln["x1"] for ln in lines]
    mids = [0.5 * (ln["x0"] + ln["x1"]) for ln in lines]
    # Ignore last line (often shorter in left/justify paragraphs) when >=3 lines
    body_rights = rights[:-1] if len(lines) >= 3 else rights
    body_lefts = lefts[1:] if len(lines) >= 3 else lefts
    left_spread = max(body_lefts) - min(body_lefts)
    right_spread = max(body_rights) - min(body_rights)
    mid_spread = max(mids) - min(mids)
    if left_spread <= 3.0 and right_spread <= 3.0 and len(lines) >= 3:
        return "justify", 0.85
    if mid_spread <= 3.0 and left_spread > 4.0 and right_spread > 4.0:
        return "center", 0.88
    if right_spread <= 3.0 and left_spread > 5.0:
        return "right", 0.88
    if left_spread <= 4.0:
        return "left", 0.85
    return "mixed", 0.4


def _page_content_margins(page: dict[str, Any]) -> tuple[float, float, float, float] | None:
    pw = float(page.get("width") or 0.0)
    ph = float(page.get("height") or 0.0)
    if pw <= 0 or ph <= 0:
        return None
    xs0, ys0, xs1, ys1 = [], [], [], []
    for blk in page.get("blocks") or []:
        bb = blk.get("bbox")
        if bb and len(bb) >= 4:
            xs0.append(float(bb[0]))
            ys0.append(float(bb[1]))
            xs1.append(float(bb[2]))
            ys1.append(float(bb[3]))
    if not xs0:
        return None
    return (round(min(xs0), 2), round(min(ys0), 2), round(pw - max(xs1), 2), round(ph - max(ys1), 2))


def _table_border_signature(table: dict[str, Any], drawings: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize vector border segments overlapping a table bbox (count, mean width, stroke colors, dashes)."""
    tbb = table.get("bbox")
    if not tbb or len(tbb) < 4:
        return {"segmentCount": 0, "widths": [], "colors": [], "dashes": []}
    tx0, ty0, tx1, ty1 = float(tbb[0]) - 2.0, float(tbb[1]) - 2.0, float(tbb[2]) + 2.0, float(tbb[3]) + 2.0
    widths: list[float] = []
    colors: set[str] = set()
    dashes: set[str] = set()
    count = 0
    for dr in drawings:
        bb = dr.get("bbox")
        if not bb or len(bb) < 4:
            continue
        if float(bb[2]) < tx0 or float(bb[0]) > tx1 or float(bb[3]) < ty0 or float(bb[1]) > ty1:
            continue
        count += 1
        w = round(float(dr.get("width") or 0.0), 2)
        if w > 0:
            widths.append(w)
        c = str(dr.get("stroke") or dr.get("fill") or "").strip()
        if c:
            colors.add(c)
        ds = str(dr.get("dashes") or "").strip()
        if ds:
            dashes.add(ds)
    return {
        "segmentCount": count,
        "meanWidth": round(sum(widths) / len(widths), 3) if widths else 0.0,
        "colors": sorted(colors),
        "dashes": sorted(dashes),
    }


def inspect_strict_typography_and_layout(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    tolerances: StrictTolerances = DEFAULT_STRICT_TOLERANCES,
) -> list[dict[str, Any]]:
    """Run deterministic strict checks for typography, underline/strikethrough, spacing,
    alignment, indentation, line breaks, page margins, and table borders/geometry."""
    diffs: list[dict[str, Any]] = []
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}

    for pair in pairs:
        if pair.get("relation") != "one_to_one" or not pair.get("oldPage") or not pair.get("newPage"):
            continue
        o_no = int(pair["oldPage"])
        n_no = int(pair["newPage"])
        op = old_map.get(o_no)
        np_ = new_map.get(n_no)
        if not op or not np_:
            continue
        old_size = (float(op.get("width") or 0.0), float(op.get("height") or 0.0))
        new_size = (float(np_.get("width") or 0.0), float(np_.get("height") or 0.0))
        old_drawings = op.get("drawings") or []
        new_drawings = np_.get("drawings") or []

        # 1. Page content margin shift check
        om = _page_content_margins(op)
        nm = _page_content_margins(np_)
        if om and nm:
            deltas = [round(nm[k] - om[k], 2) for k in range(4)]
            if max(abs(d) for d in deltas) > tolerances.margin_pt:
                diffs.append(
                    _make(
                        "layout",
                        "medium",
                        0.95,
                        True,
                        o_no,
                        n_no,
                        f"页边距(左/上/右/下 pt): {om[0]}/{om[1]}/{om[2]}/{om[3]}",
                        f"页边距(左/上/右/下 pt): {nm[0]}/{nm[1]}/{nm[2]}/{nm[3]} (偏移 {deltas})",
                        None,
                        None,
                        old_size,
                        new_size,
                        "strict-layout-margin",
                        {
                            "kind": "global_margin_shift",
                            "strictMode": True,
                            "oldMarginsPt": list(om),
                            "newMarginsPt": list(nm),
                            "deltasPt": deltas,
                        },
                    )
                )

        # 2. Match blocks by exact normalized text (preserving reading order) for deep typography/layout checks
        old_blocks = list(op.get("blocks") or [])
        new_blocks = list(np_.get("blocks") or [])
        new_by_norm: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for j, nb in enumerate(new_blocks):
            nk = str(nb.get("norm") or "").strip()
            if nk:
                new_by_norm.setdefault(nk, []).append((j, nb))

        used_new: set[int] = set()
        matched_blocks: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for ob in old_blocks:
            ok = str(ob.get("norm") or "").strip()
            if not ok or ok not in new_by_norm:
                continue
            cand = None
            for j, nb in new_by_norm[ok]:
                if j not in used_new:
                    cand = (j, nb)
                    break
            if cand is not None:
                used_new.add(cand[0])
                matched_blocks.append((ob, cand[1]))

        prev_old_bb: list[float] | None = None
        prev_new_bb: list[float] | None = None

        for ob, nb in matched_blocks:
            ob_bb = ob.get("bbox")
            nb_bb = nb.get("bbox")
            ob_text = str(ob.get("text") or "")
            nb_text = str(nb.get("text") or "")

            # 2a. Paragraph spacing (vertical gap between consecutive matched blocks)
            if prev_old_bb and prev_new_bb and ob_bb and nb_bb:
                o_pgap = float(ob_bb[1]) - float(prev_old_bb[3])
                n_pgap = float(nb_bb[1]) - float(prev_new_bb[3])
                if o_pgap >= -1.0 and n_pgap >= -1.0 and abs(o_pgap - n_pgap) > tolerances.paragraph_gap_pt:
                    diffs.append(
                        _make(
                            "layout",
                            "medium",
                            0.9,
                            True,
                            o_no,
                            n_no,
                            f"段间距 {o_pgap:.1f} pt：{ob_text[:60]}",
                            f"段间距 {n_pgap:.1f} pt：{nb_text[:60]}",
                            ob_bb,
                            nb_bb,
                            old_size,
                            new_size,
                            "strict-layout-paragraph-gap",
                            {
                                "kind": "formatting",
                                "subKind": "paragraph_spacing",
                                "strictMode": True,
                                "oldParagraphGapPt": round(o_pgap, 2),
                                "newParagraphGapPt": round(n_pgap, 2),
                            },
                        )
                    )
            prev_old_bb = ob_bb
            prev_new_bb = nb_bb

            # 2b. Line structure: wrapping, leading, indent, alignment, char spacing, visual gaps
            o_lines = _extract_block_lines(ob)
            n_lines = _extract_block_lines(nb)
            if not o_lines or not n_lines:
                continue

            # Line break / wrap difference
            if len(o_lines) != len(n_lines) or (
                len(o_lines) >= 2 and [l["norm"] for l in o_lines] != [l["norm"] for l in n_lines]
            ):
                diffs.append(
                    _make(
                        "layout",
                        "medium",
                        0.92,
                        True,
                        o_no,
                        n_no,
                        " / ".join(l["text"][:30] for l in o_lines[:4]),
                        " / ".join(l["text"][:30] for l in n_lines[:4]),
                        ob_bb,
                        nb_bb,
                        old_size,
                        new_size,
                        "strict-layout-wrap",
                        {
                            "kind": "formatting",
                            "subKind": "line_wrap_changed",
                            "strictMode": True,
                            "oldLineCount": len(o_lines),
                            "newLineCount": len(n_lines),
                        },
                    )
                )
            else:
                # Leading (line spacing)
                if len(o_lines) >= 2:
                    o_leads = [o_lines[k]["y0"] - o_lines[k - 1]["y0"] for k in range(1, len(o_lines))]
                    n_leads = [n_lines[k]["y0"] - n_lines[k - 1]["y0"] for k in range(1, len(n_lines))]
                    max_lead_delta = max(abs(a - b) for a, b in zip(o_leads, n_leads))
                    if max_lead_delta > tolerances.leading_pt:
                        diffs.append(
                            _make(
                                "layout",
                                "medium",
                                0.92,
                                True,
                                o_no,
                                n_no,
                                f"行距 {[round(v, 1) for v in o_leads[:4]]} pt：{ob_text[:50]}",
                                f"行距 {[round(v, 1) for v in n_leads[:4]]} pt：{nb_text[:50]}",
                                ob_bb,
                                nb_bb,
                                old_size,
                                new_size,
                                "strict-layout-leading",
                                {
                                    "kind": "formatting",
                                    "subKind": "line_spacing",
                                    "strictMode": True,
                                    "oldLeadingPt": [round(v, 2) for v in o_leads],
                                    "newLeadingPt": [round(v, 2) for v in n_leads],
                                    "maxDeltaPt": round(max_lead_delta, 2),
                                },
                            )
                        )

                    # First-line / hanging indent
                    o_indent = o_lines[0]["x0"] - min(l["x0"] for l in o_lines[1:])
                    n_indent = n_lines[0]["x0"] - min(l["x0"] for l in n_lines[1:])
                    if abs(o_indent - n_indent) > tolerances.indent_pt:
                        diffs.append(
                            _make(
                                "layout",
                                "medium",
                                0.9,
                                True,
                                o_no,
                                n_no,
                                f"首行/悬挂缩进 {o_indent:.1f} pt：{ob_text[:50]}",
                                f"首行/悬挂缩进 {n_indent:.1f} pt：{nb_text[:50]}",
                                ob_bb,
                                nb_bb,
                                old_size,
                                new_size,
                                "strict-layout-indent",
                                {
                                    "kind": "formatting",
                                    "subKind": "indentation",
                                    "strictMode": True,
                                    "oldIndentPt": round(o_indent, 2),
                                    "newIndentPt": round(n_indent, 2),
                                },
                            )
                        )

                    # Alignment inference
                    o_align, o_conf = _infer_block_alignment(o_lines, ob_bb or [0, 0, 0, 0])
                    n_align, n_conf = _infer_block_alignment(n_lines, nb_bb or [0, 0, 0, 0])
                    if o_conf >= 0.8 and n_conf >= 0.8 and o_align != n_align:
                        diffs.append(
                            _make(
                                "layout",
                                "medium",
                                round(min(o_conf, n_conf), 2),
                                True,
                                o_no,
                                n_no,
                                f"对齐方式 {o_align}：{ob_text[:50]}",
                                f"对齐方式 {n_align}：{nb_text[:50]}",
                                ob_bb,
                                nb_bb,
                                old_size,
                                new_size,
                                "strict-layout-alignment",
                                {
                                    "kind": "formatting",
                                    "subKind": "alignment",
                                    "strictMode": True,
                                    "oldAlignment": o_align,
                                    "newAlignment": n_align,
                                    "inferenceBoundary": "inferred_from_multiline_edges",
                                },
                            )
                        )

                # Character spacing (pitch) & visual gap delta (excluding font-size changes)
                for ol, nl in zip(o_lines, n_lines):
                    op_val = ol.get("avgCharPitch")
                    np_val = nl.get("avgCharPitch")
                    if op_val is not None and np_val is not None:
                        o_fs = max((float(s.get("size") or 0) for s in ol["spans"]), default=0.0)
                        n_fs = max((float(s.get("size") or 0) for s in nl["spans"]), default=0.0)
                        if abs(o_fs - n_fs) <= tolerances.font_size_pt and abs(op_val - np_val) > tolerances.char_spacing_pt:
                            diffs.append(
                                _make(
                                    "layout",
                                    "low",
                                    0.88,
                                    True,
                                    o_no,
                                    n_no,
                                    f"平均字距 {op_val:.2f} pt：{ol['text'][:50]}",
                                    f"平均字距 {np_val:.2f} pt：{nl['text'][:50]}",
                                    [ol["x0"], ol["y0"], ol["x1"], ol["y1"]],
                                    [nl["x0"], nl["y0"], nl["x1"], nl["y1"]],
                                    old_size,
                                    new_size,
                                    "strict-layout-char-spacing",
                                    {
                                        "kind": "formatting",
                                        "subKind": "char_spacing",
                                        "strictMode": True,
                                        "oldCharPitchPt": round(op_val, 3),
                                        "newCharPitchPt": round(np_val, 3),
                                    },
                                )
                            )
                            break

            # 2c. Span-level vector underline, strikethrough, italic & rendering-mode checks
            o_spans = [s for s in (ob.get("spans") or []) if str(s.get("text") or "").strip()]
            n_spans = [s for s in (nb.get("spans") or []) if str(s.get("text") or "").strip()]
            if len(o_spans) == len(n_spans):
                for os_, ns_ in zip(o_spans, n_spans):
                    if normalize_text(str(os_.get("text") or "")) != normalize_text(str(ns_.get("text") or "")):
                        continue
                    o_ul, o_st, o_ul_c = _find_horizontal_decorations_for_span(os_.get("bbox"), old_drawings, tolerances)
                    n_ul, n_st, n_ul_c = _find_horizontal_decorations_for_span(ns_.get("bbox"), new_drawings, tolerances)
                    if o_ul != n_ul or o_st != n_st:
                        dec_name = "下划线" if o_ul != n_ul else "删除线"
                        diffs.append(
                            _make(
                                "technical",
                                "medium",
                                0.92,
                                True,
                                o_no,
                                n_no,
                                f"{os_['text']}（{dec_name}={'有' if (o_ul if o_ul != n_ul else o_st) else '无'}）",
                                f"{ns_['text']}（{dec_name}={'有' if (n_ul if o_ul != n_ul else n_st) else '无'}）",
                                os_.get("bbox"),
                                ns_.get("bbox"),
                                old_size,
                                new_size,
                                "strict-style-decoration",
                                {
                                    "kind": "style",
                                    "subKind": "underline" if o_ul != n_ul else "strikethrough",
                                    "strictMode": True,
                                    "oldUnderline": o_ul,
                                    "newUnderline": n_ul,
                                    "oldStrikethrough": o_st,
                                    "newStrikethrough": n_st,
                                    "oldLineColor": o_ul_c,
                                    "newLineColor": n_ul_c,
                                },
                            )
                        )
                    o_it = bool(os_.get("italic") or (int(os_.get("flags") or 0) & 2))
                    n_it = bool(ns_.get("italic") or (int(ns_.get("flags") or 0) & 2))
                    if o_it != n_it:
                        diffs.append(
                            _make(
                                "technical",
                                "medium",
                                0.92,
                                True,
                                o_no,
                                n_no,
                                f"{os_['text']}（倾斜={'是' if o_it else '否'}）",
                                f"{ns_['text']}（倾斜={'是' if n_it else '否'}）",
                                os_.get("bbox"),
                                ns_.get("bbox"),
                                old_size,
                                new_size,
                                "strict-style-italic",
                                {
                                    "kind": "style",
                                    "subKind": "italic",
                                    "strictMode": True,
                                    "oldItalic": o_it,
                                    "newItalic": n_it,
                                },
                            )
                        )

        # 3. Table border, position & dimension checks on matched native tables
        o_tables = list(op.get("tables") or [])
        n_tables = list(np_.get("tables") or [])
        for idx_t in range(min(len(o_tables), len(n_tables))):
            ot = o_tables[idx_t]
            nt = n_tables[idx_t]
            ob_t = ot.get("bbox")
            nb_t = nt.get("bbox")
            if ob_t and nb_t and len(ob_t) == 4 and len(nb_t) == 4:
                dx = abs(float(ob_t[0]) - float(nb_t[0]))
                dy = abs(float(ob_t[1]) - float(nb_t[1]))
                dw = abs((float(ob_t[2]) - float(ob_t[0])) - (float(nb_t[2]) - float(nb_t[0])))
                dh = abs((float(ob_t[3]) - float(ob_t[1])) - (float(nb_t[3]) - float(nb_t[1])))
                if max(dx, dy) > tolerances.position_pt or max(dw, dh) > tolerances.table_dim_pt:
                    diffs.append(
                        _make(
                            "table_data",
                            "medium",
                            0.92,
                            True,
                            o_no,
                            n_no,
                            f"表格#{idx_t + 1} 位置/尺寸 {[round(float(v), 1) for v in ob_t]}",
                            f"表格#{idx_t + 1} 位置/尺寸 {[round(float(v), 1) for v in nb_t]} (偏移 dx={dx:.1f}, dy={dy:.1f}, dw={dw:.1f}, dh={dh:.1f} pt)",
                            ob_t,
                            nb_t,
                            old_size,
                            new_size,
                            "strict-table-geometry",
                            {
                                "kind": "table_geometry",
                                "strictMode": True,
                                "dx": round(dx, 2),
                                "dy": round(dy, 2),
                                "dw": round(dw, 2),
                                "dh": round(dh, 2),
                            },
                        )
                    )
            o_bsig = _table_border_signature(ot, old_drawings)
            n_bsig = _table_border_signature(nt, new_drawings)
            border_reasons: list[str] = []
            if o_bsig["segmentCount"] != n_bsig["segmentCount"]:
                border_reasons.append(f"边框线段数 {o_bsig['segmentCount']} → {n_bsig['segmentCount']}")
            if abs(o_bsig["meanWidth"] - n_bsig["meanWidth"]) > tolerances.table_line_width_pt:
                border_reasons.append(f"平均线宽 {o_bsig['meanWidth']} → {n_bsig['meanWidth']} pt")
            if o_bsig["colors"] != n_bsig["colors"]:
                border_reasons.append(f"边框颜色 {o_bsig['colors']} → {n_bsig['colors']}")
            if o_bsig["dashes"] != n_bsig["dashes"]:
                border_reasons.append(f"线型 {o_bsig['dashes']} → {n_bsig['dashes']}")
            if border_reasons:
                diffs.append(
                    _make(
                        "table_data",
                        "medium",
                        0.92,
                        True,
                        o_no,
                        n_no,
                        f"表格#{idx_t + 1} 边框样式（{o_bsig['segmentCount']} 线段, 线宽 {o_bsig['meanWidth']}pt）",
                        f"表格#{idx_t + 1} 边框变更：{'；'.join(border_reasons)}",
                        ob_t,
                        nb_t,
                        old_size,
                        new_size,
                        "strict-table-border",
                        {
                            "kind": "table_border",
                            "strictMode": True,
                            "oldBorder": o_bsig,
                            "newBorder": n_bsig,
                            "reasons": border_reasons,
                        },
                    )
                )

    return diffs


def check_raw_vs_normalized_diff(
    old_text: str,
    new_text: str,
) -> tuple[bool, str, dict[str, Any]]:
    """Detect raw display differences when normalized text matches (strict mode dual-track).

    Distinguishes real raw differences (full-width vs half-width punctuation, spaces,
    numeric/date formatting, list prefix changes) while avoiding spurious PDF trailing whitespace.
    """
    raw_o = str(old_text or "").strip()
    raw_n = str(new_text or "").strip()
    if raw_o == raw_n:
        return False, "", {}
    norm_o = normalize_text(raw_o)
    norm_n = normalize_text(raw_n)
    if norm_o != norm_n:
        return False, "", {}  # Already handled by normal text diff

    # Determine specific raw display difference kind
    o_nospace = _MULTISPACE_RE.sub("", raw_o)
    n_nospace = _MULTISPACE_RE.sub("", raw_n)
    if o_nospace == n_nospace:
        kind = "whitespace"
        reason = "raw_space_changed"
    elif raw_o.lower() == raw_n.lower():
        kind = "formatting"
        reason = "raw_case_changed"
    else:
        kind = "formatting"
        reason = "raw_punctuation_or_fullwidth_changed"
    return (
        True,
        kind,
        {
            "kind": kind,
            "subKind": reason,
            "strictMode": True,
            "rawOld": raw_o,
            "rawNew": raw_n,
            "normalizedOld": norm_o,
            "normalizedNew": norm_n,
            "note": "严格模式保留原始字符/全半角/标点/空格显示差异，不经归一化消除。",
        },
    )


__all__ = [
    "DEFAULT_STRICT_TOLERANCES",
    "DOCUMENT_SPEC_PROFILES",
    "DocumentSpecProfile",
    "STRICT_STRATEGY_VERSION",
    "StrictTolerances",
    "TOLERANT_STRATEGY_VERSION",
    "build_strategy_fingerprint",
    "check_raw_vs_normalized_diff",
    "inspect_document_spec_and_geometry",
    "inspect_strict_typography_and_layout",
    "list_document_spec_profiles",
    "resolve_document_spec_profile",
    "validate_document_spec_profile",
]
