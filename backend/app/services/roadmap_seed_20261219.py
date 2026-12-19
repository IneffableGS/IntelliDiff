from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261219: list[dict[str, Any]] = [
    {
        "id": "RM-20261219-07",
        "entryDate": "2026-12-19",
        "title": "「质量与证据」全局精简重构（4 页收敛为 3 页：质量分析 / 验收台账 / 报告中心）",
        "summary": "基于全局视角重构「质量与证据」能力域，移除冗余侧边栏项「证据与归档」并保留历史路由兼容；将「质量分析」升级为独立纯洞察看板并支持跨页下钻筛选，「验收台账」改为轻量 4 格 KPI 筛选条并拆分详情弹窗与辅助模块，「报告中心」补齐实时检索、结论筛选胶囊与一键全选差异项。",
        "category": "ui",
        "status": "done",
        "module": "质量与证据 / 质量分析 / 验收台账 / 报告中心",
        "highlights": [
            "导航注册表精简「质量与证据」为质量分析、验收台账、报告中心 3 项，保留历史证据与合同路径兼容别名",
            "质量分析页升级为独立纯洞察看板，支持点击通过率、风险分布与高频缺陷跨页下钻至验收台账",
            "验收台账解耦重型分析面板为轻量 4 格 KPI 筛选条，补齐归档文件截图徽标与一键图文证据包导出，并拆分辅助函数与详情弹窗模块",
            "报告中心新增单案报告实时关键词检索、结论筛选胶囊与一键全选差异项，并统一视觉直角与无装饰图标规范",
        ],
        "affectedPaths": [
            "src/config/navigationRegistry.ts",
            "src/components/AcceptanceAnalyticsSection.tsx",
            "src/components/VerificationRecordsPanel.tsx",
            "src/components/VerificationRecordDetailModal.tsx",
            "src/components/verificationRecordHelpers.tsx",
            "src/components/ArchivedEvidenceReportPreview.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261219-06",
        "entryDate": "2026-12-19",
        "title": "「任务中心」三页（全部任务 / 批量任务 / 调度管理）职责解耦重构",
        "summary": "重新梳理「任务中心」3 个页面的定位与边界，消除批量任务与调度管理的表单重复：全部任务聚焦全格式交互对比监控，批量任务聚焦跑批队列与折叠式手动窗口，新增独立「调度管理」页面专职管理定时触发策略与调度状态。",
        "category": "ui",
        "status": "done",
        "module": "任务中心 / 批量任务 / 调度管理",
        "highlights": [
            "重构全部任务页，强化多格式任务类型筛选、状态分布概览与快捷定位能力",
            "新增独立调度管理面板并接管调度管理路由，集中管理自动跑批开关、触发时刻与调度策略",
            "精简批量任务页：手动跑批日期时间范围改为紧凑可折叠条，重复的定时配置卡收敛为轻量状态摘要丝带并支持一键跳转调度管理",
        ],
        "affectedPaths": [
            "src/components/TaskCenterPanel.tsx",
            "src/components/BatchSchedulesPanel.tsx",
            "src/components/BatchJobsPanel.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261219-05",
        "entryDate": "2026-12-19",
        "title": "「系统设置」全局配置枢纽重构与数据源管理去重",
        "summary": "移除原系统设置页与其余管理子页重叠的 7 标签大杂烩，按单一事实来源（SSOT）重构为清晰的系统设置枢纽：集中承载全域配置健康总览、AI 辅助护栏、存储生命周期清理与本地工作台偏好，并将数据源前缀配置独立归口至数据源管理页。",
        "category": "ui",
        "status": "done",
        "module": "系统管理 / 系统设置 / 数据源管理",
        "highlights": [
            "新增系统设置枢纽组件，提供全域配置状态总览与各管理子页一键直达入口",
            "集中收敛 AI 辅助护栏参数、存储生命周期清理策略与本地工作台偏好设置",
            "剥离数据源前缀配置与批量调度配置，彻底消除系统管理模块内的跨页重复表单",
        ],
        "affectedPaths": [
            "src/components/SystemSettingsHub.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261219-04",
        "entryDate": "2026-12-19",
        "title": "「核验规则」页面重构与容差/忽略白名单硬护栏治理升级",
        "summary": "全面升级「核验规则」页面与容差/忽略白名单机制：前后端对齐不可豁免核心字段硬护栏，新增规则健康度概览条、硬护栏字段标识徽标、白名单命中试算模拟器及两步防误删交互，确保容差豁免可控且全程可审计。",
        "category": "feature",
        "status": "done",
        "module": "系统管理 / 核验规则 / 容差白名单",
        "highlights": [
            "前后端对齐不可豁免核心字段硬护栏（保额、保费、证件号、签章等），杜绝高风险字段被误加白名单",
            "新增独立容差与忽略白名单管理组件，支持字段级与归一化坐标区域双模式配置及实时命中试算",
            "在核验规则页顶部增加规则健康度 KPI 概览条与核心字段硬护栏保护标识",
        ],
        "affectedPaths": [
            "src/utils/ignoreRules.ts",
            "src/utils/ignoreRules.test.ts",
            "src/components/IgnoreRulesSection.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261219-03",
        "entryDate": "2026-12-19",
        "title": "多格式内容对比工作台全面升级（代码 / 图片 / 文本 / Markdown / 结构化数据）",
        "summary": "参照系统视觉规范与 PDF 对比页面，全面升级 5 大非 PDF 内容对比工作台与统一差异侧栏，补齐局部错误边界、键盘差异导航、4 格发丝线 KPI 摘要带与默认折叠 JSON 对比结果面板，实现全平台一致的 UI/UX 与高鲁棒性。",
        "category": "feature",
        "status": "done",
        "module": "内容对比 / 多格式工作台",
        "highlights": [
            "新增多格式统一辅助工具与单元测试，规范各格式裁定标签、差异严重度与边界容错处理",
            "全面升级代码、纯文本、图片、Markdown 与结构化数据（JSON/XML/YAML/CSV）5 套对比查看器与统一差异检查侧栏",
            "统一多格式工作台布局：接入 4 格 KPI 摘要带、局部故障隔离边界、默认折叠 JSON 结果面板与快捷导航",
        ],
        "affectedPaths": [
            "src/utils/multiFormatHelpers.ts",
            "src/utils/multiFormatHelpers.test.ts",
            "src/components/MultiFormatWorkbench.tsx",
            "src/components/viewers/CodeDiffViewer.tsx",
            "src/components/viewers/TextDiffViewer.tsx",
            "src/components/viewers/ImageDiffViewer.tsx",
            "src/components/viewers/MarkdownDiffViewer.tsx",
            "src/components/viewers/StructuredDataViewer.tsx",
            "src/components/viewers/UnifiedDiffInspector.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261219-02",
        "entryDate": "2026-12-19",
        "title": "PDF 对比默认调用 AI 基座兜底核对并移除手工逐页核对按钮",
        "summary": "移除对比工作台中的「本页核对」「全部页核对」手工按钮；所有文档类型的双版对比默认在确定性引擎完成后自动调用 AI 基座进行兜底核对，并在过程时间线展示真实阶段进度，待 AI 兜底核对完成后侧边差异栏统一展示全部差异结果。",
        "category": "engine",
        "status": "done",
        "module": "PDF 对比 / AI 基座兜底核对",
        "highlights": [
            "后端强制所有文档类型默认执行 AI 基座兜底核对，并在任务进度步骤中实时上报 AI 兜底阶段与耗时",
            "移除双屏查看器与页面要素检查器中的「本页核对」「全部页核对」按钮及冗余手工触发逻辑",
            "侧边差异栏放行逻辑严格绑定至任务终态且 AI 兜底核对已落定，杜绝中间态结果误读并完整保留真实调用与失败审计追踪",
        ],
        "affectedPaths": [
            "backend/app/services/ai_matrix.py",
            "backend/app/services/pdf_compare/engine.py",
            "backend/app/services/pdf_compare/llm_triage.py",
            "backend/app/services/pdf_compare_store.py",
            "src/components/RealPdfDualViewer.tsx",
            "src/components/PageElementsInspector.tsx",
            "src/components/ThreeWayUploadPanel.tsx",
            "src/components/AiObservabilityPanel.tsx",
            "src/utils/compareApi.ts",
            "src/utils/pdfCompareHelpers.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261219-01",
        "entryDate": "2026-12-19",
        "title": "封面险种名（RiskName）Fail-Closed 抽取、示例页跳过与书名号清洗修复",
        "summary": "修复电子保单封面页「险种名称」为空时跨页误抓取正文或示例页内容的缺陷，严格执行 Fail-Closed 策略；同时在前后端统一剥离险种名称书名号《》，消除格式差异造成的误报，并补充前后端回归测试。",
        "category": "fix",
        "status": "done",
        "module": "核心字段抽取 / 保单核验",
        "highlights": [
            "封面页险种名称为空时严格 Fail-Closed 留空报错，禁止跨页误抓正文条款或示例演示页内容",
            "前后端统一清洗险种名称中的中文书名号《》，避免纯标点包装触发伪差异",
            "补齐前后端回归测试用例覆盖封面空值、示例页跳过与书名号归一化场景",
        ],
        "affectedPaths": [
            "backend/app/services/doc_policies/policy_contract.py",
            "backend/tests/test_policy_contract_fields.py",
            "src/utils/pageElements.ts",
            "src/utils/pdfReconciler.ts",
            "src/utils/pdfReconciler.test.ts",
        ],
        "author": "研发团队",
    },
]


def ensure_seed_roadmap_entries_20261219(session: Session) -> int:
    """Idempotently seed 2026-12-19 roadmap entries into roadmap_entries table."""
    existing_ids = set(session.scalars(select(RoadmapEntryRow.id)).all())
    now = datetime.now(timezone.utc)
    inserted = 0
    for idx, item in enumerate(SEED_ROADMAP_ENTRIES_20261219):
        entry_id = str(item["id"])
        if entry_id in existing_ids:
            continue
        ts = now.replace(microsecond=max(0, 999999 - idx * 1000))
        row = RoadmapEntryRow(
            id=entry_id,
            entry_date=str(item["entryDate"]),
            title=str(item["title"]),
            summary=str(item.get("summary") or ""),
            category=str(item.get("category") or "feature"),
            status=str(item.get("status") or "done"),
            module=str(item.get("module") or "比对工作台"),
            highlights_json=json.dumps(item.get("highlights") or [], ensure_ascii=False),
            affected_paths_json=json.dumps(item.get("affectedPaths") or [], ensure_ascii=False),
            author=str(item.get("author") or "研发团队"),
            created_at=ts,
            updated_at=ts,
        )
        session.add(row)
        inserted += 1
    if inserted > 0:
        session.flush()
    return inserted
