from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261221: list[dict[str, Any]] = [
    {
        "id": "RM-20261221-03",
        "entryDate": "2026-12-21",
        "title": "比对与调度核心规则升级：排除版式字体差异、内容不同必判严重、每日两次默认调度",
        "summary": "统一排除纯版式位移及字体/颜色/字号格式差异，确保任意实质性内容差异至少判定为严重，新增目标文档页数完整性检查（1–2 页排版重排容差），并将批量默认调度升级为每日中午 11:30 与下午 16:30 两次执行。",
        "category": "engine",
        "status": "done",
        "module": "比对引擎 / 调度管理",
        "highlights": [
            "排除纯版式位移及字体/颜色/字号格式差异，严格保留编码损坏（CMap）、电子签章、附件与表单域完整性校验",
            "目标文档较基准文档少 3 页及以上强制标记为严重缺页；因跨页重排少 1–2 页给予容差处理",
            "批量任务默认调度调整为每日 11:30 与 16:30 自动执行两次，支持多固定时刻配置与未来执行窗口预览",
            "固化青云对象存储为目标文档、本地文件目录为基准文档的配对方向，并隐藏界面中的服务器路径",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/engine.py",
            "backend/app/services/final_verdict.py",
            "backend/app/services/batch_audit.py",
            "backend/app/services/batch_scheduler.py",
            "backend/app/core/config.py",
            "src/components/BatchSchedulesPanel.tsx",
            "src/components/BatchJobDetailWorkspace.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261221-02",
        "entryDate": "2026-12-21",
        "title": "任务中心架构收敛、实时耗时统一与侧边栏悬停切换",
        "summary": "从侧边栏隐藏冗余的「单次任务」页面并由顶栏抽屉承接近期记录；全系统运行中任务改为基于后端启动时间实时秒级计表，终态自动停表；同时新增品牌区与折叠图标悬停切换边栏交互。",
        "category": "ui",
        "status": "done",
        "module": "任务中心 / 导航交互",
        "highlights": [
            "「任务中心」聚焦「批量任务」与「调度管理」，顶栏新增轻量抽屉就地查看近期单次任务与进度",
            "统一后端锚定实时耗时显示，跨页面刷新与路由切换保持连续一致，终态自动定格总耗时",
            "「主险产品名称」优先从个人保险合同页「投保险种」标题正下方精准抽取，保持空值安全护栏",
        ],
        "affectedPaths": [
            "src/components/RecentCompareDrawer.tsx",
            "src/components/LiveTaskDuration.tsx",
            "src/utils/taskDuration.ts",
            "src/components/SidebarNav.tsx",
            "backend/app/services/doc_policies/policy_contract.py",
            "src/utils/pdfReconciler.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261221-01",
        "entryDate": "2026-12-21",
        "title": "启动编译阻断修复、测试体系统一与提交前质量门禁启用",
        "summary": "修复多格式工作台语法及多处类型错误，将前端全部单测统一迁移至项目内置测试框架，优化 Windows 启动与 UTF-8 诊断日志兼容性，并启用零依赖提交前检查钩子。",
        "category": "fix",
        "status": "done",
        "module": "工程治理 / 启动诊断",
        "highlights": [
            "修复多格式工作台闭合括号语法错误及 5 处类型契约偏差，恢复前端构建与静态检查",
            "将全部工具函数单测统一为项目内置测试框架，修复批量报告接口测试夹具",
            "增强启动脚本与环境诊断工具的 UTF-8 日志兼容能力，并新增零依赖提交前检查钩子",
        ],
        "affectedPaths": [
            "src/components/MultiFormatWorkbench.tsx",
            "src/App.tsx",
            "src/components/BatchJobsPanel.tsx",
            "src/components/SystemSettingsHub.tsx",
            "start.ps1",
            "scripts/doctor.py",
            ".githooks/pre-commit",
        ],
        "author": "研发团队",
    },
]


def ensure_seed_roadmap_entries_20261221(session: Session) -> int:
    """Idempotently seed 2026-12-21 roadmap entries into roadmap_entries table."""
    existing_ids = set(session.scalars(select(RoadmapEntryRow.id)).all())
    now = datetime.now(timezone.utc)
    inserted = 0
    for idx, item in enumerate(SEED_ROADMAP_ENTRIES_20261221):
        entry_id = str(item["id"])
        if entry_id in existing_ids:
            continue
        ts = now.replace(microsecond=max(0, 998999 - idx * 1000))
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
