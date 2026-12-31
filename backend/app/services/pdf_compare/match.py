from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from rapidfuzz import fuzz

# ---------------------------------------------------------------------------
# 可配置页面对齐阈值（带工程与测试依据说明，禁止散落无依据魔数）
# ---------------------------------------------------------------------------
# 确信 1:1 匹配最高可信参考阈值；超过此值且无强竞争页时无需复核页面匹配本身
CONFIDENT_SCORE = 0.82
# 明确唯一候选阈值：条款/金额局部改写后整页文本相似度常降至 0.58~0.75
CLEAR_MATCH_SCORE = 0.58
# 旧版遗留候选下限（仅用于 match_pages_legacy 对照）
CANDIDATE_SCORE = 0.55
# 最高候选与次优竞争页之间的最小区分分差，低于该阈值且无唯一锚点印证则降级 uncertain
RIVAL_GAP = 0.08

# 全局 DP 对齐参数：
# 允许进入 DP 1:1 候选的最低组合分（后续阶段 C 会再做严格竞争与 uncertain 审计）
DP_MIN_MATCH_SCORE = 0.42
# 单页插入/删除（1:0 或 0:1）在 DP 路径上的跳过惩罚：取适中负值以避免长文档因单页改写而被跳过
DP_GAP_PENALTY = 0.18
# 拆页（1:2）或合页（2:1）拼接文本最低相似度及额外结构惩罚
DP_SPLIT_MERGE_MIN_SCORE = 0.76
DP_SPLIT_MERGE_PENALTY = 0.22
# 极微弱同位次序打破并列常数（量级 1e-4，绝不随页码偏移累积，彻底消除插页后级联失配）
DP_TIE_ORDER_BONUS = 1e-4

# 长文档快速粗筛阈值：页矩阵超过该规模时采用 3-gram Dice + 锚点 + dHash 候选剪枝
_LONG_DOC_MATRIX_THRESHOLD = 400
_SHORTLIST_TOP_K = 12


def _page_score(left: str, right: str) -> float | None:
    if not left and not right:
        return None
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    max_len = max(len(left), len(right))
    if max_len > 600 and (min(len(left), len(right)) / max_len) < 0.22:
        return 0.0
    ratio = fuzz.ratio(left, right) / 100.0
    if ratio >= 0.985 or ratio <= 0.12:
        return round(ratio, 4)
    token = fuzz.token_sort_ratio(left, right) / 100.0
    return round(0.7 * ratio + 0.3 * token, 4)


def _shorter_containment(left: str, right: str) -> float:
    """Measure how much of the shorter page text appears verbatim inside the longer page text.

    Used ONLY as corroborating evidence for partial-spillover boundary pages (e.g. a 370-char
    page spilling onto a 150-char tail page) that are already uniquely separated from all rivals.
    """
    if not left or not right:
        return 0.0
    short, long = (left, right) if len(left) <= len(right) else (right, left)
    if len(short) < 40 or (len(short) / float(len(long))) > 0.72:
        return 0.0
    return round(fuzz.partial_ratio(short, long) / 100.0, 4)


def _residual_unmatched_text(consumed: str, target: str) -> str:
    """Return characters of `target` not consumed by matching blocks from `consumed` (min block >= 4 chars)."""
    if not target:
        return ""
    if not consumed:
        return target
    sm = SequenceMatcher(None, consumed, target, autojunk=False)
    covered = [False] * len(target)
    for block in sm.get_matching_blocks():
        if block.size >= 4:
            for pos in range(block.b, block.b + block.size):
                covered[pos] = True
    return "".join(ch for pos, ch in enumerate(target) if not covered[pos])


def _check_group_content_conservation(
    old_group_norms: list[str],
    new_group_norms: list[str],
    *,
    min_comb: float = DP_SPLIT_MERGE_MIN_SCORE,
) -> tuple[bool, float, float]:
    """Verify bounded N:M content consumption conservation (AUD-P1-03).

    Guarantees that:
    1. Total text lengths on both sides are conserved within bounded ratio.
    2. Concatenated group similarity meets `min_comb`.
    3. No redundant duplicate page is absorbed into a multi-page group.
    4. Every page on any multi-page side contributes genuine unique marginal coverage
       against the residual unconsumed text of the opposite side (rejecting unrelated
       inserted/deleted pages and duplicate tail excerpts).

    Returns `(passed, combined_score, conservation_score)`.
    """
    a = len(old_group_norms)
    b = len(new_group_norms)
    if a == 0 or b == 0:
        return False, 0.0, 0.0
    old_cat = "".join(old_group_norms)
    new_cat = "".join(new_group_norms)
    if not old_cat or not new_cat:
        return False, 0.0, 0.0
    len_o = len(old_cat)
    len_n = len(new_cat)
    len_ratio = min(len_o, len_n) / float(max(len_o, len_n))
    min_len_ratio = 0.50 if (a + b) <= 3 else 0.56
    if len_ratio < min_len_ratio:
        return False, 0.0, 0.0

    comb = _page_score(old_cat, new_cat) or 0.0
    if comb < min_comb:
        return False, comb, 0.0

    min_marginal_score = 1.0

    def _validate_multi_side(side_norms: list[str], opp_cat: str) -> tuple[bool, float]:
        nonlocal min_marginal_score
        k_len = len(side_norms)
        if k_len <= 1:
            return True, 1.0
        # 1) Anti-duplicate guard: reject absorbing near-duplicate sibling pages unless dropping
        # one clearly drops combined fit against the opposite side.
        for idx_p in range(k_len):
            for idx_q in range(idx_p + 1, k_len):
                dup_sim = _page_score(side_norms[idx_p], side_norms[idx_q]) or 0.0
                if dup_sim >= 0.78:
                    without_q = "".join(side_norms[t] for t in range(k_len) if t != idx_q)
                    sim_no_q = _page_score(without_q, opp_cat) or 0.0
                    if sim_no_q >= comb - 0.03:
                        return False, 0.0

        # 2) Unique marginal contribution check for every member page in the group.
        worst_m = 1.0
        for idx_k, page_norm in enumerate(side_norms):
            without_k = "".join(side_norms[t] for t in range(k_len) if t != idx_k)
            sim_without_k = _page_score(without_k, opp_cat) or 0.0
            # Adding page_norm must genuinely improve overall group fit (not ride along or dilute)
            if comb < sim_without_k + 0.012:
                return False, 0.0
            residual_opp = _residual_unmatched_text(without_k, opp_cat)
            if not residual_opp:
                return False, 0.0
            short_len = min(len(page_norm), len(residual_opp))
            if short_len < min(len(page_norm), 6):
                return False, 0.0
            # Measure how much of page_norm (or residual_opp) aligns with the unconsumed opposite text
            if len(page_norm) <= len(residual_opp):
                m_ratio = fuzz.partial_ratio(page_norm, residual_opp) / 100.0
            else:
                m_ratio = fuzz.partial_ratio(residual_opp, page_norm) / 100.0
            # Guard against huge unrelated page matching only a tiny residual sliver
            coverage_of_page = (m_ratio * short_len) / float(max(1, len(page_norm)))
            if m_ratio < 0.50 or coverage_of_page < 0.42:
                return False, 0.0
            worst_m = min(worst_m, coverage_of_page)
        min_marginal_score = min(min_marginal_score, worst_m)
        return True, worst_m

    ok_old, _ = _validate_multi_side(old_group_norms, new_cat)
    if not ok_old:
        return False, comb, 0.0
    ok_new, _ = _validate_multi_side(new_group_norms, old_cat)
    if not ok_new:
        return False, comb, 0.0

    conservation_score = round(min(comb, len_ratio + 0.15, min_marginal_score + 0.20, 1.0), 4)
    return True, comb, conservation_score



def _non_bg_images(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Return page images excluding document-wide repeated background/stationery xrefs."""
    imgs = list(page.get("images") or [])
    if not imgs:
        return []
    bg_xrefs = {int(x) for x in (page.get("repeatedBgXrefs") or [])}
    if not bg_xrefs:
        return imgs
    filtered = [im for im in imgs if int(im.get("xref") or 0) not in bg_xrefs]
    return filtered if filtered else imgs


def _asset_layout_iou(old_page: dict[str, Any], new_page: dict[str, Any]) -> float:
    """比较无字资产页主要图像框在页面中的版面位置重叠度，用于区分换图替换与页面插删。"""
    o_imgs = [im.get("bbox") for im in _non_bg_images(old_page) if im.get("bbox")]
    n_imgs = [im.get("bbox") for im in _non_bg_images(new_page) if im.get("bbox")]
    if not o_imgs or not n_imgs:
        return 0.0
    from app.services.pdf_compare.session import norm_iou

    o_sz = (float(old_page.get("width") or 0.0), float(old_page.get("height") or 0.0))
    n_sz = (float(new_page.get("width") or 0.0), float(new_page.get("height") or 0.0))
    o_main = max(o_imgs, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    n_main = max(n_imgs, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    return round(norm_iou(o_main, n_main, o_sz, n_sz), 4)


def _asset_thumb_score(old_page: dict[str, Any], new_page: dict[str, Any]) -> float | None:
    """利用非底图主图像的 rawStreamSha256/sha256 与 128x128 缩略图区分 dHash 同构的图像页。"""
    o_imgs = _non_bg_images(old_page)
    n_imgs = _non_bg_images(new_page)
    if not o_imgs or not n_imgs:
        return None
    o_main = max(
        o_imgs,
        key=lambda im: (
            max(0.0, float(im["bbox"][2]) - float(im["bbox"][0]))
            * max(0.0, float(im["bbox"][3]) - float(im["bbox"][1]))
            if im.get("bbox")
            else 0.0
        ),
    )
    n_main = max(
        n_imgs,
        key=lambda im: (
            max(0.0, float(im["bbox"][2]) - float(im["bbox"][0]))
            * max(0.0, float(im["bbox"][3]) - float(im["bbox"][1]))
            if im.get("bbox")
            else 0.0
        ),
    )
    o_sha = str(o_main.get("rawStreamSha256") or o_main.get("sha256") or "")
    n_sha = str(n_main.get("rawStreamSha256") or n_main.get("sha256") or "")
    if o_sha and n_sha and o_sha == n_sha:
        return 1.0
    o_thumb = o_main.get("thumb")
    n_thumb = n_main.get("thumb")
    if o_thumb is None or n_thumb is None:
        return None
    try:
        import cv2
        import numpy as np

        if o_thumb.shape != n_thumb.shape:
            n_thumb = cv2.resize(n_thumb, (o_thumb.shape[1], o_thumb.shape[0]), interpolation=cv2.INTER_AREA)
        mad = float(np.mean(cv2.absdiff(o_thumb, n_thumb)))
        return round(max(0.0, 1.0 - mad / 85.0), 4)
    except Exception:
        return None


def _visual_score(old_page: dict[str, Any], new_page: dict[str, Any]) -> float | None:
    h1 = str(
        (old_page.get("pageFeatures") or {}).get("visual", {}).get("dhash")
        or old_page.get("pageVisualHash")
        or ""
    )
    h2 = str(
        (new_page.get("pageFeatures") or {}).get("visual", {}).get("dhash")
        or new_page.get("pageVisualHash")
        or ""
    )
    if len(h1) != 16 or len(h2) != 16:
        return None
    try:
        dist = (int(h1, 16) ^ int(h2, 16)).bit_count()
    except ValueError:
        return None
    return round(1.0 - (dist / 64.0), 4)


def _rank(score: float, old_index: int, new_index: int) -> float:
    return score - abs(old_index - new_index) * 0.02


def _pair(
    relation: str,
    old_pages: list[int],
    new_pages: list[int],
    score: float | None,
    confident: bool,
    needs_review: bool,
    reason: str,
    *,
    feature_scores: dict[str, Any] | None = None,
    shared_unique_anchors: list[str] | None = None,
    reordered: bool = False,
    top_candidates: list[dict[str, Any]] | None = None,
    reflow_spillover: bool = False,
    conservation_score: float | None = None,
    mapping_status: str | None = None,
    mapping_track: str | None = None,
    fallback_attempted: str | None = None,
    track_b_candidates: list[dict[str, Any]] | None = None,
    cross_representation: bool = False,
) -> dict[str, Any]:
    if mapping_status is None:
        if relation == "one_to_one":
            mapping_status = "page_reordered" if reordered else ("confirmed" if confident else "ambiguous_manual_review")
        elif relation == "added":
            mapping_status = "page_added"
        elif relation == "missing":
            mapping_status = "page_missing"
        elif relation in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            mapping_status = "split_or_merge"
        elif relation == "unreadable":
            mapping_status = "unreadable"
        else:
            mapping_status = "ambiguous_manual_review"
    out: dict[str, Any] = {
        "relation": relation,
        "oldPages": old_pages,
        "newPages": new_pages,
        "oldPage": old_pages[0] if old_pages else None,
        "newPage": new_pages[0] if new_pages else None,
        "score": score,
        "confident": confident,
        "needsReview": needs_review,
        "reason": reason,
        "mappingStatus": mapping_status,
        "mappingTrack": mapping_track or "track_b_content",
    }
    if feature_scores is not None:
        out["featureScores"] = feature_scores
    if shared_unique_anchors is not None:
        out["sharedUniqueAnchors"] = shared_unique_anchors
    if reordered:
        out["reordered"] = True
    if top_candidates is not None:
        out["topCandidates"] = top_candidates
    if reflow_spillover:
        out["reflowSpillover"] = True
    if conservation_score is not None:
        out["conservationScore"] = conservation_score
    if fallback_attempted:
        out["fallbackAttempted"] = fallback_attempted
    if track_b_candidates is not None:
        out["trackBContentCandidates"] = track_b_candidates
    if cross_representation:
        out["crossRepresentation"] = True
    return out


# ---------------------------------------------------------------------------
# 多维页面特征补齐、区分度过滤与独立维度打分（P0-1 核心）
# ---------------------------------------------------------------------------
def _ensure_page_features(page: dict[str, Any]) -> dict[str, Any]:
    pf = page.get("pageFeatures")
    if isinstance(pf, dict) and "text" in pf and "geometry" in pf:
        return pf
    from app.services.pdf_compare.extract import build_page_features

    return build_page_features(page)


def _is_blank_page(page: dict[str, Any], pf: dict[str, Any]) -> bool:
    # Damaged/error or garbled-CMap pages are NEVER blank pages (Fail-Closed).
    if page.get("error") or page.get("garbledNativeText"):
        return False
    if pf.get("geometry", {}).get("isBlank") is not None:
        return bool(pf["geometry"]["isBlank"]) and not (page.get("normText") or "")
    return bool(
        not (page.get("normText") or "")
        and not int(page.get("imageCount") or 0)
        and not int(page.get("drawingCount") or 0)
    )


def _page_body_asset_digests(page: dict[str, Any], pf: dict[str, Any]) -> set[str]:
    """Extract non-background body image/ImageMask digests for page-level content fingerprinting."""
    assets = pf.get("assets") if isinstance(pf.get("assets"), dict) else None
    if assets and isinstance(assets.get("bodyDigests"), list):
        digs = {str(d) for d in assets["bodyDigests"] if d}
        if digs:
            return digs
    bg_xrefs = {int(x) for x in (page.get("repeatedBgXrefs") or [])}
    out: set[str] = set()
    for im in page.get("images") or []:
        xref = int(im.get("xref") or 0)
        if xref and xref in bg_xrefs:
            continue
        dig = str(im.get("rawStreamSha256") or im.get("sha256") or "")
        if dig:
            out.add(dig)
    return out


def _collect_rare_body_assets(
    pages: list[dict[str, Any]],
    features: list[dict[str, Any]],
    max_df: int = 2,
) -> tuple[list[set[str]], list[set[str]]]:
    """Return `(all_body_assets, rare_body_assets)` with shared backgrounds/logos (DF > max_df) down-weighted."""
    df: dict[str, int] = {}
    all_sets: list[set[str]] = []
    for page, pf in zip(pages, features):
        aset = _page_body_asset_digests(page, pf)
        all_sets.append(aset)
        for dig in aset:
            df[dig] = df.get(dig, 0) + 1
    rare_sets = [{dig for dig in aset if df.get(dig, 0) <= max_df} for aset in all_sets]
    return all_sets, rare_sets


def _collect_rare_anchors(features: list[dict[str, Any]], max_df: int = 2) -> list[set[str]]:
    """统计文档级 DF，仅保留单侧文档出现 <=2 页的高区分度锚点（自动剔除每页页眉）。"""
    df: dict[str, int] = {}
    page_sets: list[set[str]] = []
    for pf in features:
        aset = set(pf.get("anchors") or [])
        page_sets.append(aset)
        for tok in aset:
            df[tok] = df.get(tok, 0) + 1
    return [{tok for tok in aset if df.get(tok, 0) <= max_df} for aset in page_sets]


def _dice_similarity(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return (2.0 * inter) / float(len(a) + len(b))


def _table_skeleton_score(skel_a: list[dict[str, Any]], skel_b: list[dict[str, Any]]) -> float | None:
    if not skel_a and not skel_b:
        return None
    if not skel_a or not skel_b:
        return 0.0
    count_sim = 1.0 - abs(len(skel_a) - len(skel_b)) / float(max(len(skel_a), len(skel_b)))
    sigs_a = {t.get("headerSig") or "" for t in skel_a if t.get("headerSig")}
    sigs_b = {t.get("headerSig") or "" for t in skel_b if t.get("headerSig")}
    if sigs_a and sigs_b:
        hdr_sim = _dice_similarity(sigs_a, sigs_b)
    else:
        cols_a = sorted(int(t.get("cols") or 0) for t in skel_a)
        cols_b = sorted(int(t.get("cols") or 0) for t in skel_b)
        hdr_sim = 1.0 if cols_a == cols_b else 0.4
    return round(0.4 * count_sim + 0.6 * hdr_sim, 4)


def _geometry_score(geom_a: dict[str, Any], geom_b: dict[str, Any]) -> float:
    ar_a = float(geom_a.get("aspectRatio") or 0.0)
    ar_b = float(geom_b.get("aspectRatio") or 0.0)
    if ar_a > 0 and ar_b > 0:
        ar_sim = max(0.0, 1.0 - abs(ar_a - ar_b) / max(ar_a, ar_b))
    else:
        ar_sim = 1.0
    rot_sim = 1.0 if int(geom_a.get("rotation") or 0) == int(geom_b.get("rotation") or 0) else 0.6
    img_a, img_b = int(geom_a.get("imageCount") or 0), int(geom_b.get("imageCount") or 0)
    if img_a == 0 and img_b == 0:
        img_sim = 1.0
    elif img_a == 0 or img_b == 0:
        img_sim = 0.2
    else:
        img_sim = 1.0 - abs(img_a - img_b) / float(max(img_a, img_b))
    return round(0.5 * ar_sim + 0.25 * rot_sim + 0.25 * img_sim, 4)


def score_page_pair(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    *,
    old_features: dict[str, Any] | None = None,
    new_features: dict[str, Any] | None = None,
    rare_old_anchors: set[str] | None = None,
    rare_new_anchors: set[str] | None = None,
    rare_old_assets: set[str] | None = None,
    rare_new_assets: set[str] | None = None,
    precomputed_text_score: float | None = None,
) -> dict[str, Any]:
    """计算一对页面的独立多维得分、共享唯一锚点（含非底图高分辨资产指纹）与综合得分。"""
    pf_o = old_features or _ensure_page_features(old_page)
    pf_n = new_features or _ensure_page_features(new_page)
    blank_o = _is_blank_page(old_page, pf_o)
    blank_n = _is_blank_page(new_page, pf_n)

    geom_score = _geometry_score(pf_o.get("geometry") or {}, pf_n.get("geometry") or {})
    raw_dhash_score = _visual_score(old_page, new_page)
    vis_score = raw_dhash_score
    tbl_score = _table_skeleton_score(
        pf_o.get("tableSkeleton") or [], pf_n.get("tableSkeleton") or []
    )

    rare_o = rare_old_anchors if rare_old_anchors is not None else set(pf_o.get("anchors") or [])
    rare_n = rare_new_anchors if rare_new_anchors is not None else set(pf_n.get("anchors") or [])
    shared_text_anchors = sorted(rare_o & rare_n)

    all_assets_o = _page_body_asset_digests(old_page, pf_o)
    all_assets_n = _page_body_asset_digests(new_page, pf_n)
    r_assets_o = rare_old_assets if rare_old_assets is not None else all_assets_o
    r_assets_n = rare_new_assets if rare_new_assets is not None else all_assets_n
    shared_rare_assets = sorted(r_assets_o & r_assets_n)
    asset_anchors = [f"asset:{dig[:16]}" for dig in shared_rare_assets]
    shared_anchors = sorted(set(shared_text_anchors) | set(asset_anchors))

    asset_score: float | None = None
    if all_assets_o or all_assets_n:
        if shared_rare_assets:
            asset_score = 1.0
        else:
            asset_score = round(_dice_similarity(all_assets_o, all_assets_n), 4)

    if rare_o or rare_n or shared_rare_assets:
        total_rare_o = len(rare_o) + len(r_assets_o)
        total_rare_n = len(rare_n) + len(r_assets_n)
        anchor_score: float | None = round(
            len(shared_anchors) / float(max(1, min(total_rare_o or 1, total_rare_n or 1)))
            if ((rare_o or r_assets_o) and (rare_n or r_assets_n))
            else 0.0,
            4,
        )
    else:
        anchor_score = None

    old_norm = str(old_page.get("normText") or "")
    new_norm = str(new_page.get("normText") or "")
    if precomputed_text_score is not None:
        text_score: float | None = precomputed_text_score
    else:
        text_score = _page_score(old_norm, new_norm)

    o_assets_meta = pf_o.get("assets") if isinstance(pf_o.get("assets"), dict) else {}
    n_assets_meta = pf_n.get("assets") if isinstance(pf_n.get("assets"), dict) else {}
    o_chrome_only = bool(o_assets_meta.get("chromeOnlyText"))
    n_chrome_only = bool(n_assets_meta.get("chromeOnlyText"))
    is_chrome_only_pair = bool(
        not blank_o
        and not blank_n
        and (
            (o_chrome_only and n_chrome_only)
            or (o_chrome_only and not new_norm and float(n_assets_meta.get("dominantBodyAreaRatio") or 0.0) >= 0.45)
            or (n_chrome_only and not old_norm and float(o_assets_meta.get("dominantBodyAreaRatio") or 0.0) >= 0.45)
        )
    )
    is_cross_repr_pair = bool(
        not blank_o
        and not blank_n
        and not is_chrome_only_pair
        and (bool(old_norm) != bool(new_norm))
        and (vis_score is not None)
    )

    if blank_o and blank_n:
        combined = 0.45
    elif blank_o != blank_n:
        combined = 0.0
    elif not old_norm and not new_norm:
        # 双侧均为无字资产页：优先采用非底图高分辨流/像素精确指纹，其次结合页面 dHash 与主图缩略图
        thumb_sc = _asset_thumb_score(old_page, new_page)
        eff_vis = vis_score
        if shared_rare_assets:
            eff_vis = round(max(float(vis_score or 0.0), float(thumb_sc or 0.0), 0.99), 4)
        elif vis_score is not None and thumb_sc is not None:
            eff_vis = round(0.4 * vis_score + 0.6 * thumb_sc, 4)
        elif thumb_sc is not None:
            eff_vis = thumb_sc
        vis_score = eff_vis
        if shared_rare_assets:
            combined = round(0.85 * eff_vis + 0.15 * geom_score, 4)
        else:
            combined = (
                round(0.80 * eff_vis + 0.20 * geom_score, 4)
                if eff_vis is not None
                else round(0.35 * geom_score, 4)
            )
    elif is_chrome_only_pair:
        # 光栅化条款页（大面积 600 DPI 1-bit ImageMask/扫描主体 + 简短原生页眉页脚）：
        # 以非底图主体资产指纹与视觉特征为主干，防止全本共享页眉导致 34 页候选得分撞车
        thumb_sc = _asset_thumb_score(old_page, new_page)
        if shared_rare_assets:
            eff_asset_vis: float | None = 1.0
        elif thumb_sc is not None and vis_score is not None:
            eff_asset_vis = round(0.55 * thumb_sc + 0.45 * vis_score, 4)
        elif thumb_sc is not None:
            eff_asset_vis = thumb_sc
        else:
            eff_asset_vis = vis_score
        if eff_asset_vis is not None:
            vis_score = eff_asset_vis
        weighted_sum = 0.0
        weight_total = 0.0
        dims_c: list[tuple[float, float | None]] = [
            (0.58, eff_asset_vis),
            (0.24, text_score if text_score is not None else 0.0),
            (0.08, tbl_score),
            (0.10, geom_score),
        ]
        for w, val in dims_c:
            if val is not None:
                weighted_sum += w * val
                weight_total += w
        combined = weighted_sum / weight_total if weight_total > 0 else 0.0
        if shared_rare_assets:
            combined = min(1.0, max(combined + 0.08, 0.96))
        elif anchor_score is not None and anchor_score > 0 and (eff_asset_vis or 0.0) >= 0.45:
            combined = min(1.0, combined + 0.06 * anchor_score)
        combined = round(combined, 4)
    elif is_cross_repr_pair and vis_score is not None and vis_score >= 0.72:
        # 跨表示映射（原生文本页 ↔ 光栅化扫描页）：以视觉形态 + 页面几何建立关联，并标记跨表示供下游视觉/OCR核验
        combined = round(0.78 * vis_score + 0.22 * geom_score, 4)
    else:
        # 有字页以文本/表格/视觉/几何为主干（锚点仅作正向印证加成，不因金额/日期改写倒扣文本主导页）
        weighted_sum = 0.0
        weight_total = 0.0
        dims: list[tuple[float, float | None]] = [
            (0.74, text_score if text_score is not None else 0.0),
            (0.11, tbl_score),
            (0.10, vis_score),
            (0.05, geom_score),
        ]
        for w, val in dims:
            if val is not None:
                weighted_sum += w * val
                weight_total += w
        combined = weighted_sum / weight_total if weight_total > 0 else 0.0
        if anchor_score is not None and anchor_score > 0 and (text_score or 0.0) >= 0.45:
            combined = min(1.0, combined + 0.08 * anchor_score)
        combined = round(combined, 4)

    return {
        "combinedScore": combined,
        "textScore": text_score,
        "anchorScore": anchor_score,
        "assetScore": asset_score,
        "tableScore": tbl_score,
        "visualScore": vis_score,
        "dhashScore": raw_dhash_score,
        "geometryScore": geom_score,
        "sharedUniqueAnchors": shared_anchors,
        "isBlankPair": blank_o and blank_n,
        "isNoTextAssetPair": (not old_norm and not new_norm and not blank_o and not blank_n),
        "isChromeOnlyPair": is_chrome_only_pair,
        "isCrossRepresentationPair": is_cross_repr_pair and (vis_score is not None and vis_score >= 0.72),
    }


def match_pages(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    *,
    strict_mode: bool = False,
    old_doc_handle: Any = None,
    new_doc_handle: Any = None,
) -> list[dict[str, Any]]:
    """
    P0-1 全局页面序列最优对齐、多维非底图资产指纹、有界确定性消歧与严格双轨页面映射：
    1. 阶段 A：全局 DP（支持 1:1 / 1:0 / 0:1 / 1:2 / 2:1 / 有界 N:M），结合文本、表格、视觉及非底图高分辨资产指纹；
    2. 阶段 B：受唯一锚点（含稀有资产指纹）与高分验证的非单调页面重排恢复；
    3. 阶段 C-Fallback：零 AI 有界确定性消歧（1-bit ImageMask XOR 消歧、完全一致重复页等价消歧、严格模式 Track A 物理页序双轨回退）；
    4. 阶段 C：显式输出 mappingStatus/mappingTrack 及真实未解歧义 uncertain + Top-K 候选明细（Fail-Closed）。
    """
    n = len(old_pages)
    m = len(new_pages)
    if n == 0 and m == 0:
        return []

    old_numbers = [int(p["pageNumber"]) for p in old_pages]
    new_numbers = [int(p["pageNumber"]) for p in new_pages]
    old_norms = [str(p.get("normText") or "") for p in old_pages]
    new_norms = [str(p.get("normText") or "") for p in new_pages]
    old_feats = [_ensure_page_features(p) for p in old_pages]
    new_feats = [_ensure_page_features(p) for p in new_pages]
    old_rare = _collect_rare_anchors(old_feats)
    new_rare = _collect_rare_anchors(new_feats)
    old_all_assets, old_rare_assets = _collect_rare_body_assets(old_pages, old_feats)
    new_all_assets, new_rare_assets = _collect_rare_body_assets(new_pages, new_feats)
    old_chrome_only = [bool((pf.get("assets") or {}).get("chromeOnlyText")) for pf in old_feats]
    new_chrome_only = [bool((pf.get("assets") or {}).get("chromeOnlyText")) for pf in new_feats]
    old_blanks = [_is_blank_page(old_pages[i], old_feats[i]) for i in range(n)]
    new_blanks = [_is_blank_page(new_pages[j], new_feats[j]) for j in range(m)]

    # Cross-representation lazy 72 DPI dHash enrichment: when one doc has scanned/no-text pages
    # and the opposite doc has native pages without a precomputed pageVisualHash (due to skip_native_dhash),
    # compute 72 DPI dHash on-demand ONLY for those native pages so native<->scan mapping works cleanly.
    def _ensure_cross_repr_dhash(
        src_pages: list[dict[str, Any]],
        src_feats: list[dict[str, Any]],
        src_norms: list[str],
        src_blanks: list[bool],
        opp_norms: list[str],
        opp_blanks: list[bool],
        opp_pages: list[dict[str, Any]],
        doc_handle: Any,
    ) -> None:
        if doc_handle is None:
            return
        opp_has_no_text_asset = any(
            (not opp_norms[k]) and (not opp_blanks[k]) and int(opp_pages[k].get("imageCount") or 0) > 0
            for k in range(len(opp_pages))
        )
        if not opp_has_no_text_asset:
            return
        try:
            import cv2
            import numpy as np
            import pymupdf
        except Exception:
            return
        for idx_p, pg in enumerate(src_pages):
            if not src_norms[idx_p] or src_blanks[idx_p]:
                continue
            cur_dh = str((src_feats[idx_p].get("visual") or {}).get("dhash") or pg.get("pageVisualHash") or "")
            if len(cur_dh) == 16:
                continue
            try:
                p_obj = doc_handle[int(pg["pageNumber"]) - 1]
                pix = p_obj.get_pixmap(matrix=pymupdf.Matrix(1.0, 1.0), alpha=False)
                rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
                small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
                bits = (small[:, 1:] > small[:, :-1]).flatten()
                val = 0
                for b in bits:
                    val = (val << 1) | int(b)
                dh = f"{val:016x}"
                pg["pageVisualHash"] = dh
                src_feats[idx_p].setdefault("visual", {})["dhash"] = dh
            except Exception:
                continue

    _ensure_cross_repr_dhash(old_pages, old_feats, old_norms, old_blanks, new_norms, new_blanks, new_pages, old_doc_handle)
    _ensure_cross_repr_dhash(new_pages, new_feats, new_norms, new_blanks, old_norms, old_blanks, old_pages, new_doc_handle)

    old_ngrams = [set((pf.get("text") or {}).get("ngrams") or []) for pf in old_feats]
    new_ngrams = [set((pf.get("text") or {}).get("ngrams") or []) for pf in new_feats]

    # 长文档采用精确文本指纹 + 稀有资产倒排 + 稀疏倒排索引（去高频页眉 3-gram 与稀有锚点）+ 对角带初筛，
    # 避免 100+ 页 O(N*M) 全矩阵集合交集与冗余 rapidfuzz 调用，同时保留空白页、光栅条款页与无字资产页全覆盖。
    eval_mask: list[list[bool]] | None = None
    if n * m > _LONG_DOC_MATRIX_THRESHOLD:
        eval_mask = [[False] * m for _ in range(n)]
        diag_band = min(8, max(2, abs(n - m) + 2))
        max_ngram_df = max(4, int(m * 0.45))

        new_exact_map: dict[str, list[int]] = {}
        new_ngram_postings: dict[str, list[int]] = {}
        new_anchor_postings: dict[str, list[int]] = {}
        new_asset_postings: dict[str, list[int]] = {}
        new_no_text_js: list[int] = []
        new_chrome_js: list[int] = []

        for j in range(m):
            if new_norms[j]:
                new_exact_map.setdefault(new_norms[j], []).append(j)
            elif not new_blanks[j]:
                new_no_text_js.append(j)
            if new_chrome_only[j]:
                new_chrome_js.append(j)
            for ng in new_ngrams[j]:
                new_ngram_postings.setdefault(ng, []).append(j)
            for anc in new_rare[j]:
                new_anchor_postings.setdefault(anc, []).append(j)
            for dig in new_rare_assets[j]:
                new_asset_postings.setdefault(dig, []).append(j)

        # 过滤跨 >45% 页面的页眉/页脚高频模板 3-gram，保持倒排表稀疏高效
        filtered_postings = {
            ng: js for ng, js in new_ngram_postings.items() if len(js) <= max_ngram_df
        }
        new_ngram_lens = [len(s) for s in new_ngrams]

        col_candidates: list[list[tuple[float, int]]] = [[] for _ in range(m)]
        for i in range(n):
            # Rare body asset postings always enter eval_mask directly (supports reordered 600 DPI clauses)
            for dig in old_rare_assets[i]:
                a_posts = new_asset_postings.get(dig)
                if a_posts and len(a_posts) <= 3:
                    for j_hit in a_posts:
                        eval_mask[i][j_hit] = True
                        col_candidates[j_hit].append((1.0, i))
            if old_blanks[i]:
                for j in range(max(0, i - diag_band), min(m, i + diag_band + 1)):
                    eval_mask[i][j] = True
                continue
            if not old_norms[i]:
                # 无字资产页：与所有无字资产页、光栅页及对角带候选对齐，保证图像页匹配不漏
                for j in new_no_text_js:
                    eval_mask[i][j] = True
                for j in new_chrome_js:
                    eval_mask[i][j] = True
                for j in range(max(0, i - diag_band), min(m, i + diag_band + 1)):
                    eval_mask[i][j] = True
                continue
            if old_chrome_only[i]:
                for j in new_no_text_js:
                    eval_mask[i][j] = True
                for j in range(max(0, i - diag_band), min(m, i + diag_band + 1)):
                    eval_mask[i][j] = True

            # 1. 精确文本相同页直接入围
            exact_js = new_exact_map.get(old_norms[i]) or []
            for j in exact_js:
                eval_mask[i][j] = True
                col_candidates[j].append((1.0, i))

            # 2. 对角带直接入围
            band_lo = max(0, i - diag_band)
            band_hi = min(m, i + diag_band + 1)
            for j in range(band_lo, band_hi):
                eval_mask[i][j] = True

            # 3. 稀疏倒排索引累计共享 3-gram 与稀有锚点
            overlap_counts: dict[int, int] = {}
            for ng in old_ngrams[i]:
                postings = filtered_postings.get(ng)
                if postings:
                    for j in postings:
                        overlap_counts[j] = overlap_counts.get(j, 0) + 1
            anchor_hits: set[int] = set()
            for anc in old_rare[i]:
                postings = new_anchor_postings.get(anc)
                if postings:
                    anchor_hits.update(postings)
                    # Truly rare/unique anchors (<=3 target pages) enter eval_mask directly
                    # so row_limit cannot drop a displaced rare-anchor candidate.
                    if len(postings) <= 3:
                        for j_hit in postings:
                            eval_mask[i][j_hit] = True
            for j in anchor_hits:
                overlap_counts.setdefault(j, 0)

            o_len = len(old_ngrams[i])
            scored_row: list[tuple[float, int]] = []
            for j, inter in overlap_counts.items():
                if new_blanks[j]:
                    continue
                denom = o_len + new_ngram_lens[j]
                dice = (2.0 * inter / float(denom)) if denom > 0 else 0.0
                anc_hit = 1.0 if j in anchor_hits else 0.0
                c_val = 0.78 * dice + 0.22 * anc_hit
                if c_val > 0.05:
                    scored_row.append((c_val, j))
                    if c_val >= 0.62:
                        eval_mask[i][j] = True
                    col_candidates[j].append((c_val, i))

            # 若已存在唯一精确相同页且正文充足，仅需保留 Top-4 竞争对手用于 RIVAL_GAP 校验；否则保留 Top-K
            row_limit = 4 if (len(exact_js) == 1 and len(old_norms[i]) >= 40) else _SHORTLIST_TOP_K
            if len(scored_row) > row_limit:
                scored_row.sort(key=lambda item: item[0], reverse=True)
                scored_row = scored_row[:row_limit]
            for _c_val, j in scored_row:
                eval_mask[i][j] = True

        for j in range(m):
            cands = col_candidates[j]
            if not cands:
                continue
            col_limit = 4 if (len(new_exact_map.get(new_norms[j]) or []) == 1 and len(new_norms[j]) >= 40) else _SHORTLIST_TOP_K
            if len(cands) > col_limit:
                cands.sort(key=lambda item: item[0], reverse=True)
                cands = cands[:col_limit]
            for _c_val, i in cands:
                eval_mask[i][j] = True

    pair_info: list[list[dict[str, Any]]] = [[{} for _ in range(m)] for _ in range(n)]
    scores: list[list[float]] = [[0.0] * m for _ in range(n)]
    _NON_CANDIDATE_INFO: dict[str, Any] = {
        "combinedScore": 0.0,
        "textScore": 0.0,
        "anchorScore": None,
        "assetScore": None,
        "tableScore": None,
        "visualScore": None,
        "dhashScore": None,
        "geometryScore": 0.0,
        "sharedUniqueAnchors": [],
        "isBlankPair": False,
        "isNoTextAssetPair": False,
        "isChromeOnlyPair": False,
        "isCrossRepresentationPair": False,
    }
    for i in range(n):
        for j in range(m):
            if (
                eval_mask is not None
                and not eval_mask[i][j]
                and not (old_blanks[i] and new_blanks[j])
                and (old_norms[i] or new_norms[j])
            ):
                pair_info[i][j] = _NON_CANDIDATE_INFO
                scores[i][j] = 0.0
                continue
            pre_text: float | None = None
            if eval_mask is not None and not eval_mask[i][j]:
                pre_text = 0.0 if (old_norms[i] and new_norms[j]) else None
            info = score_page_pair(
                old_pages[i],
                new_pages[j],
                old_features=old_feats[i],
                new_features=new_feats[j],
                rare_old_anchors=old_rare[i],
                rare_new_anchors=new_rare[j],
                rare_old_assets=old_rare_assets[i],
                rare_new_assets=new_rare_assets[j],
                precomputed_text_score=pre_text,
            )
            pair_info[i][j] = info
            scores[i][j] = float(info["combinedScore"])

    # -----------------------------------------------------------------------
    # 阶段 A：有界 N:M 全局序列对齐 DP（1:1, 1:0, 0:1, 1:2, 2:1, 1:3, 3:1, 2:2, 2:3, 3:2）
    # 所有多页分组均受内容消费守恒（Content Conservation）与唯一边际贡献约束（AUD-P1-03）。
    # -----------------------------------------------------------------------
    max_dim = float(max(n, m, 1))
    # Cache key: (old_start, a, new_start, b) -> (passed, comb_score, conservation_score)
    nm_group_cache: dict[tuple[int, int, int, int], tuple[bool, float, float]] = {}
    _HIGHER_NM_SHAPES: tuple[tuple[int, int], ...] = ((1, 3), (3, 1), (2, 2), (2, 3), (3, 2))

    def _run_dp() -> tuple[
        list[tuple[int, int]],
        list[tuple[tuple[int, ...], tuple[int, ...], float, float]],
        set[int],
        set[int],
    ]:
        dp: list[list[float]] = [[-1e9] * (m + 1) for _ in range(n + 1)]
        back: list[list[tuple[str, int, int]]] = [[("", 0, 0)] * (m + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for i in range(1, n + 1):
            dp[i][0] = dp[i - 1][0] - DP_GAP_PENALTY
            back[i][0] = ("delete", 1, 0)
        for j in range(1, m + 1):
            dp[0][j] = dp[0][j - 1] - DP_GAP_PENALTY
            back[0][j] = ("insert", 0, 1)

        for i in range(1, n + 1):
            for j in range(1, m + 1):
                sim = scores[i - 1][j - 1]
                # 1:0（旧侧多余/删页）
                best_val = dp[i - 1][j] - DP_GAP_PENALTY
                best_op: tuple[str, int, int] = ("delete", 1, 0)

                # 0:1（新侧插入/增页）
                ins_val = dp[i][j - 1] - DP_GAP_PENALTY
                if ins_val > best_val:
                    best_val = ins_val
                    best_op = ("insert", 0, 1)

                # 1:1 匹配（无线性跨页距离惩罚，仅 1e-4 打破完全并列）
                if sim >= DP_MIN_MATCH_SCORE:
                    tie = DP_TIE_ORDER_BONUS * (1.0 - abs((i - 1) - (j - 1)) / max_dim)
                    m_val = dp[i - 1][j - 1] + sim + tie
                    if m_val > best_val:
                        best_val = m_val
                        best_op = ("match", 1, 1)

                # 1:2 拆页（old[i-1] <-> new[j-2..j-1]），严格执行内容消费守恒
                if (
                    j >= 2
                    and len(old_norms[i - 1]) >= 24
                    and len(new_norms[j - 2]) >= 6
                    and len(new_norms[j - 1]) >= 6
                    and (eval_mask is None or eval_mask[i - 1][j - 2] or eval_mask[i - 1][j - 1])
                ):
                    s_a = scores[i - 1][j - 2]
                    s_b = scores[i - 1][j - 1]
                    max_s = s_a if s_a >= s_b else s_b
                    min_s = s_b if s_a >= s_b else s_a
                    t_a = float((pair_info[i - 1][j - 2] or {}).get("textScore") or 0.0)
                    t_b = float((pair_info[i - 1][j - 1] or {}).get("textScore") or 0.0)
                    max_t = t_a if t_a >= t_b else t_b
                    len_o = len(old_norms[i - 1])
                    len_n = len(new_norms[j - 2]) + len(new_norms[j - 1])
                    len_ratio = min(len_o, len_n) / float(max(len_o, len_n))
                    tail_norm = new_norms[j - 1] if t_a >= t_b else new_norms[j - 2]
                    tail_contain_score = _shorter_containment(tail_norm, old_norms[i - 1])
                    tail_contained = (
                        len_ratio >= 0.50
                        and (
                            (max_t <= 0.94 and tail_contain_score >= 0.72)
                            or (max_t <= 0.975 and tail_contain_score >= 0.85)
                        )
                    )
                    if len_ratio >= 0.50 and (
                        (max_s <= 0.95 and (max_s < 0.84 or min_s >= 0.25))
                        or tail_contained
                    ):
                        g_key = (i - 1, 1, j - 2, 2)
                        cached = nm_group_cache.get(g_key)
                        if cached is None:
                            cached = _check_group_content_conservation(
                                [old_norms[i - 1]],
                                [new_norms[j - 2], new_norms[j - 1]],
                                min_comb=DP_SPLIT_MERGE_MIN_SCORE,
                            )
                            nm_group_cache[g_key] = cached
                        ok_cons, comb, _cons_sc = cached
                        if ok_cons and comb >= DP_SPLIT_MERGE_MIN_SCORE:
                            min_tail_gain = 0.04 if max_t <= 0.94 else 0.02
                            significant_gain = (
                                comb >= max_s + 0.05 and (comb >= max_t + 0.04 or max_s < 0.84)
                            ) or (
                                tail_contained and comb >= 0.90 and comb >= max_t + min_tail_gain
                            )
                            if significant_gain:
                                sp_val = dp[i - 1][j - 2] + (2.0 * comb - DP_SPLIT_MERGE_PENALTY)
                                if sp_val > best_val:
                                    best_val = sp_val
                                    best_op = ("group", 1, 2)

                # 2:1 合页（old[i-2..i-1] <-> new[j-1]），严格执行内容消费守恒
                if (
                    i >= 2
                    and len(new_norms[j - 1]) >= 24
                    and len(old_norms[i - 2]) >= 6
                    and len(old_norms[i - 1]) >= 6
                    and (eval_mask is None or eval_mask[i - 2][j - 1] or eval_mask[i - 1][j - 1])
                ):
                    s_a = scores[i - 2][j - 1]
                    s_b = scores[i - 1][j - 1]
                    max_s = s_a if s_a >= s_b else s_b
                    min_s = s_b if s_a >= s_b else s_a
                    t_a = float((pair_info[i - 2][j - 1] or {}).get("textScore") or 0.0)
                    t_b = float((pair_info[i - 1][j - 1] or {}).get("textScore") or 0.0)
                    max_t = t_a if t_a >= t_b else t_b
                    len_o = len(old_norms[i - 2]) + len(old_norms[i - 1])
                    len_n = len(new_norms[j - 1])
                    len_ratio = min(len_o, len_n) / float(max(len_o, len_n))
                    tail_norm = old_norms[i - 1] if t_a >= t_b else old_norms[i - 2]
                    tail_contain_score = _shorter_containment(tail_norm, new_norms[j - 1])
                    tail_contained = (
                        len_ratio >= 0.50
                        and (
                            (max_t <= 0.94 and tail_contain_score >= 0.72)
                            or (max_t <= 0.975 and tail_contain_score >= 0.85)
                        )
                    )
                    if len_ratio >= 0.50 and (
                        (max_s <= 0.95 and (max_s < 0.84 or min_s >= 0.25))
                        or tail_contained
                    ):
                        g_key = (i - 2, 2, j - 1, 1)
                        cached = nm_group_cache.get(g_key)
                        if cached is None:
                            cached = _check_group_content_conservation(
                                [old_norms[i - 2], old_norms[i - 1]],
                                [new_norms[j - 1]],
                                min_comb=DP_SPLIT_MERGE_MIN_SCORE,
                            )
                            nm_group_cache[g_key] = cached
                        ok_cons, comb, _cons_sc = cached
                        if ok_cons and comb >= DP_SPLIT_MERGE_MIN_SCORE:
                            min_tail_gain = 0.04 if max_t <= 0.94 else 0.02
                            significant_gain = (
                                comb >= max_s + 0.05 and (comb >= max_t + 0.04 or max_s < 0.84)
                            ) or (
                                tail_contained and comb >= 0.90 and comb >= max_t + min_tail_gain
                            )
                            if significant_gain:
                                mg_val = dp[i - 2][j - 1] + (2.0 * comb - DP_SPLIT_MERGE_PENALTY)
                                if mg_val > best_val:
                                    best_val = mg_val
                                    best_op = ("group", 2, 1)

                # 有界高阶 N:M 转移（1:3, 3:1, 2:2, 2:3, 3:2）：严格受长度守恒、1:1 非主宰剪枝与内容消费守恒约束
                for a, b in _HIGHER_NM_SHAPES:
                    if i < a or j < b:
                        continue
                    o_slice = old_norms[i - a : i]
                    n_slice = new_norms[j - b : j]
                    if any(len(s) < 6 for s in o_slice) or any(len(s) < 6 for s in n_slice):
                        continue
                    if eval_mask is not None:
                        if not any(
                            eval_mask[oi][nj]
                            for oi in range(i - a, i)
                            for nj in range(j - b, j)
                        ):
                            continue
                    len_o = sum(len(s) for s in o_slice)
                    len_n = sum(len(s) for s in n_slice)
                    if len_o < 24 or len_n < 24:
                        continue
                    if min(len_o, len_n) / float(max(len_o, len_n)) < 0.56:
                        continue
                    # Fast 1:1 dominance pruning: skip higher N:M when an exact 1:1 page match sits inside the rectangle
                    max_cell = 0.0
                    active_cells = 0
                    for oi in range(i - a, i):
                        for nj in range(j - b, j):
                            c_sc = scores[oi][nj]
                            if c_sc > max_cell:
                                max_cell = c_sc
                            if c_sc >= 0.12:
                                active_cells += 1
                    if max_cell >= 0.92 or active_cells < 2:
                        continue
                    # For symmetric N:N (e.g., 2:2), do not collapse clean 1:1 or boundary-spillover pairs
                    # that already preserve 1:1 page correspondence and full visual/object coverage.
                    if a == b:
                        diag_scores = [scores[i - a + k][j - b + k] for k in range(a)]
                        if min(diag_scores) >= DP_MIN_MATCH_SCORE:
                            continue
                        if max(diag_scores) >= 0.65 and all(
                            diag_scores[k] >= DP_MIN_MATCH_SCORE
                            or _shorter_containment(old_norms[i - a + k], new_norms[j - b + k]) >= 0.72
                            for k in range(a)
                        ):
                            continue
                    g_key = (i - a, a, j - b, b)
                    cached = nm_group_cache.get(g_key)
                    if cached is None:
                        cached = _check_group_content_conservation(
                            o_slice,
                            n_slice,
                            min_comb=max(DP_SPLIT_MERGE_MIN_SCORE, 0.78),
                        )
                        nm_group_cache[g_key] = cached
                    ok_cons, comb, _cons_sc = cached
                    if ok_cons and comb >= max_cell + 0.06:
                        nm_gain = float(max(a, b)) * comb - DP_SPLIT_MERGE_PENALTY * float(a + b - 2)
                        nm_val = dp[i - a][j - b] + nm_gain
                        if nm_val > best_val:
                            best_val = nm_val
                            best_op = ("group", a, b)

                dp[i][j] = best_val
                back[i][j] = best_op

        res_matches: list[tuple[int, int]] = []
        res_groups: list[tuple[tuple[int, ...], tuple[int, ...], float, float]] = []
        res_unm_old: set[int] = set()
        res_unm_new: set[int] = set()
        ci, cj = n, m
        while ci > 0 or cj > 0:
            op, da, db = back[ci][cj]
            if op == "match":
                res_matches.append((ci - 1, cj - 1))
                ci -= 1
                cj -= 1
            elif op == "group":
                o_start = ci - da
                n_start = cj - db
                _ok, comb, cons_sc = nm_group_cache[(o_start, da, n_start, db)]
                res_groups.append(
                    (
                        tuple(range(o_start, ci)),
                        tuple(range(n_start, cj)),
                        comb,
                        cons_sc,
                    )
                )
                ci -= da
                cj -= db
            elif op == "delete":
                res_unm_old.add(ci - 1)
                ci -= 1
            else:
                res_unm_new.add(cj - 1)
                cj -= 1
        res_matches.reverse()
        res_groups.reverse()
        return res_matches, res_groups, res_unm_old, res_unm_new

    dp_matches, dp_groups, unmatched_old, unmatched_new = _run_dp()

    # Phase 7A: 当启用候选剪枝时，对所有未匹配、低置信度或低区分度页面执行全行/全列扩展兜底，
    # 消除高频模板页 3-gram 过滤或大幅重排越界导致的候选漏召回。
    if eval_mask is not None:
        old_exact_counts: dict[str, int] = {}
        for _norm in old_norms:
            if _norm:
                old_exact_counts[_norm] = old_exact_counts.get(_norm, 0) + 1
        expand_rows: set[int] = set(unmatched_old)
        expand_cols: set[int] = set(unmatched_new)
        for i, j in dp_matches:
            sc = scores[i][j]
            if sc < CONFIDENT_SCORE:
                expand_rows.add(i)
                expand_cols.add(j)
                continue
            # 1) Clear match already backed by a shared unique anchor (all rare-anchor
            # postings <= 3 were guaranteed to enter eval_mask in Pass 1, and line 924
            # marks `separated=True` whenever sharedUniqueAnchors is non-empty).
            # Require sc >= 0.95 so `sc + 0.05 >= 1.0`, making any un-evaluated
            # `stronger_cross` rival (`best_rival > sc + 0.05`) mathematically impossible.
            has_unique_anchor = len(pair_info[i][j].get("sharedUniqueAnchors") or []) >= 1
            if sc >= 0.95 and has_unique_anchor:
                continue
            # 检查竞争分差：若当前已知竞争对手接近，也扩展整行整列以保证 RIVAL_GAP 严格无遗漏
            best_known_rival = 0.0
            for jj in range(m):
                if jj != j and scores[i][jj] > best_known_rival:
                    best_known_rival = scores[i][jj]
            for ii in range(n):
                if ii != i and scores[ii][j] > best_known_rival:
                    best_known_rival = scores[ii][j]
            # 2) Unique 1:1 exact match whose known rival already falls inside the strict
            # 0.03 margin: no un-evaluated page can beat sc=1.0 or widen (sc - best_rival).
            norm_i = old_norms[i]
            if (
                sc >= 0.995
                and len(norm_i) >= 40
                and norm_i == new_norms[j]
                and old_exact_counts.get(norm_i, 0) == 1
                and len(new_exact_map.get(norm_i) or []) == 1
                and (sc - best_known_rival) < 0.03
            ):
                continue
            if sc - best_known_rival < RIVAL_GAP:
                expand_rows.add(i)
                expand_cols.add(j)
        if expand_rows or expand_cols:
            found_new_candidate = False
            for i in sorted(expand_rows):
                for j in range(m):
                    if eval_mask[i][j]:
                        continue
                    eval_mask[i][j] = True
                    info = score_page_pair(
                        old_pages[i],
                        new_pages[j],
                        old_features=old_feats[i],
                        new_features=new_feats[j],
                        rare_old_anchors=old_rare[i],
                        rare_new_anchors=new_rare[j],
                        rare_old_assets=old_rare_assets[i],
                        rare_new_assets=new_rare_assets[j],
                    )
                    pair_info[i][j] = info
                    sc = float(info["combinedScore"])
                    scores[i][j] = sc
                    if sc >= DP_MIN_MATCH_SCORE:
                        found_new_candidate = True
            for j in sorted(expand_cols):
                for i in range(n):
                    if eval_mask[i][j]:
                        continue
                    eval_mask[i][j] = True
                    info = score_page_pair(
                        old_pages[i],
                        new_pages[j],
                        old_features=old_feats[i],
                        new_features=new_feats[j],
                        rare_old_anchors=old_rare[i],
                        rare_new_anchors=new_rare[j],
                        rare_old_assets=old_rare_assets[i],
                        rare_new_assets=new_rare_assets[j],
                    )
                    pair_info[i][j] = info
                    sc = float(info["combinedScore"])
                    scores[i][j] = sc
                    if sc >= DP_MIN_MATCH_SCORE:
                        found_new_candidate = True
            if found_new_candidate:
                dp_matches, dp_groups, unmatched_old, unmatched_new = _run_dp()

    # 预计算每行/每列的 Top-4 候选索引，消除 _build_top_candidates 多次调用的 O(N log N) 重复排序
    row_top_ranked: list[list[int]] = []
    for i in range(n):
        nz = [jj for jj in range(m) if scores[i][jj] > 0.0]
        nz.sort(key=lambda jj: scores[i][jj], reverse=True)
        row_top_ranked.append(nz[:4])
    col_top_ranked: list[list[int]] = []
    for j in range(m):
        nz = [ii for ii in range(n) if scores[ii][j] > 0.0]
        nz.sort(key=lambda ii: scores[ii][j], reverse=True)
        col_top_ranked.append(nz[:4])

    def _build_top_candidates(i: int, j: int) -> tuple[float, list[dict[str, Any]]]:
        row_ranked = row_top_ranked[i]
        col_ranked = col_top_ranked[j]
        best_rival = 0.0
        for jj in row_ranked:
            if jj != j:
                best_rival = max(best_rival, scores[i][jj])
                break
        for ii in col_ranked:
            if ii != i:
                best_rival = max(best_rival, scores[ii][j])
                break
        top_list: list[dict[str, Any]] = []
        seen_cands: set[tuple[int, int]] = set()
        for jj in row_ranked[:3]:
            seen_cands.add((i, jj))
            inf = pair_info[i][jj]
            top_list.append(
                {
                    "oldPage": old_numbers[i],
                    "newPage": new_numbers[jj],
                    "score": round(scores[i][jj], 4),
                    "textScore": inf.get("textScore"),
                    "anchorScore": inf.get("anchorScore"),
                    "visualScore": inf.get("visualScore"),
                }
            )
        for ii in col_ranked[:2]:
            if (ii, j) not in seen_cands and len(top_list) < 4:
                inf = pair_info[ii][j]
                top_list.append(
                    {
                        "oldPage": old_numbers[ii],
                        "newPage": new_numbers[j],
                        "score": round(scores[ii][j], 4),
                        "textScore": inf.get("textScore"),
                        "anchorScore": inf.get("anchorScore"),
                        "visualScore": inf.get("visualScore"),
                    }
                )
        return best_rival, top_list

    # 先识别 DP 配对中需要释压到未匹配池的模糊/低分离交叉候选，以便阶段 B 优先恢复非单调重排
    prelim_confident: list[tuple[int, int]] = []
    for i, j in dp_matches:
        info = pair_info[i][j]
        sc = scores[i][j]
        best_rival, _ = _build_top_candidates(i, j)
        anchors_hit = len(info.get("sharedUniqueAnchors") or []) >= 1
        tail_aligned = (n - 1 - i) == (m - 1 - j) and (n - 1 - i) <= 2
        if info["isBlankPair"]:
            prelim_confident.append((i, j))
        elif info["isNoTextAssetPair"]:
            vis_sc = info.get("visualScore")
            if (
                anchors_hit
                or (
                    vis_sc is not None
                    and (vis_sc - best_rival >= 0.06 or ((i == j or tail_aligned) and vis_sc >= 0.96))
                )
            ):
                prelim_confident.append((i, j))
        elif info.get("isCrossRepresentationPair"):
            vis_sc = info.get("visualScore")
            if vis_sc is not None and vis_sc >= 0.80 and (vis_sc - best_rival >= 0.05 or i == j):
                prelim_confident.append((i, j))
        elif sc >= CLEAR_MATCH_SCORE and (sc - best_rival >= RIVAL_GAP or anchors_hit):
            prelim_confident.append((i, j))

    prelim_confident_set: set[tuple[int, int]] = set(prelim_confident)
    boundary_anchor_set: set[tuple[int, int]] = set(prelim_confident_set)
    for o_idxs, n_idxs, _comb, _cons_sc in dp_groups:
        for oi in o_idxs:
            for nj in n_idxs:
                boundary_anchor_set.add((oi, nj))

    def _is_monotone_compatible(i: int, j: int) -> bool:
        for ai, aj in prelim_confident:
            if ai < i and aj >= j:
                return False
            if ai > i and aj <= j:
                return False
        return True

    def _is_monotone_bracketed(i: int, j: int) -> bool:
        prev_pairs = [p for p in prelim_confident if p[0] < i]
        next_pairs = [p for p in prelim_confident if p[0] > i]
        if prev_pairs and prev_pairs[-1][1] >= j:
            return False
        if next_pairs and next_pairs[0][1] <= j:
            return False
        near_prev = any(p[0] == i - 1 and p[1] == j - 1 for p in prev_pairs)
        near_next = any(p[0] == i + 1 and p[1] == j + 1 for p in next_pairs)
        if near_prev or near_next:
            return True
        # Propagate monotonic bracketing across bounded runs of repetitive pages (e.g. 30-page cash-value tables)
        # ONLY when bracketed on BOTH ends with identical page span and exact offset alignment.
        if prev_pairs and next_pairs:
            p_i, p_j = prev_pairs[-1]
            q_i, q_j = next_pairs[0]
            span_old = q_i - p_i
            span_new = q_j - p_j
            if 2 <= span_old <= 60 and span_old == span_new and (i - p_i) == (j - p_j):
                return True
            # Allow bounded cascading pagination drift (e.g. 24p vs 27p clauses) where relative offset remains strictly monotonic
            max_drift = min(6, max(2, int(round(0.22 * max(span_old, span_new)))))
            if 2 <= span_old <= 60 and abs(span_old - span_new) <= max_drift and p_i < i < q_i and p_j < j < q_j:
                expected_j = p_j + round((i - p_i) * (span_new / float(span_old)))
                if abs(j - expected_j) <= 1:
                    return True
        # Clean prefix bracketing (e.g. P1..P8 before confident P9..P48 with exact 0-offset alignment)
        if not prev_pairs and next_pairs:
            q_i, q_j = next_pairs[0]
            if 1 <= q_i <= 60 and q_i == q_j and i == j and i < q_i:
                return True
        # Clean suffix bracketing (e.g. trailing pages after last confident anchor with exact tail alignment)
        if prev_pairs and not next_pairs:
            p_i, p_j = prev_pairs[-1]
            if 1 <= (n - 1 - p_i) <= 60 and (n - p_i) == (m - p_j) and (i - p_i) == (j - p_j) and i > p_i:
                return True
        return False

    kept_dp_matches: list[tuple[int, int]] = []
    spillover_dp_set: set[tuple[int, int]] = set()
    suspended_dp: list[tuple[int, int]] = []
    for i, j in dp_matches:
        info = pair_info[i][j]
        sc = scores[i][j]
        best_rival, _ = _build_top_candidates(i, j)
        anchors_list = list(info.get("sharedUniqueAnchors") or [])
        if info["isBlankPair"]:
            kept_dp_matches.append((i, j))
            continue
        if info["isNoTextAssetPair"]:
            vis_sc = info.get("visualScore")
            dhash_sc = info.get("dhashScore")
            vis_rivals = [
                pair_info[i][jj].get("visualScore") or 0.0 for jj in range(m) if jj != j
            ] + [pair_info[ii][j].get("visualScore") or 0.0 for ii in range(n) if ii != i]
            best_vis_rival = max(vis_rivals) if vis_rivals else 0.0
            tail_aligned = (n - 1 - i) == (m - 1 - j) and (n - 1 - i) <= 2 and _is_monotone_compatible(i, j)
            pos_aligned = (i == j) or tail_aligned
            structural_in_place = (
                (n == 1 and m == 1)
                or (_is_monotone_bracketed(i, j) and n == m and i == j)
                or tail_aligned
            ) and (
                (dhash_sc is not None and dhash_sc >= 0.85)
                or _asset_layout_iou(old_pages[i], new_pages[j]) >= 0.70
            )
            if (
                bool(anchors_list)
                or (
                    vis_sc is not None
                    and vis_sc >= 0.85
                    and (vis_sc - best_vis_rival >= 0.06 or (pos_aligned and vis_sc >= 0.96))
                )
                or structural_in_place
            ):
                kept_dp_matches.append((i, j))
            else:
                suspended_dp.append((i, j))
                unmatched_old.add(i)
                unmatched_new.add(j)
            continue

        if info.get("isCrossRepresentationPair"):
            vis_sc = info.get("visualScore")
            if (
                vis_sc is not None
                and vis_sc >= 0.80
                and (
                    vis_sc - best_rival >= 0.05
                    or ((i == j or _is_monotone_bracketed(i, j)) and _is_monotone_compatible(i, j))
                )
            ):
                kept_dp_matches.append((i, j))
            else:
                suspended_dp.append((i, j))
                unmatched_old.add(i)
                unmatched_new.add(j)
            continue

        separated = (
            (sc - best_rival >= RIVAL_GAP)
            or (sc >= 0.96 and sc - best_rival >= 0.03)
            or bool(anchors_list)
            or (n == 1 and m == 1)
        )
        # Check if any rival cross-match has strictly superior score AND shared unique anchors
        # (catches adjacent swaps like P5<->P6 where P5-vs-P5 scores 0.96 without anchors while P5-vs-P6 scores 1.0 with anchors!)
        best_rival_has_anchors = False
        for jj in row_top_ranked[i]:
            if jj != j and scores[i][jj] > sc + 0.015 and bool(pair_info[i][jj].get("sharedUniqueAnchors")):
                best_rival_has_anchors = True
                break
        if not best_rival_has_anchors:
            for ii in col_top_ranked[j]:
                if ii != i and scores[ii][j] > sc + 0.015 and bool(pair_info[ii][j].get("sharedUniqueAnchors")):
                    best_rival_has_anchors = True
                    break
        # Fail-Closed guard against unequal-count duplicate ties (e.g. 1 old page tying 2 identical new pages):
        # never let bracketed_strong force-confirm an exact tie when page counts differ!
        is_unequal_duplicate_tie = (n != m) and (best_rival >= sc - 0.005)
        bracketed_strong = (
            sc >= 0.86
            and not is_unequal_duplicate_tie
            and _is_monotone_bracketed(i, j)
            and (sc > best_rival + 0.005 or n == m)
        )
        # 若另一侧存在明显高于当前分数的交叉候选，强制解放给阶段 B 尝试重排恢复
        stronger_cross = (best_rival > sc + 0.05) or (not anchors_list and best_rival_has_anchors)
        if not stronger_cross and sc >= CLEAR_MATCH_SCORE and (separated or bracketed_strong):
            kept_dp_matches.append((i, j))
            continue

        # 局部跨页溢出边界恢复（如 7页->5页 末尾页被上一页吃掉大半内容，或 11页->10页 紧邻拆合页的双侧重排页，
        # 要求唯一领先全篇竞争页且满足单调边界锚定约束）
        partial_spillover = False
        if (
            not stronger_cross
            and 0.48 <= sc < CLEAR_MATCH_SCORE
            and (sc - best_rival >= RIVAL_GAP)
            and _is_monotone_compatible(i, j)
            and ((i - 1, j - 1) in boundary_anchor_set or (i + 1, j + 1) in boundary_anchor_set)
        ):
            cont = _shorter_containment(old_norms[i], new_norms[j])
            comb_ok = cont >= 0.72
            if not comb_ok and (i - 1, j - 1) in prelim_confident_set:
                comb_prev = _page_score(old_norms[i - 1] + old_norms[i], new_norms[j - 1] + new_norms[j]) or 0.0
                comb_ok = comb_prev >= 0.84
            if not comb_ok and (i + 1, j + 1) in prelim_confident_set:
                comb_next = _page_score(old_norms[i] + old_norms[i + 1], new_norms[j] + new_norms[j + 1]) or 0.0
                comb_ok = comb_next >= 0.84
            if not comb_ok and sc >= 0.52 and float(info.get("textScore") or 0.0) >= 0.48 and (sc - best_rival >= 0.18):
                comb_ok = True
            if comb_ok:
                partial_spillover = True

        # 级联重排邻页溢出消歧（如 24页->27页 条款连续跨页漂移：仅紧邻页 j±1/i±1 接近，非邻页显著分离，
        # 且严格排除同侧重复模板页，确保真正的重复页依然 Fail-Closed 停留在 uncertain）
        adjacent_spillover = False
        if (
            not partial_spillover
            and not stronger_cross
            and sc >= 0.54
            and _is_monotone_compatible(i, j)
        ):
            non_adj_rivals = [
                scores[i][jj] for jj in range(m) if abs(jj - j) > 1
            ] + [scores[ii][j] for ii in range(n) if abs(ii - i) > 1]
            best_non_adj = max(non_adj_rivals) if non_adj_rivals else 0.0
            close_adj_new = [
                jj for jj in (j - 1, j + 1) if 0 <= jj < m and scores[i][jj] > sc - RIVAL_GAP
            ]
            close_adj_old = [
                ii for ii in (i - 1, i + 1) if 0 <= ii < n and scores[ii][j] > sc - RIVAL_GAP
            ]
            if (sc - best_non_adj >= RIVAL_GAP) and (close_adj_new or close_adj_old):
                # 同侧重复页 Fail-Closed 守卫：若紧邻竞争页与当前页本身高度同构，拒绝判定为跨页溢出
                not_duplicate = all(
                    (_page_score(new_norms[j], new_norms[jj]) or 0.0) < 0.72 for jj in close_adj_new
                ) and all(
                    (_page_score(old_norms[i], old_norms[ii]) or 0.0) < 0.72 for ii in close_adj_old
                )
                if not_duplicate:
                    comb_gain = False
                    for jj in close_adj_new:
                        lo, hi = (j, jj) if j < jj else (jj, j)
                        c_sc = _page_score(old_norms[i], new_norms[lo] + new_norms[hi]) or 0.0
                        if c_sc >= sc + 0.04 or c_sc >= 0.70:
                            comb_gain = True
                            break
                    if not comb_gain:
                        for ii in close_adj_old:
                            lo, hi = (i, ii) if i < ii else (ii, i)
                            c_sc = _page_score(old_norms[lo] + old_norms[hi], new_norms[j]) or 0.0
                            if c_sc >= sc + 0.04 or c_sc >= 0.70:
                                comb_gain = True
                                break
                    if comb_gain or (
                        sc >= CLEAR_MATCH_SCORE
                        and (sc - best_non_adj >= 0.20)
                        and _is_monotone_bracketed(i, j)
                    ):
                        adjacent_spillover = True

        if partial_spillover or adjacent_spillover:
            kept_dp_matches.append((i, j))
            spillover_dp_set.add((i, j))
        else:
            suspended_dp.append((i, j))
            unmatched_old.add(i)
            unmatched_new.add(j)

    # -----------------------------------------------------------------------
    # 阶段 B：未匹配池的锚点/高分/资产指纹验证非单调重排恢复
    # -----------------------------------------------------------------------
    reordered_pairs: list[tuple[int, int]] = []
    if unmatched_old and unmatched_new:
        rem_candidates: list[tuple[float, int, int]] = []
        for i in sorted(unmatched_old):
            for j in sorted(unmatched_new):
                if old_blanks[i] or new_blanks[j]:
                    continue
                sc = scores[i][j]
                if sc >= 0.72:
                    rem_candidates.append((sc, i, j))
        rem_candidates.sort(reverse=True)
        rem_used_o: set[int] = set()
        rem_used_n: set[int] = set()
        for sc, i, j in rem_candidates:
            if i in rem_used_o or j in rem_used_n:
                continue
            rem_old_avail = [ii for ii in unmatched_old if ii not in rem_used_o]
            rem_new_avail = [jj for jj in unmatched_new if jj not in rem_used_n]
            best_j = max(rem_new_avail, key=lambda jj: scores[i][jj])
            best_i = max(rem_old_avail, key=lambda ii: scores[ii][j])
            if best_j != j or best_i != i:
                continue
            rivals = [scores[i][jj] for jj in rem_new_avail if jj != j] + [
                scores[ii][j] for ii in rem_old_avail if ii != i
            ]
            best_rival = max(rivals) if rivals else 0.0
            info = pair_info[i][j]
            anchors_hit = len(info.get("sharedUniqueAnchors") or []) >= 1
            txt_sc = info.get("textScore")
            vis_sc = info.get("visualScore")
            verified = (
                (anchors_hit and sc - best_rival >= 0.02)
                or (txt_sc is not None and txt_sc >= 0.82 and sc - best_rival >= RIVAL_GAP)
                or (
                    (not old_norms[i] and not new_norms[j])
                    and vis_sc is not None
                    and vis_sc >= 0.85
                    and sc - best_rival >= RIVAL_GAP
                )
                or (
                    bool(info.get("isChromeOnlyPair"))
                    and vis_sc is not None
                    and vis_sc >= 0.85
                    and sc - best_rival >= RIVAL_GAP
                )
            )
            if verified:
                reordered_pairs.append((i, j))
                rem_used_o.add(i)
                rem_used_n.add(j)
                unmatched_old.discard(i)
                unmatched_new.discard(j)

    # -----------------------------------------------------------------------
    # 阶段 C-Fallback：零 AI 有界确定性消歧与严格模式双轨映射（Track A 物理页序 + Track B 内容关联）
    # -----------------------------------------------------------------------
    def _feat_view(info: dict[str, Any]) -> dict[str, Any]:
        return {
            "textScore": info.get("textScore"),
            "anchorScore": info.get("anchorScore"),
            "assetScore": info.get("assetScore"),
            "tableScore": info.get("tableScore"),
            "visualScore": info.get("visualScore"),
            "geometryScore": info.get("geometryScore"),
        }

    fallback_confirmed: list[tuple[int, int, str, str, str]] = []
    fallback_notes: dict[tuple[int, int], str] = {}

    def _page_is_corrupt_or_unreadable(page: dict[str, Any]) -> bool:
        if page.get("error"):
            return True
        if bool(page.get("garbledNativeText")) and not (page.get("ocrBlocks") or []) and not int(page.get("imageCount") or 0):
            return True
        return False

    # F1: 有界 1-bit ImageMask XOR 消歧（最多对比 3 个竞争对手，零 OCR/AI）
    if suspended_dp and old_doc_handle is not None and new_doc_handle is not None:
        try:
            from app.services.document_ai.imagemask_comparator import compare_imagemask_open_docs
        except Exception:
            compare_imagemask_open_docs = None  # type: ignore[assignment]
        if compare_imagemask_open_docs is not None:
            for i, j in list(suspended_dp):
                if i not in unmatched_old or j not in unmatched_new:
                    continue
                if _page_is_corrupt_or_unreadable(old_pages[i]) or _page_is_corrupt_or_unreadable(new_pages[j]):
                    continue
                info = pair_info[i][j]
                o_has_mask = bool((old_feats[i].get("assets") or {}).get("hasImageMask"))
                n_has_mask = bool((new_feats[j].get("assets") or {}).get("hasImageMask"))
                if not (o_has_mask or n_has_mask or info.get("isNoTextAssetPair") or info.get("isChromeOnlyPair")):
                    continue
                fallback_notes[(i, j)] = "imagemask_1bit_checked"
                try:
                    im_res = compare_imagemask_open_docs(
                        old_doc_handle,
                        new_doc_handle,
                        old_page_no=old_numbers[i],
                        new_page_no=new_numbers[j],
                    )
                except Exception:
                    continue
                if not im_res.eligible:
                    continue
                rival_js = [jj for jj in row_top_ranked[i] if jj != j]
                for adj_j in (j - 1, j + 1):
                    if 0 <= adj_j < m and adj_j != j and adj_j not in rival_js:
                        rival_js.append(adj_j)
                rival_js = rival_js[:3]
                if im_res.exact_match:
                    rival_exact = False
                    for rj in rival_js:
                        try:
                            r_res = compare_imagemask_open_docs(
                                old_doc_handle,
                                new_doc_handle,
                                old_page_no=old_numbers[i],
                                new_page_no=new_numbers[rj],
                            )
                            if r_res.eligible and r_res.exact_match:
                                rival_exact = True
                                break
                        except Exception:
                            continue
                    if not rival_exact:
                        unmatched_old.discard(i)
                        unmatched_new.discard(j)
                        fallback_confirmed.append(
                            (
                                i,
                                j,
                                "fallback_imagemask",
                                "imagemask_1bit_disambiguation",
                                "确定性回退确认：1-bit ImageMask 原始分辨率精确一致且优于竞争页",
                            )
                        )
                elif im_res.changed_pixel_strips <= 16 and (i == j or _is_monotone_compatible(i, j)):
                    clearly_better = True
                    for rj in rival_js:
                        try:
                            r_res = compare_imagemask_open_docs(
                                old_doc_handle,
                                new_doc_handle,
                                old_page_no=old_numbers[i],
                                new_page_no=new_numbers[rj],
                            )
                            if r_res.eligible and r_res.changed_pixel_strips < max(4, im_res.changed_pixel_strips * 3):
                                clearly_better = False
                                break
                        except Exception:
                            continue
                    if clearly_better:
                        unmatched_old.discard(i)
                        unmatched_new.discard(j)
                        fallback_confirmed.append(
                            (
                                i,
                                j,
                                "fallback_imagemask",
                                "imagemask_1bit_disambiguation",
                                f"确定性回退确认：1-bit ImageMask 局部差异条带显著少于竞争页（{im_res.changed_pixel_strips} 条带）",
                            )
                        )

    # F2: 完全一致重复页等价消歧（仅当双侧重复页内容完全等价且重数严格相等时才消歧；
    # 若重数不等或仅为相似模板页，则继续保持 Fail-Closed 停留在 uncertain！）
    if suspended_dp:
        def _exact_page_sig(page: dict[str, Any], pf: dict[str, Any]) -> tuple[Any, ...]:
            norm = str(page.get("normText") or "")
            raw_text = str(page.get("rawText") or "")
            raw_hash = str(page.get("rawContentHash") or "")
            digs = tuple(sorted(_page_body_asset_digests(page, pf)))
            dh = str((pf.get("visual") or {}).get("dhash") or page.get("pageVisualHash") or "")
            return (
                norm,
                raw_text,
                raw_hash,
                digs,
                dh,
                round(float(page.get("width") or 0.0), 1),
                round(float(page.get("height") or 0.0), 1),
            )

        rem_old_by_sig: dict[tuple[Any, ...], list[int]] = {}
        rem_new_by_sig: dict[tuple[Any, ...], list[int]] = {}
        for oi in sorted(unmatched_old):
            if _page_is_corrupt_or_unreadable(old_pages[oi]):
                continue
            sig = _exact_page_sig(old_pages[oi], old_feats[oi])
            if sig[0] or sig[2] or sig[3] or sig[4]:
                rem_old_by_sig.setdefault(sig, []).append(oi)
        for nj in sorted(unmatched_new):
            if _page_is_corrupt_or_unreadable(new_pages[nj]):
                continue
            sig = _exact_page_sig(new_pages[nj], new_feats[nj])
            if sig[0] or sig[2] or sig[3] or sig[4]:
                rem_new_by_sig.setdefault(sig, []).append(nj)

        for sig, o_grp in rem_old_by_sig.items():
            n_grp = rem_new_by_sig.get(sig) or []
            if len(o_grp) < 2 or len(o_grp) != len(n_grp):
                continue
            if all(_is_monotone_compatible(oi, nj) for oi, nj in zip(o_grp, n_grp)):
                for oi, nj in zip(o_grp, n_grp):
                    unmatched_old.discard(oi)
                    unmatched_new.discard(nj)
                    fallback_confirmed.append(
                        (
                            oi,
                            nj,
                            "fallback_duplicate_equiv",
                            "exact_duplicate_equivalence",
                            f"确定性回退确认：双侧完全等价重复页（各 {len(o_grp)} 页），按单调页序配对不影响差异与裁决",
                        )
                    )

    # F3: 严格模式双轨回退（Track A 物理页序核验 + 保留 Track B 内容关联候选证据）
    # 仅在严格模式、页数相等、物理同页序、双侧可读、无更强跨页竞争对手且具备基本结构相容性时生效
    if strict_mode and suspended_dp and n == m:
        for i, j in list(suspended_dp):
            if i != j or i not in unmatched_old or j not in unmatched_new:
                continue
            if old_blanks[i] or new_blanks[j]:
                continue
            if _page_is_corrupt_or_unreadable(old_pages[i]) or _page_is_corrupt_or_unreadable(new_pages[j]):
                fallback_notes[(i, j)] = "strict_track_a_blocked_unreadable"
                continue
            info = pair_info[i][j]
            sc = scores[i][j]
            best_rival, _ = _build_top_candidates(i, j)
            geom_sc = float(info.get("geometryScore") or 0.0)
            vis_sc = float(info.get("visualScore") or 0.0)
            has_stronger_cross = best_rival > sc + 0.05
            if not has_stronger_cross and (sc >= 0.48 or (geom_sc >= 0.75 and vis_sc >= 0.55)):
                unmatched_old.discard(i)
                unmatched_new.discard(j)
                fallback_confirmed.append(
                    (
                        i,
                        j,
                        "track_a_physical_fallback",
                        "strict_track_a_physical_order",
                        "严格模式双轨确认：Track A 物理页序一致且双侧可读，保留 Track B 内容关联候选并执行全量逐项核验",
                    )
                )
            else:
                fallback_notes[(i, j)] = "strict_track_a_ineligible"

    # -----------------------------------------------------------------------
    # 阶段 C：最终输出（含确信对、确定性回退确认对、重排对、显式 uncertain、拆合与孤立页）
    # -----------------------------------------------------------------------
    pairs: list[dict[str, Any]] = []

    for i, j in kept_dp_matches:
        info = pair_info[i][j]
        sc = scores[i][j]
        best_rival, top_cands = _build_top_candidates(i, j)
        anchors_list = list(info.get("sharedUniqueAnchors") or [])
        feat_view = _feat_view(info)
        is_cross_repr = bool(info.get("isCrossRepresentationPair"))

        if info["isBlankPair"]:
            pairs.append(
                _pair(
                    "one_to_one",
                    [old_numbers[i]],
                    [new_numbers[j]],
                    1.0,
                    True,
                    False,
                    "全局对齐下双方对应页均为空白页，按一对一处理",
                    feature_scores=feat_view,
                    shared_unique_anchors=[],
                    top_candidates=top_cands,
                    mapping_status="confirmed",
                    mapping_track="track_b_content",
                )
            )
            continue

        if info["isNoTextAssetPair"]:
            vis_sc = float(info.get("visualScore") or sc)
            pairs.append(
                _pair(
                    "one_to_one",
                    [old_numbers[i]],
                    [new_numbers[j]],
                    vis_sc,
                    True,
                    vis_sc < 0.92 and i != j and not anchors_list,
                    "全局对齐下无原生文字页主体资产指纹与视觉特征显著最佳对应",
                    feature_scores=feat_view,
                    shared_unique_anchors=anchors_list,
                    top_candidates=top_cands,
                    mapping_status="confirmed",
                    mapping_track="track_b_content",
                )
            )
            continue

        if is_cross_repr:
            vis_sc = float(info.get("visualScore") or sc)
            pairs.append(
                _pair(
                    "one_to_one",
                    [old_numbers[i]],
                    [new_numbers[j]],
                    sc,
                    True,
                    False,
                    "跨表示页面关联确认（原生文本页与扫描/图像页视觉形态匹配），交由下游视觉与 OCR 核验",
                    feature_scores=feat_view,
                    shared_unique_anchors=anchors_list,
                    top_candidates=top_cands,
                    mapping_status="confirmed",
                    mapping_track="track_b_content",
                    cross_representation=True,
                )
            )
            continue

        weak = sc < CONFIDENT_SCORE and not anchors_list
        is_spillover = (i, j) in spillover_dp_set
        reason = (
            "全局对齐与跨页文本溢出印证匹配，已交由全局重排窗口核验"
            if is_spillover
            else (
                "全局最优匹配且唯一业务/资产锚点印证"
                if anchors_list
                else (
                    "全局对齐与邻页单调约束匹配，低分部分标记复核"
                    if weak
                    else "全局最优匹配且特征显著领先竞争页"
                )
            )
        )
        pairs.append(
            _pair(
                "one_to_one",
                [old_numbers[i]],
                [new_numbers[j]],
                sc,
                True,
                weak,
                reason,
                feature_scores=feat_view,
                shared_unique_anchors=anchors_list,
                top_candidates=top_cands,
                reflow_spillover=is_spillover,
                mapping_status="confirmed",
                mapping_track="track_b_content",
            )
        )

    for i, j, m_track, fb_name, fb_reason in fallback_confirmed:
        info = pair_info[i][j]
        sc = scores[i][j]
        _rival, top_cands = _build_top_candidates(i, j)
        pairs.append(
            _pair(
                "one_to_one",
                [old_numbers[i]],
                [new_numbers[j]],
                sc,
                True,
                False,
                fb_reason,
                feature_scores=_feat_view(info),
                shared_unique_anchors=list(info.get("sharedUniqueAnchors") or []),
                top_candidates=top_cands,
                mapping_status="confirmed_via_fallback",
                mapping_track=m_track,
                fallback_attempted=fb_name,
                track_b_candidates=top_cands if m_track == "track_a_physical_fallback" else None,
            )
        )

    # 若阶段 B 与阶段 C-Fallback 均未消化掉暂挂的模糊对且其本身具备一定相似度，则显式记为 uncertain
    for i, j in suspended_dp:
        if i not in unmatched_old or j not in unmatched_new:
            continue
        info = pair_info[i][j]
        sc = scores[i][j]
        vis_sc = info.get("visualScore")
        threshold = 0.65 if info["isNoTextAssetPair"] else 0.52
        metric_val = float(vis_sc or 0.0) if info["isNoTextAssetPair"] else sc
        if _page_is_corrupt_or_unreadable(old_pages[i]) or _page_is_corrupt_or_unreadable(new_pages[j]):
            unmatched_old.discard(i)
            unmatched_new.discard(j)
            _rival, top_cands = _build_top_candidates(i, j)
            pairs.append(
                _pair(
                    "unreadable",
                    [old_numbers[i]],
                    [new_numbers[j]],
                    sc,
                    False,
                    True,
                    "页面解析损坏或不可读，缺乏有效证据，需人工复核",
                    feature_scores=_feat_view(info),
                    shared_unique_anchors=list(info.get("sharedUniqueAnchors") or []),
                    top_candidates=top_cands,
                    mapping_status="unreadable",
                    mapping_track="track_b_content",
                    fallback_attempted=fallback_notes.get((i, j), "unreadable_guard"),
                )
            )
            continue
        if metric_val >= threshold:
            unmatched_old.discard(i)
            unmatched_new.discard(j)
            _rival, top_cands = _build_top_candidates(i, j)
            pairs.append(
                _pair(
                    "uncertain",
                    [old_numbers[i]],
                    [new_numbers[j]],
                    sc,
                    False,
                    True,
                    "存在高度相似竞争页且确定性消歧未解决，拒绝强配，需人工复核",
                    feature_scores=_feat_view(info),
                    shared_unique_anchors=list(info.get("sharedUniqueAnchors") or []),
                    top_candidates=top_cands,
                    mapping_status="ambiguous_manual_review",
                    mapping_track="track_b_content",
                    fallback_attempted=fallback_notes.get((i, j), "deterministic_rivals_unresolved"),
                )
            )

    for i, j in reordered_pairs:
        info = pair_info[i][j]
        sc = scores[i][j]
        _rival, top_cands = _build_top_candidates(i, j)
        anchors_list = list(info.get("sharedUniqueAnchors") or [])
        feat_view = _feat_view(info)
        pairs.append(
            _pair(
                "one_to_one",
                [old_numbers[i]],
                [new_numbers[j]],
                sc,
                True,
                True,
                "通过唯一锚点与高分特征验证检测到页面顺序重排",
                feature_scores=feat_view,
                shared_unique_anchors=anchors_list,
                reordered=True,
                top_candidates=top_cands,
                mapping_status="page_reordered",
                mapping_track="track_b_content",
            )
        )

    for o_idxs, n_idxs, comb, cons_sc in dp_groups:
        o_pnos = [old_numbers[oi] for oi in o_idxs]
        n_pnos = [new_numbers[nj] for nj in n_idxs]
        a_cnt = len(o_pnos)
        b_cnt = len(n_pnos)
        if a_cnt == 1 and b_cnt >= 2:
            rel_name = "split_candidate"
            rel_reason = f"全局 DP 对齐识别：单旧页与连续 {b_cnt} 新页拼接满足内容守恒（1:{b_cnt} 拆页候选），需人工复核"
        elif a_cnt >= 2 and b_cnt == 1:
            rel_name = "merge_candidate"
            rel_reason = f"全局 DP 对齐识别：连续 {a_cnt} 旧页拼接与单新页满足内容守恒（{a_cnt}:1 合页候选），需人工复核"
        else:
            rel_name = "nm_reflow_group"
            rel_reason = f"全局 DP 对齐识别：连续 {a_cnt} 旧页与连续 {b_cnt} 新页满足内容守恒（{a_cnt}:{b_cnt} 有界跨页重排组），需人工复核"
        pairs.append(
            _pair(
                rel_name,
                o_pnos,
                n_pnos,
                comb,
                False,
                True,
                rel_reason,
                conservation_score=cons_sc,
                mapping_status="split_or_merge",
                mapping_track="track_b_content",
            )
        )

    # 双侧物理同位不可读/严重损坏页直接显式输出 unreadable（不混淆为 missing + added）
    for i in sorted(list(unmatched_old)):
        if i in unmatched_new and (_page_is_corrupt_or_unreadable(old_pages[i]) or _page_is_corrupt_or_unreadable(new_pages[i])):
            if old_pages[i].get("error") or new_pages[i].get("error"):
                unmatched_old.discard(i)
                unmatched_new.discard(i)
                pairs.append(
                    _pair(
                        "unreadable",
                        [old_numbers[i]],
                        [new_numbers[i]],
                        None,
                        False,
                        True,
                        "页面解析异常或内容严重损坏，无法完成可靠内容匹配，需人工复核",
                        mapping_status="unreadable",
                        mapping_track="track_b_content",
                        fallback_attempted="unreadable_guard",
                    )
                )

    for i in sorted(unmatched_old):
        page = old_pages[i]
        reason = "旧版该页未在全局序列对齐中找到对应页（删页/多余页）"
        if page.get("error"):
            reason = "旧版该页解析异常或内容损坏，无法匹配对应页"
        elif not page.get("textExtractable") and (page.get("imageCount") or page.get("drawingCount")):
            reason = "旧版无原生文字资产页未找到视觉匹配对象，不能按页码强配"
        pairs.append(
            _pair(
                "missing",
                [old_numbers[i]],
                [],
                None,
                False,
                True,
                reason,
                mapping_status="unreadable" if page.get("error") else "page_missing",
                mapping_track="track_b_content",
            )
        )

    for j in sorted(unmatched_new):
        page = new_pages[j]
        reason = "新版该页未在全局序列对齐中找到对应页（新增页）"
        if page.get("error"):
            reason = "新版该页解析异常或内容损坏，无法匹配对应页"
        elif not page.get("textExtractable") and (page.get("imageCount") or page.get("drawingCount")):
            reason = "新版无原生文字资产页未找到视觉匹配对象，不能按页码强配"
        pairs.append(
            _pair(
                "added",
                [],
                [new_numbers[j]],
                None,
                False,
                True,
                reason,
                mapping_status="unreadable" if page.get("error") else "page_added",
                mapping_track="track_b_content",
            )
        )

    pairs.sort(key=lambda item: (item["oldPage"] or 10**6, item["newPage"] or 10**6, item["relation"]))
    return pairs


def match_pages_legacy(old_pages: list[dict[str, Any]], new_pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """旧版局部互选页面匹配逻辑（保留仅用于内部基准对照，生产路径不再默认调用）。"""
    old_norms = [page.get("normText") or "" for page in old_pages]
    new_norms = [page.get("normText") or "" for page in new_pages]
    old_numbers = [int(page["pageNumber"]) for page in old_pages]
    new_numbers = [int(page["pageNumber"]) for page in new_pages]
    scores: list[list[float | None]] = [
        [_page_score(old_norms[i], new_norms[j]) for j in range(len(new_pages))]
        for i in range(len(old_pages))
    ]

    def best_new(i: int, blocked_new: set[int]) -> tuple[float, int] | None:
        found: tuple[float, int] | None = None
        for j in range(len(new_pages)):
            if j in blocked_new or scores[i][j] is None:
                continue
            score = scores[i][j] or 0.0
            if score < CANDIDATE_SCORE:
                continue
            rank = _rank(score, i, j)
            if found is None or rank > found[0]:
                found = (rank, j)
        return found

    def best_old(j: int, blocked_old: set[int]) -> tuple[float, int] | None:
        found: tuple[float, int] | None = None
        for i in range(len(old_pages)):
            if i in blocked_old or scores[i][j] is None:
                continue
            score = scores[i][j] or 0.0
            if score < CANDIDATE_SCORE:
                continue
            rank = _rank(score, i, j)
            if found is None or rank > found[0]:
                found = (rank, i)
        return found

    used_old: set[int] = set()
    used_new: set[int] = set()
    pairs: list[dict[str, Any]] = []

    for i, old_page in enumerate(old_pages):
        if i >= len(new_pages):
            break
        new_page = new_pages[i]
        if old_norms[i] or new_norms[i]:
            continue
        if any(
            int(page.get("imageCount") or 0) or int(page.get("drawingCount") or 0)
            for page in (old_page, new_page)
        ):
            continue
        used_old.add(i)
        used_new.add(i)
        pairs.append(
            _pair(
                "one_to_one",
                [old_numbers[i]],
                [new_numbers[i]],
                1.0,
                True,
                False,
                "两页都没有原生文字、图片和矢量，按页序配对",
            )
        )

    candidates: list[tuple[float, float, int, int]] = []
    for i in range(len(old_pages)):
        for j in range(len(new_pages)):
            score = scores[i][j]
            if score is None or score < CANDIDATE_SCORE:
                continue
            candidates.append((_rank(score, i, j), score, i, j))
    candidates.sort(reverse=True)

    def take_mutual(confident_only: bool) -> None:
        for _rank_value, score, i, j in candidates:
            if i in used_old or j in used_new:
                continue
            left = best_new(i, used_new)
            right = best_old(j, used_old)
            if left is None or right is None or left[1] != j or right[1] != i:
                continue
            rivals = [
                scores[i][k] or 0.0
                for k in range(len(new_pages))
                if k != j and scores[i][k] is not None
            ]
            best_rival = max(rivals) if rivals else 0.0
            separated = not rivals or score - best_rival >= RIVAL_GAP
            positional_exact = i == j and score >= 0.995
            confident = (score >= CLEAR_MATCH_SCORE and separated) or positional_exact
            if confident_only and not confident:
                continue
            if not confident_only and confident:
                continue
            used_old.add(i)
            used_new.add(j)
            if confident:
                weak = score < CONFIDENT_SCORE
                pairs.append(
                    _pair(
                        "one_to_one",
                        [old_numbers[i]],
                        [new_numbers[j]],
                        score,
                        True,
                        weak,
                        "文字特征是明确的最佳对应。相似度偏低时仍逐块比较，并标记页面配对需要复核"
                        if weak
                        else "文字特征互相最佳且高于确信阈值",
                    )
                )
            else:
                pairs.append(
                    _pair(
                        "uncertain",
                        [old_numbers[i]],
                        [new_numbers[j]],
                        score,
                        False,
                        True,
                        "页面有相似文字，但存在接近的竞争页，不据此逐块判定",
                    )
                )

    take_mutual(confident_only=True)

    def remaining(used: set[int], total: int) -> list[int]:
        return [index for index in range(total) if index not in used]

    for i in remaining(used_old, len(old_pages)):
        for j in remaining(used_new, len(new_pages)):
            if j + 1 not in remaining(used_new, len(new_pages)):
                continue
            combined = _page_score(old_norms[i], new_norms[j] + new_norms[j + 1])
            if combined is None or combined < CONFIDENT_SCORE:
                continue
            half_a = scores[i][j] or 0.0
            half_b = scores[i][j + 1] or 0.0
            if half_a >= CONFIDENT_SCORE or half_b >= CONFIDENT_SCORE:
                continue
            used_old.add(i)
            used_new.add(j)
            used_new.add(j + 1)
            pairs.append(
                _pair(
                    "split_candidate",
                    [old_numbers[i]],
                    [new_numbers[j], new_numbers[j + 1]],
                    combined,
                    False,
                    True,
                    "旧页文字与连续两张新页拼接后相似，作为拆页候选，需人工复核",
                )
            )
            break

    for j in remaining(used_new, len(new_pages)):
        for i in remaining(used_old, len(old_pages)):
            if i + 1 not in remaining(used_old, len(old_pages)):
                continue
            combined = _page_score(old_norms[i] + old_norms[i + 1], new_norms[j])
            if combined is None or combined < CONFIDENT_SCORE:
                continue
            used_new.add(j)
            used_old.add(i)
            used_old.add(i + 1)
            pairs.append(
                _pair(
                    "merge_candidate",
                    [old_numbers[i], old_numbers[i + 1]],
                    [new_numbers[j]],
                    combined,
                    False,
                    True,
                    "连续两张旧页拼接后与新页相似，作为合页候选，需人工复核",
                )
            )
            break

    take_mutual(confident_only=False)

    rem_no_text_old = [i for i in remaining(used_old, len(old_pages)) if not old_norms[i]]
    rem_no_text_new = [j for j in remaining(used_new, len(new_pages)) if not new_norms[j]]
    if rem_no_text_old and rem_no_text_new:
        v_matrix: dict[tuple[int, int], float] = {}
        for i in rem_no_text_old:
            for j in rem_no_text_new:
                v_score = _visual_score(old_pages[i], new_pages[j])
                if v_score is not None:
                    v_matrix[(i, j)] = v_score
        v_cands = sorted(
            [
                (_rank(score, i, j), score, i, j)
                for (i, j), score in v_matrix.items()
                if score >= 0.85
            ],
            reverse=True,
        )
        for _rv, score, i, j in v_cands:
            if i in used_old or j in used_new:
                continue
            avail_new = [jj for jj in rem_no_text_new if jj not in used_new and (i, jj) in v_matrix]
            avail_old = [ii for ii in rem_no_text_old if ii not in used_old and (ii, j) in v_matrix]
            if not avail_new or not avail_old:
                continue
            best_j = max(avail_new, key=lambda jj: _rank(v_matrix[(i, jj)], i, jj))
            best_i = max(avail_old, key=lambda ii: _rank(v_matrix[(ii, j)], ii, j))
            if best_j != j or best_i != i:
                continue
            rivals = [v_matrix[(i, jj)] for jj in avail_new if jj != j]
            best_rival = max(rivals) if rivals else 0.0
            if (rivals and score - best_rival < 0.06) and not (i == j and score >= 0.96):
                continue
            used_old.add(i)
            used_new.add(j)
            pairs.append(
                _pair(
                    "one_to_one",
                    [old_numbers[i]],
                    [new_numbers[j]],
                    score,
                    True,
                    False,
                    "无文字页面视觉特征互相最佳对应",
                )
            )

    for i in remaining(used_old, len(old_pages)):
        if i >= len(new_pages) or i in used_new:
            continue
        if old_norms[i] or new_norms[i]:
            continue
        used_old.add(i)
        used_new.add(i)
        old_page = old_pages[i]
        new_page = new_pages[i]
        has_assets = bool(
            old_page.get("imageCount")
            or old_page.get("drawingCount")
            or new_page.get("imageCount")
            or new_page.get("drawingCount")
        )
        pairs.append(
            _pair(
                "one_to_one" if has_assets else "unreadable",
                [old_numbers[i]],
                [new_numbers[i]],
                None,
                bool(has_assets),
                not has_assets,
                "两侧均无原生文字，按页序比较图片、矢量和视觉"
                if has_assets
                else "两页都没有可提取的原生文字，只按页序搁置，不判断内容一致",
            )
        )

    for i in remaining(used_old, len(old_pages)):
        page = old_pages[i]
        reason = "打印服务商这一页没有找到确信对应页"
        if not page.get("textExtractable") and (page.get("imageCount") or page.get("drawingCount")):
            reason = "打印服务商这一页没有可提取文字，且含图片或矢量，不能按页码强行配对"
        pairs.append(_pair("missing", [old_numbers[i]], [], None, False, True, reason))

    for j in remaining(used_new, len(new_pages)):
        page = new_pages[j]
        reason = "打印平台这一页没有找到确信对应页"
        if not page.get("textExtractable") and (page.get("imageCount") or page.get("drawingCount")):
            reason = "打印平台这一页没有可提取文字，且含图片或矢量，不能按页码强行配对"
        pairs.append(_pair("added", [], [new_numbers[j]], None, False, True, reason))

    pairs.sort(key=lambda item: (item["oldPage"] or 10**6, item["newPage"] or 10**6, item["relation"]))
    return pairs
