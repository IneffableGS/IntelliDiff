from __future__ import annotations

from typing import Any

SEED_ROADMAP_ENTRIES_20261225: list[dict[str, Any]] = [
    {
        "id": "RM-20261225-02",
        "entryDate": "2026-12-25",
        "title": "主干收敛与版本封存（v1.0.0-docai-off-rc1）、纯净离线重构包及 Phase 4 独立工具包封存",
        "summary": "通过 Merge Commit 正式将 Document AI 独立适配层合入 main 主干并封存 v1.0.0-docai-off-rc1（默认全关、零外调、零数据库变更、零核心引擎侵入），基于干净主干重新构建全量与增量 Linux 离线包；Phase 4 智能核验策略与无泄漏评估基准独立封存（phase4-final-eval-20261225）及自包含内网验收工具包，IV-01 至 IV-07 内网真机验收继续标记为 DEFERRED。",
        "category": "infra",
        "status": "done",
        "module": "发布治理 / 离线交付 / 架构文档",
        "highlights": [
            "PR #7 以 Merge Commit 正式合并至 main，保留完整研发历史，删除已合并特性分支并保留 Phase 4 独立封存分支与标签",
            "同步更新 README、ARCHITECTURE、ROADMAP、DEVLOG、ENGINEERING_KNOWLEDGE、离线部署手册与 Paddle 集成手册，明确默认关闭边界与生产启用门禁",
            "归档历史候选包并基于干净主干检出目录重新构建 Linux 全量/增量离线部署包（零新增 wheel、dirty=false）；明确本地验收通过不等同于生产模型可用",
        ],
        "affectedPaths": [
            "README.md",
            "ARCHITECTURE.md",
            "ROADMAP.md",
            "DEVLOG.md",
            "ENGINEERING_KNOWLEDGE.md",
            "docs/DEPLOY_OFFLINE_LINUX.md",
            "docs/PADDLEOCR_VL_INTEGRATION.md",
            "backend/app/services/roadmap.py",
            "backend/app/services/roadmap_seed_20261225.py",
            "src/data/roadmapSeed20261225.ts",
            "src/components/RoadmapPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261225-01",
        "entryDate": "2026-12-25",
        "title": "PaddleOCR-VL-1.8 / PP-OCRv5 Document AI 独立适配层集成（默认关闭、严格安全隔离）",
        "summary": "完成外部文档解析引擎独立适配层与全系统 7 处受控入口挂载，覆盖单并发跨进程状态治理、持久化队列与心跳租约、远端忙碌 Fail-Closed 保护、4 角色 RBAC/CSRF 鉴权（OpenAPI 路由 110 → 118）、系统诊断面板及工作台只读辅助证据抽屉，严格保持默认 OFF 零外调与确定性 PDF 引擎唯一权威裁决。",
        "category": "feature",
        "status": "done",
        "module": "Document AI 适配层 / 系统诊断 / PDF 工作台",
        "highlights": [
            "全量默认关闭（DOCUMENT_AI_ENABLED=false、MODE=off、BATCH_ALLOWED=false、AUTO_TRIGGER=false、VL_ALLOWED_IN_SYNC=false），OFF 模式下零后台线程、零外部请求",
            "冻结 PDF 核心对比引擎、执行治理模块与既有 Ground Truth 基线 0 字节修改；零新增数据库表与 DDL 变更；服务端二次溯源阻断人工接口绕过批量隔离",
            "完成跨平台进程探活与文件锁加固、观测日志事务异常隔离、历史 PDF 恢复视图证据抽屉挂载及本地全量回归与浏览器 E2E 验收；真实内网模型联调（IV-01~IV-07）待现场实测",
        ],
        "affectedPaths": [
            "backend/app/services/document_ai/",
            "backend/app/api/v1/document_ai.py",
            "backend/app/main.py",
            "backend/app/services/pdf_compare_store.py",
            "backend/app/services/rbac_policy.py",
            "src/components/DocumentAiStatusPanel.tsx",
            "src/components/DocumentAiEvidenceDrawer.tsx",
            "src/components/SystemDiagnosticsSection.tsx",
            "src/components/RealPdfDualViewer.tsx",
            "src/App.tsx",
            "deploy/document-ai.env.example",
            "scripts/verify_document_ai_intranet.py",
        ],
        "author": "研发团队",
    },
]
