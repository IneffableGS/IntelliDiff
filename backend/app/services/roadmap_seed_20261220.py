from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261220: list[dict[str, Any]] = [
    {
        "id": "RM-20261220-06",
        "entryDate": "2026-12-20",
        "title": "系统管理重构：「数据源管理」「系统诊断」「操作审计」职责解耦与体验升级",
        "summary": "基于全局零重叠原则重构系统管理三大核心运维页：数据源管理独立承接实时状态条、按需连通性实测与路径穿越校验；系统诊断升级为 3 格健康条 + 可收起实测面板 + AI 调用追踪/引擎双标签工作区；操作审计新增 4 格业务域 KPI 筛选条、单行精准检索、可展开 JSON 载荷与 CSV 合规导出。",
        "category": "ui",
        "status": "done",
        "module": "系统管理 / 数据源管理 / 系统诊断 / 操作审计",
        "highlights": [
            "新建 DatasourcesPanel.tsx 并接入 WorkbenchSettingsPanel：提供 4 格实时接入状态条、按需实测连通性结果卡片、当日默认扫描前缀提示与 .. 路径穿越实时校验",
            "重构 SystemDiagnosticsSection.tsx：将长列表堆叠改为「AI 调用追踪 / 已注册比对引擎」双标签工作区，调用追踪支持状态计数筛选、行内展开完整详情与一键复制 Trace ID，AI 实测结果支持一键收起",
            "重构 AuditLogsView.tsx：用 4 格可点击业务域筛选条（全部 / 台账与归档 / 批量任务 / 规则与系统配置）替代多行折行单选组，新增精确操作下拉框、条件重置、展开完整 JSON 载荷与 UTF-8 BOM CSV 导出（保留 modal 弹窗精简兼容）",
        ],
        "affectedPaths": [
            "src/components/DatasourcesPanel.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
            "src/components/SystemDiagnosticsSection.tsx",
            "src/components/AuditLogsView.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261220-05",
        "entryDate": "2026-12-20",
        "title": "任务中心重构：「单次任务 / 批量任务 / 调度管理」全局解耦与详情工作区拆离",
        "summary": "从全局系统视角重构「任务中心」三页面：将「全部任务」更名为「单次任务」并去除重复筛选与跨区按钮；为批量任务拆离独立的 4 标签详情工作区（合同明细 / 异常与差异 / 报告与导出 / 执行日志）并大幅瘦身队列主页；修复调度管理页健康状态解包与定时历史筛选。",
        "category": "ui",
        "status": "done",
        "module": "任务中心 / 单次任务 / 批量任务 / 调度管理",
        "highlights": [
            "更新 navigationRegistry.ts 将 /tasks 导航标签调整为「单次任务」并收紧三页简短说明，明确单次对比、批量队列与定时调度三者边界",
            "重构 TaskCenterPanel.tsx：移除重复视图切换器与跨区头部按钮，以 4 格 KPI 条作为唯一状态筛选入口",
            "新建 BatchJobDetailWorkspace.tsx 4 标签专注详情工作区，将 BatchJobsPanel.tsx 从 2500+ 行单体瘦身为队列 + 折叠式手动跑批 + 4 格可点击 KPI 筛选条",
            "优化 BatchSchedulesPanel.tsx：修复 /api/v1/batch/health 数据解包与定时触发历史筛选口径，精简就绪状态提示条",
        ],
        "affectedPaths": [
            "src/config/navigationRegistry.ts",
            "src/components/TaskCenterPanel.tsx",
            "src/components/BatchJobDetailWorkspace.tsx",
            "src/components/BatchJobsPanel.tsx",
            "src/components/BatchSchedulesPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261220-04",
        "entryDate": "2026-12-20",
        "title": "电子保单批量任务报告新增「脱敏版」选项（隐藏数值 + 逐页差异说明）",
        "summary": "为电子保单批量跑批验收报告新增「脱敏版（redacted）」导出与在线预览模式：不展示任何敏感核心字段提取数值，仅呈现核心字段是否一致的合规结论以及每个差异页的差异说明，满足跨部门流转与安全脱敏要求。",
        "category": "feature",
        "status": "done",
        "module": "任务中心 / 批量任务 / 报告中心",
        "highlights": [
            "后端 batch_report.py 与 report_export.py 支持 redacted 脱敏模式：屏蔽核心字段新旧提取值，输出核心字段一致性结论矩阵与按页聚合的差异说明摘要",
            "批量 JSON 报告与批次台账 HTML 报告接口（batch.py）新增 redacted 查询参数，支持标准版与脱敏版按需切换",
            "前端批量任务详情页与批次台账报告中心新增「标准版 / 脱敏版」切换器与脱敏报告一键预览/导出，配套新增单元测试覆盖",
        ],
        "affectedPaths": [
            "backend/app/services/batch_report.py",
            "backend/app/services/report_export.py",
            "backend/app/api/v1/batch.py",
            "backend/tests/test_batch_ledger_report.py",
            "src/components/BatchLedgerReportsSection.tsx",
            "src/components/BatchJobDetailWorkspace.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261220-03",
        "entryDate": "2026-12-20",
        "title": "阶段三：结构化数据 / Markdown / 纯文本对比工作台专精化升级",
        "summary": "针对结构化数据（JSON/XML/YAML/CSV）、Markdown 与纯文本三类对比视图进行领域专精改造：结构化视图新增状态筛选胶囊、宽表仅看变更列与防公式注入差异 CSV 导出；Markdown 视图新增左侧章节大纲、文档流卡片与仅格式差异过滤；纯文本视图新增变更块步进导航、上下文折叠、右侧热力标尺与条款阅读排版。",
        "category": "feature",
        "status": "done",
        "module": "内容对比 / 结构化数据 / Markdown / 纯文本",
        "highlights": [
            "结构化数据视图新增新增/删除/修改/类型变更筛选胶囊、内联类型迁移徽章、宽表仅看变更列开关、节点路径一键复制与防公式注入差异导出",
            "Markdown 视图新增可折叠左侧文档章节大纲（含章节变更状态点）、文档流卡片与结构表双视图切换、隐藏仅格式差异开关与一键复制变更摘要，并保留沙箱安全预览",
            "纯文本视图新增变更块步进跳转、未变更上下文行折叠与行内展开、右侧变更热力缩略标尺、条款阅读排版与等宽文本切换及一键复制差异补丁",
            "抽离阶段三纯函数辅助工具与单元测试，统一处理 CSV 安全转义、结构统计、宽表列筛选与 Markdown 大纲提取",
        ],
        "affectedPaths": [
            "src/utils/stage3DiffHelpers.ts",
            "src/utils/stage3DiffHelpers.test.ts",
            "src/components/viewers/StructuredDataViewer.tsx",
            "src/components/viewers/MarkdownDiffViewer.tsx",
            "src/components/viewers/TextDiffViewer.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261220-02",
        "entryDate": "2026-12-20",
        "title": "阶段二：代码与图片对比工作台专精重构及多格式全宽画布解放",
        "summary": "将代码对比升级为 IDE 级审阅体验，将图片对比升级为暗房级视觉质量核查工作台，并把多格式对比工作台外层壳体解放为全宽主画布，差异检查栏与原始 JSON 结果按需抽屉滑出，大幅提升各格式核心比对区的可视空间与交互深度。",
        "category": "ui",
        "status": "done",
        "module": "内容对比 / 代码对比 / 图片对比 / 多格式工作台",
        "highlights": [
            "代码对比工作台新增分屏/统一双视图、未变更代码块折叠展开、右侧变更热力标尺、变更块步进导航与一键复制标准补丁",
            "图片对比工作台升级为暗房视觉 QA 体验，支持并排、卷帘滑块、洋葱皮叠印、像素差值高亮与闪烁对比 5 种模式，并配备同步十字准星与局部放大镜",
            "多格式对比工作台升级为全宽主画布布局，统一差异检查器与 JSON 对比结果改为按需抽屉展开，消除窄屏挤压",
        ],
        "affectedPaths": [
            "src/utils/codeDiffHelpers.ts",
            "src/utils/codeDiffHelpers.test.ts",
            "src/components/viewers/CodeDiffViewer.tsx",
            "src/components/viewers/ImageDiffViewer.tsx",
            "src/components/MultiFormatWorkbench.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261220-01",
        "entryDate": "2026-12-20",
        "title": "阶段一：通用「PDF 对比」与业务「保单核验」架构彻底解耦",
        "summary": "彻底解决内容对比模块的「PDF 对比」与业务核验模块的「保单核验」功能高度重叠的问题：建立通用文档比对与保单合规核验双工作区模式，拆离各自专属的概览条、放行门禁横幅与上传引导，并在双屏查看器顶部新增整卷页面差异热力条。",
        "category": "infra",
        "status": "done",
        "module": "内容对比 / PDF 对比 / 保单核验",
        "highlights": [
            "建立通用文档比对与保单核验双工作区模式，在路由与状态层实现职责彻底隔离",
            "通用 PDF 对比接入 4 格版面与文本变动概览条，彻底剥离保单专属术语与合规门禁干扰",
            "保单核验接入独立放行门禁横幅，聚焦关键字段一致性、硬护栏拦截状态与合规发版裁定",
            "双屏查看器新增整卷页面差异热力条，支持按各页差异密度一键快速定位跳转",
        ],
        "affectedPaths": [
            "src/utils/pdfWorkspaceHelpers.ts",
            "src/utils/pdfWorkspaceHelpers.test.ts",
            "src/components/GenericPdfOverviewStrip.tsx",
            "src/components/PolicyReleaseGateBanner.tsx",
            "src/components/ThreeWayUploadPanel.tsx",
            "src/components/RealPdfDualViewer.tsx",
            "src/App.tsx",
        ],
        "author": "研发团队",
    },
]


def ensure_seed_roadmap_entries_20261220(session: Session) -> int:
    """Idempotently seed 2026-12-20 roadmap entries into roadmap_entries table."""
    existing_ids = set(session.scalars(select(RoadmapEntryRow.id)).all())
    now = datetime.now(timezone.utc)
    inserted = 0
    for idx, item in enumerate(SEED_ROADMAP_ENTRIES_20261220):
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
