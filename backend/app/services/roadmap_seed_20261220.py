from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261220: list[dict[str, Any]] = [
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
