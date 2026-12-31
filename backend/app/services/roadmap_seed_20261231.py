from __future__ import annotations

from typing import Any

SEED_ROADMAP_ENTRIES_20261231: list[dict[str, Any]] = [
    {
        "id": "RM-20261231-01",
        "entryDate": "2026-12-31",
        "title": "Document AI V3：基准文档画像、L0/L1-B 视觉预筛、五级语义 ROI、C0-C4 多级缓存与 Decimal 证据融合",
        "summary": "在保持 42 个受保护 PDF 核心文件 0 字节修改、0 新增离线依赖与默认关闭安全门禁的前提下，完成基于真实脱敏基准保单（48 页横版电子合同）校准的文档智能精准核验升级：建设零 PII 基准文档画像与模板漂移检测、L0 预检与 L1-B 刚体安全配准/XObject 安全提取/分块精确 SHA-256 视觉预筛、五级语义 ROI 与七阶段可逆坐标链、统一 SQLite WAL C0-C4 多级内容寻址缓存、精确 Decimal 18 项保险关键字段融合与三维状态分离，并上线前后端脱敏文档画像管理与 A-G 受控消融基准。",
        "category": "engine",
        "status": "done",
        "module": "Document AI V3 / 基准画像 / 视觉预筛 / 证据融合",
        "highlights": [
            "新增零 PII 基准文档画像引擎（profiler.py）与基于真实 48 页脱敏保单的 4 项核心校准（剥离 TEXT_PRESERVE_IMAGES 提速 210×、识别共享信笺底图 vs 600 DPI 1-bit 光栅条款页、检测无线框高密现金价值表与蓝颜料遮盖下层文本）",
            "落地 L0 预检与 L1-B 确定性视觉预筛（visual_prescreen.py）：XObject 安全直提与可见渲染分离、受限刚体配准保留配准前后差异与非重叠区、6×8 分块精确 SHA-256 短接零像素差异条款页",
            "升级五级语义 ROI（R1-R5 表格/KV 边界吸附）与七阶段可逆坐标链（coordinate_chain.py，0/90/180/270° 与非零 CropBox 往返误差 <0.05pt，非线性形变显式 Fail-Closed）",
            "在单一 SQLite WAL 扩展统一 C0-C4 内容寻址缓存（persistent_cache.py），新增精确 Decimal 18 项保险字段校验与三维状态分离融合引擎（evidence_fusion.py），新增 5 条 RBAC 保护文档画像 API（OpenAPI 路由 119 → 124）及前端画像/融合证据展示",
        ],
        "affectedPaths": [
            "backend/app/services/document_ai/profiler.py",
            "backend/app/services/document_ai/visual_prescreen.py",
            "backend/app/services/document_ai/coordinate_chain.py",
            "backend/app/services/document_ai/roi_renderer.py",
            "backend/app/services/document_ai/persistent_cache.py",
            "backend/app/services/document_ai/router_v2.py",
            "backend/app/services/document_ai/evidence_fusion.py",
            "backend/app/services/document_ai/orchestrator.py",
            "backend/app/api/v1/document_ai.py",
            "backend/app/services/rbac_policy.py",
            "src/components/DocumentAiEvidenceDrawer.tsx",
            "src/components/DocumentAiStatusPanel.tsx",
            "docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md",
        ],
        "author": "研发团队",
    },
]
