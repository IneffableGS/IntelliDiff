from __future__ import annotations

from typing import Any

SEED_ROADMAP_ENTRIES_20261226: list[dict[str, Any]] = [
    {
        "id": "RM-20261226-01",
        "entryDate": "2026-12-26",
        "title": "Document AI 性能优化 V2：ROI 精准识别、L0-L5 多级路由、L1/L2 持久化缓存与跨进程在途合并",
        "summary": "针对公司内网 8C16G 纯 CPU 无 Swap 模型机实测特征（512×256 单行 52.12s、1524×1368 复杂页 ~1560s、单线程瓶颈），在不侵入冻结 PDF 核心引擎与远端模型的前提下完成 Document AI 性能优化 V2 专项重构：落地 PDF 原始坐标 ROI 局部裁剪与逆坐标映射、内容感知自适应 DPI、L0-L5 多级成本感知路由、真实页面对齐与单/双侧按需选择、L1 内存 + L2 SQLite WAL 持久化内容寻址缓存、跨进程 Single-Flight 在途合并、区域级渐进式落盘与断点续跑、PaddleX 3.8 参数能力白名单及 11 阶段全链路性能遥测。",
        "category": "engine",
        "status": "done",
        "module": "Document AI 性能优化 / 证据复用 / 系统诊断",
        "highlights": [
            "基于真实 pageMatches 实现插页/删页/错位/重排精准对齐，单侧原生证据充足时自动避免冗余双侧调用，跨页续表与复杂表格安全升级整页防截断",
            "建设 L1 内存 LRU + L2 SQLite WAL 跨进程持久化内容寻址缓存（零 Redis 依赖、页码中性重绑定、SHA-256 完整性校验）与跨进程 Single-Flight 在途去重",
            "支持区域级渐进式落盘与断点续跑、11 阶段性能遥测与成本归因、管理员审计缓存清理（OpenAPI 路由 118 → 119）及一键策略回退开关（DOCUMENT_AI_PERF_OPT_ENABLED=false），全量保持默认关闭与零核心侵入",
        ],
        "affectedPaths": [
            "backend/app/services/document_ai/roi_renderer.py",
            "backend/app/services/document_ai/router_v2.py",
            "backend/app/services/document_ai/persistent_cache.py",
            "backend/app/services/document_ai/single_flight.py",
            "backend/app/services/document_ai/api_capabilities.py",
            "backend/app/services/document_ai/budget_telemetry.py",
            "backend/app/services/document_ai/orchestrator.py",
            "backend/app/services/document_ai/service.py",
            "backend/app/api/v1/document_ai.py",
            "src/components/DocumentAiEvidenceDrawer.tsx",
            "src/components/DocumentAiStatusPanel.tsx",
            "docs/DOCUMENT_AI_PERF_V2_REPORT.md",
        ],
        "author": "研发团队",
    },
]
