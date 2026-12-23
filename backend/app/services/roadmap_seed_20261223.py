from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261223: list[dict[str, Any]] = [
    {
        "id": "RM-20261223-08",
        "entryDate": "2026-12-23",
        "title": "离线部署包全面复核重建与全量/增量/回滚文档对齐",
        "summary": "复核 Linux x86_64 离线构建脚本、99 个离线 wheel 依赖、环境模板与部署手册，同步 DATABASE_POOL_RECYCLE_SECONDS=300 与数据库索引增量变更，并完成全量包与增量升级包重建及 SHA-256 校验。",
        "category": "infra",
        "status": "done",
        "module": "离线部署 / 运维手册",
        "highlights": [
            "同步 .env.example、deploy/env.example 与 build_civs_offline_packages.py 中 DATABASE_POOL_RECYCLE_SECONDS=300 及 2026-12-23 UPGRADE_MANIFEST 说明",
            "更新 DEPLOY_OFFLINE_LINUX.md 2026-12-23 升级影响说明，覆盖 v3 第 6c 节幂等索引补齐、Layout A 邮件体与零 DDL 调度兜底",
            "经发布前质量门禁校验后重新生成全量包、增量升级包与对应 .sha256 校验文件，支持全量部署、增量升级及一键回滚",
        ],
        "affectedPaths": [
            "scripts/build_civs_offline_packages.py",
            ".env.example",
            "deploy/env.example",
            "docs/DEPLOY_OFFLINE_LINUX.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261223-07",
        "entryDate": "2026-12-23",
        "title": "数据库结构与模型全面审查、索引漂移修复及 SQL 契约对齐",
        "summary": "对全部 21 张 ORM 表、迁移脚本、mysql-schema.sql、高频查询与本地 SQLite 数据开展全面审查，修复 13 项索引漂移、补齐 4 项高频排序/清理索引、清除冗余重复索引，并新增 SQL-ORM 自动防漂移回归测试。",
        "category": "infra",
        "status": "done",
        "module": "数据库 / 迁移脚本 / 质量门禁",
        "highlights": [
            "对齐 batch_job_items（ix_batch_job_items_record_id / qc_identity）、qingcloud_pdf_downloads（key_hash）、notification_outbox、ai_invocation_logs 与 legal_holds 索引定义；移除 notification_outbox.idempotency_key 冗余重复索引及冗余单列状态索引",
            "新增 ix_sessions_expires_at、ix_pdf_compare_tasks_created_at、ix_qingcloud_pdf_downloads_created_at、ix_legal_holds_created_at，同步至 docs/mysql-schema.sql、docs/mysql-migration-v3.sql（第 6c 节）与 schema_migrate.py",
            "统一 report_push_logs.created_at 为 DATETIME(6) 并更新 report_format 注释为 html/json/none（兼容 summary）；新增 test_mysql_schema_sql_matches_orm_tables_columns_and_indexes 防止后续漂移",
            "同步修复 test_report_push.py 测试生命周期顺序与 record_id 格式，并完成本地 print_platform.db 零漂移收敛",
        ],
        "affectedPaths": [
            "backend/app/models/identity.py",
            "backend/app/models/pdf_compare.py",
            "backend/app/models/batch.py",
            "backend/app/models/reliability.py",
            "backend/app/services/schema_migrate.py",
            "docs/mysql-schema.sql",
            "docs/mysql-migration-v2.2-users-email-report-push.sql",
            "docs/mysql-migration-v3.sql",
            "backend/tests/test_schema_migrate.py",
            "backend/tests/test_report_push.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261223-06",
        "entryDate": "2026-12-23",
        "title": "Git 远程与本地分支全面审计治理（仅保留 main 与 ai-studio-import）",
        "summary": "对全部 16 个远程分支逐一完成祖先关系、patch-id 等价性与逐文件差异审计；在完成全量 Bundle 备份与附注归档 Tag 后安全清理 14 个远程旧分支与 10 个本地旧分支，并核验本地与远程 Commit/Tree SHA 完全一致。",
        "category": "infra",
        "status": "done",
        "module": "工程治理 / 分支管理",
        "highlights": [
            "全量 Bundle 备份并校验通过，为 archive/round2-42d5268（含 _diff_highlight 与 vite watch.ignored 参考片段）创建归档 Tag archive/round2-42d5268-20261203",
            "清理 10 个已合并祖先分支、3 个已被覆盖或空增量分支及 1 个过时 WIP 分支，同时清理 10 个本地对应旧分支",
            "确认 ai-studio-import 完整保留且不合回 main，保护 Linked Worktree 与本地字体排除策略",
        ],
        "affectedPaths": [
            "DEVLOG.md",
            "AGENTS.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261223-05",
        "entryDate": "2026-12-23",
        "title": "主险名括号内逗号提取与归一化修复、富文本推送邮件及排队态计时收敛",
        "summary": "修复主险产品名称括号内含逗号时的误拦截与半全角归一化差异；同步合入 Layout A 富文本 HTML 报告推送邮件、北京时间展示、核心矩阵一致性口径、排队态停表及零 DDL 多时刻调度持久化。",
        "category": "engine",
        "status": "done",
        "module": "电子保单核验 / 报告推送 / 批量调度",
        "highlights": [
            "前后端对齐新增 _has_disallowed_risk_punct / hasDisallowedRiskPunct，放行括号内与未闭合括号续行逗号并统一归一化「, → ，」，新增 test_risk_name_with_comma_inside_parentheses 回归用例",
            "同步最新 main 提交：Layout A multipart/alternative HTML 富文本推送邮件、北京时间格式化、按核心矩阵与缺页判定一致性、排队/待处理项停止跳秒、alerts_json.scheduleTimeOverride 零 DDL 多时刻持久化与 errno 1406 精准列名诊断",
        ],
        "affectedPaths": [
            "backend/app/services/doc_policies/policy_contract.py",
            "src/utils/pageElements.ts",
            "src/utils/pdfReconciler.ts",
            "backend/tests/test_policy_contract_fields.py",
            "backend/app/services/report_push.py",
            "backend/app/services/workbench_settings.py",
            "src/components/LiveTaskDuration.tsx",
            "src/utils/taskDuration.ts",
        ],
        "author": "研发团队",
    },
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
