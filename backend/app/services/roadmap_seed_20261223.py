from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261223: list[dict[str, Any]] = [
    {
        "id": "RM-20261223-04",
        "entryDate": "2026-12-23",
        "title": "全系统对比时间与任务耗时口径统一及实时动态计时改造",
        "summary": "全面统一前后端任务耗时计算口径、UTC 时间戳与展示格式，消除分散重复计时器与运行中任务静态显示「—」的问题；所有执行中对比任务与流水线阶段每秒实时动态更新耗时，完成、失败或取消后立即停表并准确展示权威实际耗时。",
        "category": "ui",
        "status": "done",
        "module": "对比工作台 / 批量任务 / 报告中心",
        "highlights": [
            "后端 pdf_compare_store 输出带 Z 后缀 UTC 时间戳与权威 durationMs；batch_pipeline / batch_runner 补齐取消与中断路径子项耗时落库；batch_report 与 report_export 统一耗时口径并修复 1m 60s 四舍五入边界缺陷",
            "前端全站收敛至 taskDuration.ts / useLiveNow.ts / LiveTaskDuration.tsx 单一真相源，移除各模块重复 formatDuration 与客户端 performance.now() 独立秒表",
            "PDF 工作台顶栏 KPI、通用 PDF 概览、底部状态栏、侧边进度头与运行中阶段步骤，以及批量任务队列/详情/子保单、报告中心台账和多格式工作台全面接入后端锚定实时计时",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare_store.py",
            "backend/app/services/batch_pipeline.py",
            "backend/app/services/batch_runner.py",
            "backend/app/services/batch_report.py",
            "backend/app/services/report_export.py",
            "src/App.tsx",
            "src/components/RealPdfDualViewer.tsx",
            "src/components/BatchJobsPanel.tsx",
            "src/components/BatchJobDetailWorkspace.tsx",
            "src/components/BatchLedgerReportsSection.tsx",
            "src/components/MultiFormatWorkbench.tsx",
            "src/utils/taskDuration.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261223-03",
        "entryDate": "2026-12-23",
        "title": "批量任务定时调度全面收敛为每日 11:30、16:30 两次",
        "summary": "将环境变量、后端缺省间隔兜底、本地 SQLite 数据库及 MySQL 离线迁移脚本全面对齐为每日上午 11:30 与下午 16:30 自动执行两次，彻底告别旧版每小时一次默认配置。",
        "category": "infra",
        "status": "done",
        "module": "调度管理 / 数据库迁移",
        "highlights": [
            "更新 .env 默认 BATCH_CRON=\"30 11,16 * * *\" 与 BATCH_SCHEDULE_INTERVAL_MINUTES=\"1440\"，并将 workbench_settings._interval_minutes() 缺省兜底改为 1440",
            "同步更新本地 SQLite 库 workbench_settings 记录，并在 docs/mysql-migration-v3.sql 6b 节补充存量旧默认行（08:00 / 60）幂等升级 SQL",
        ],
        "affectedPaths": [
            ".env",
            "backend/app/services/workbench_settings.py",
            "docs/mysql-migration-v3.sql",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261223-02",
        "entryDate": "2026-12-23",
        "title": "「主险产品名称」（RiskName）全链路识别逻辑深度加固",
        "summary": "系统性排查并修复前后端保单「主险产品名称」抽取中 6 类导致已有名称被漏识别或截断的边界缺陷，同时严格保留空封面 Fail-Closed 护栏与书名号清洗规则。",
        "category": "engine",
        "status": "done",
        "module": "电子保单核验 / 核心字段引擎",
        "highlights": [
            "修复双栏交错排版中左栏停用词（如基本保险金额、带空格日期）误中断扫描与 6 行扫描窗过短的问题，先剥离左栏 KV 并将向下窗口扩展至 15 行",
            "新增折行短尾续接判定，避免「寿险 / 保险 / （A款） / 型）」等折行尾部被长度阈值误过滤；循环清洗前导序号、主险标签与尾部标点",
            "支持投保险种名称 / 投保险种（主险）/ 【投保险种】与表头含金额行截取；跳过合同目录页防止误触发 Fail-Closed；扩展 Pass 2 险种后缀并优先拼接窄列断字折行",
        ],
        "affectedPaths": [
            "backend/app/services/doc_policies/policy_contract.py",
            "src/utils/pageElements.ts",
            "src/utils/pdfReconciler.ts",
            "backend/tests/test_policy_contract_fields.py",
            "src/utils/pageElements.test.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261223-01",
        "entryDate": "2026-12-23",
        "title": "报告推送配置化升级：移除「临时邮箱」、新增推送邮箱配置与 HTML/JSON/无 附件格式",
        "summary": "彻底移除「临时邮箱」表述，在系统设置中新增「报告推送邮箱」持久化配置项供推送弹窗直接勾选，并将单份核验与批量任务报告推送的附件格式统一升级为 HTML / JSON / 无 可选。",
        "category": "feature",
        "status": "done",
        "module": "报告推送 / 系统设置 / 报告中心",
        "highlights": [
            "「系统设置 → 告警与通知」新增「报告推送邮箱」（alerts.pushEmails）增删配置，零表结构变更持久化至 workbench_settings.alerts_json",
            "推送弹窗与后端服务全面移除「临时邮箱」文案，支持直接勾选已配置推送邮箱，管理员仍可额外补充 @ruiinsurance.com 企业推送邮箱",
            "单份核验台账报告与批量任务报告推送统一支持 HTML 离线报告、JSON 源数据报告与无附件（仅正文摘要）三种格式，并补齐自动化回归测试",
        ],
        "affectedPaths": [
            "backend/app/services/workbench_settings.py",
            "backend/app/services/report_push.py",
            "backend/app/api/v1/report_push.py",
            "src/components/WorkbenchSettingsPanel.tsx",
            "src/components/ReportPushModal.tsx",
            "backend/tests/test_report_push.py",
        ],
        "author": "研发团队",
    },
]


def ensure_seed_roadmap_entries_20261223(session: Session) -> int:
    existing_ids = set(session.scalars(select(RoadmapEntryRow.id)).all())
    now = datetime.now(timezone.utc)
    inserted = 0
    for idx, item in enumerate(SEED_ROADMAP_ENTRIES_20261223):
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
