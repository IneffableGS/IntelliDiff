from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow
from app.services.records import ApiError

ROADMAP_CATEGORIES = ("feature", "ui", "engine", "infra", "fix")
ROADMAP_STATUSES = ("done", "in_progress", "planned")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


SEED_ROADMAP_ENTRIES: list[dict[str, Any]] = [
    {
        "id": "RM-20261218-01",
        "entryDate": "2026-12-18",
        "title": "企业级 7 域导航体系整合、动态液态玻璃登录页、报告中心与前端启动故障修复",
        "summary": "完成 Google AI Studio 新版前端与 IntelliDiff 真实后端架构的全面整合：落地 ADR-0003 单一权威导航注册表与直达 URL RBAC 守卫、WebGL/Canvas 2D 动态东方山水与 Clear Liquid Glass 登录渲染引擎、独立操作审计页与「报告中心」（整合按批次验收台账报告与多案归档 HTML 实时预览导出），并修复缺失组件、品牌遮罩 404 及开发构建配置问题。",
        "category": "ui",
        "status": "done",
        "module": "前端架构 / 导航治理 / 报告中心 / 登录体验",
        "highlights": [
            "建立 src/config/navigationRegistry.ts 单一权威导航注册表（ADR-0003），覆盖内容对比、业务核验（保单/产品说明书）、任务中心、质量与证据、系统管理与帮助文档，并支持直达 URL RBAC 校验与侧栏滑轨精确对齐",
            "新增 src/components/ArchivedEvidenceReportPreview.tsx 承接 /reports「报告中心」，完整整合 BatchLedgerReportsSection 按批次验收报告与后端 POST /api/v1/verification-records/exports 单案归档 HTML 在线沙箱预览及 ZIP/Markdown 导出",
            "修复登录页动态山水与 Clear Liquid Glass 折射引擎缺失 /assets/RUI_wallpaper_brand_mask.png 导致的 404 静默降级问题，补齐纯本地静态素材与画布兜底逻辑",
            "修复 package.json dev/preview 脚本与 vite.config.ts Vite 8 import.meta.dirname 兼容问题，全量通过 tsc、82 项前端单测、vite build 及本地 FastAPI 实机联调验收",
        ],
        "affectedPaths": [
            "src/App.tsx",
            "src/workbenchRoutes.ts",
            "src/config/navigationRegistry.ts",
            "src/components/SidebarNav.tsx",
            "src/components/ArchivedEvidenceReportPreview.tsx",
            "src/components/AuditLogsView.tsx",
            "src/components/LoginPage.tsx",
            "src/components/login/LandscapeLiquidGlassRenderer.ts",
            "src/utils/api.ts",
            "public/assets/RUI_wallpaper_brand_mask.png",
            "package.json",
            "vite.config.ts",
            "DESIGN.md",
            "PRODUCT.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261217-03",
        "entryDate": "2026-12-17",
        "title": "手动跑批全链路重构、归档 MySQL 1038 根治、历史日期与本地目录递归配对修复及离线包复核",
        "summary": "根治批量重复跑批归档 MySQL 8.0 errno 1038（Out of sort memory）与临时文件名污染 documentKey 缺陷；重构手动跑批为独立强制全量重跑并修正终态与 10 项实时阶段指标；修复历史日期跨日上传被误过滤及前端切换历史日期未默认全天 24:00 的问题；升级打印商本地目录为单次只读递归索引与标准化精确配对，并完成全量/增量 Linux 离线包复核重建。",
        "category": "fix",
        "status": "done",
        "module": "批量任务 / 归档数据库 / 本地配对 / 离线交付",
        "highlights": [
            "create_record() 与 get_record_round_comparison() 改用轻列投影排序，并强制批量 policy_contract 使用权威 policy_no 作为 documentKey，彻底根治 MySQL 1038 (Out of sort memory)",
            "手动跑批默认 MANUAL_FULL 全量强制重跑，禁用历史指纹跳过与青云本地缓存复用，修正全败（FAILED）/ 零匹配 / 空窗口终态语义并在前端完整展示 10 项实时执行阶段与统计指标",
            "修复按日目录全天窗口 [00:00, 24:00) 下跨午夜/次日上传保单被 LastModified 误过滤的问题，前端切换任意历史业务日期自动默认全天 24:00",
            "打印商本地目录（VENDOR_PDF_DIR）升级为单次只读递归索引，支持多层日期/业务子目录、.pdf/.PDF 及标准化保单号精确配对，精准区分文件不存在、目录不可读、检索失败与多文件冲突",
            "复核并补齐离线包遗漏的 docs/mysql-migration-v3.sql、回滚脚本、Alembic 20261217_0009 清单与零依赖内网 3 连跑验收脚本 scripts/verify_manual_batch_rerun.py（默认端口 8011）",
        ],
        "affectedPaths": [
            "backend/app/services/records.py",
            "backend/app/services/batch_verify.py",
            "backend/app/services/batch_runner.py",
            "backend/app/services/batch_pipeline.py",
            "backend/app/services/batch_audit.py",
            "backend/app/services/s3_client.py",
            "backend/app/services/vendor_pdf_loader.py",
            "backend/app/api/v1/batch.py",
            "src/types/batch.ts",
            "src/components/BatchJobsPanel.tsx",
            "scripts/build_civs_offline_packages.py",
            "scripts/verify_manual_batch_rerun.py",
            "deploy/offline-install.sh",
            "docs/DEPLOY_OFFLINE_LINUX.md",
            "backend/tests/test_manual_batch_full_rerun_e2e.py",
            "backend/tests/test_batch_time_window_boundaries.py",
            "backend/tests/test_vendor_local_pdf_pipeline.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261217-02",
        "entryDate": "2026-12-17",
        "title": "台账报告核心矩阵口径收敛、核心字段值展示修复与验收台账 MySQL 503 根治",
        "summary": "修复批次 HTML 台账报告因字段键名不匹配导致核心字段基准/目标值恒显示为空的问题；将批次与单笔验收台账报告严格限定为核心核验矩阵字段及结论，剔除非核心通道与全文差异噪声；通过两阶段 ID-first 分页、延迟加载大 JSON、补齐批量 v3.1 契约持久化及 MySQL v3 幂等增量升级脚本（含排序索引）根治验收台账 503 异常。",
        "category": "fix",
        "status": "done",
        "module": "验收台账 / 台账报告 / MySQL 治理",
        "highlights": [
            "打通 final_verdict 与 report_export 的 oldPdfValue/oldValue 与 newPdfValue/newValue 双键映射，修复核心字段值在台账报告中显示为「—」的问题",
            "台账报告与 /api/v1/batch/ledger-reports 严格收敛为核心核验矩阵口径，统计 KPI、总览与逐单明细均与核心矩阵一致，不再混入非核心通道状态与全文差异",
            "验收台账列表改用两阶段 ID-first 分页并新增 created_at / (deleted_at, created_at) 索引，彻底消除 MySQL 8.0 errno 1038 (Out of sort memory) 与大 JSON N+1 超时 503",
            "补齐批量归档 v31_contract_json 与 MySQL 1205/1213 瞬时锁重试，交付 docs/mysql-migration-v3.sql 与 Alembic 20261217_0009 幂等升级及回滚方案",
        ],
        "affectedPaths": [
            "backend/app/services/final_verdict.py",
            "backend/app/services/batch_report.py",
            "backend/app/services/report_export.py",
            "backend/app/api/v1/batch.py",
            "backend/app/services/records.py",
            "backend/app/services/analytics.py",
            "backend/app/services/batch_pipeline.py",
            "backend/app/models/records.py",
            "backend/app/services/schema_migrate.py",
            "backend/alembic/versions/20261217_0009_ledger_sort_indexes.py",
            "docs/mysql-schema.sql",
            "docs/mysql-migration-v3.sql",
            "docs/mysql-migration-v3-rollback.sql",
            "docs/DEPLOY_OFFLINE_LINUX.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261216-02",
        "entryDate": "2026-12-16",
        "title": "批量 PDF 路径切换为本地只读目录与青云新路径、AI 场景参数对齐及离线包校验",
        "summary": "将打印商电子保单来源由 Oracle 数据库查询切换为部署服务器本地可配置只读目录（默认 /home/ruiapp/rzpdf/{保单号}.pdf，保留原 Oracle 逻辑注释停用以便恢复），并同步将青云打印平台 PDF 默认扫描根目录更新为 print-verify/inbound/new-pdf/；修复 AI 基座场景参数个数不匹配引发的 400 错误，完成全量回归测试与 Linux 离线全量/增量部署包重建校验。",
        "category": "infra",
        "status": "done",
        "module": "批量管道 / AI 基座 / 离线部署",
        "highlights": [
            "新增本地打印商 PDF 只读加载与异常治理模块，支持目录可配置（VENDOR_PDF_DIR），完整拦截目录缺失、权限不足、文件不存在（自动保持待配对）、非法路径/越界及文件损坏场景并记录审计事件",
            "默认批量模式切换为青云对象存储 + 本地打印商目录，原 Oracle 查询与下载逻辑注释停用不删除；将青云打印平台 PDF 默认扫描根目录更新为 print-verify/inbound/new-pdf/{yyyy}/{mm}/{dd}/{policyNo}.pdf",
            "修复 AI 基座场景调用因多传历史参数导致的参数个数不匹配（code=400）问题，将默认参数严格对齐为与发布提示词一致的 3 项并新增自动化防回归校验",
            "同步更新 Linux 离线部署手册、环境模板与 package.json，重新构建并逐项校验全量离线包与增量升级包完整性",
        ],
        "affectedPaths": [
            "backend/app/services/vendor_pdf_loader.py",
            "backend/app/core/config.py",
            "backend/app/services/batch_runner.py",
            "backend/app/services/batch_pipeline.py",
            "backend/app/services/s3_client.py",
            "backend/app/services/model_scene.py",
            "backend/app/api/v1/batch.py",
            "src/components/BatchJobsPanel.tsx",
            "src/types/batch.ts",
            ".env.example",
            "deploy/env.example",
            "docs/ai-base-scene-prompts.md",
            "docs/DEPLOY_OFFLINE_LINUX.md",
            "scripts/build_civs_offline_packages.py",
            "package.json",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261216-01",
        "entryDate": "2026-12-16",
        "title": "对比报告核心证据与按批次验收台账重构、隔离子进程防卡死及 AI 基座 401 自愈",
        "summary": "在单笔与批次对比报告中恢复严格仅限核心对比矩阵字段的「引擎差异与结构化证据」模块，统一结论中文化与 DESIGN.md 零多余圆角专业样式；重构批量任务报告与验收台账为按批次归档展示并支持单日/日期范围检索与在线预览；修复 PDF 隔离子进程启动握手与并发槽位泄漏导致的 120s 排队超时，以及 AI 基座场景调用 HTTP 401 令牌刷新与请求头自愈问题。",
        "category": "feature",
        "status": "done",
        "module": "对比报告 / 验收台账 / 比对引擎 / AI 基座",
        "highlights": [
            "恢复对比报告中的「引擎差异与结构化证据」模块，严格过滤并去重仅统计与展示核心对比矩阵字段的差异及结构化证据，杜绝无关正文噪声混入",
            "统一 HTML、Markdown、CSV 与批次报告中的结论中文化展示（如 match 映射为「一致」、BOTH_DIFF 映射为「双端差异」），不改变底层数据与状态定义",
            "统一单笔与批次 HTML 对比报告样式严格遵循 DESIGN.md：主容器与表格/KPI/差异框零圆角、四角建筑刻度、樱桃红语义色与 ≥ 12px 可读字号",
            "新增按批次聚合的批量报告检索接口与验收台账「批量任务报告」主视图，支持单日/日期范围检索、批次总体统计与弹窗在线预览完整报告，不影响单笔对比与核验明细",
            "修复 PDF 隔离子进程启动无握手、后台预热阻塞与并发槽位泄漏导致的 120s 排队超时；强化 AI 基座 401 令牌过期自动刷新、凭证指纹缓存失效及仅带 token Header 的自动降级策略",
        ],
        "affectedPaths": [
            "backend/app/services/report_export.py",
            "backend/app/services/batch_report.py",
            "backend/app/services/pdf_compare_store.py",
            "backend/app/services/model_scene.py",
            "backend/app/api/v1/batch.py",
            "backend/app/services/rbac_policy.py",
            "src/components/BatchLedgerReportsSection.tsx",
            "src/components/VerificationRecordsPanel.tsx",
            "src/App.tsx",
            ".env.example",
            "DESIGN.md",
            "PRODUCT.md",
            "AGENTS.md",
            "docs/development-log.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261215-03",
        "entryDate": "2026-12-15",
        "title": "内网 AI 基座全链路修复与调用持久化、工作台 Agent 实时进度及离线部署包重构",
        "summary": "定位并修复内网 AI 基座场景接口认证、请求头大小写与超时瓶颈，补齐数据库级 AI 调用台账持久化与一键实测诊断；双版对比工作台精简顶栏元信息并上线基于真实执行状态的中文 Agent 过程式进度时间线；移除核心字段矩阵中的附加险保障表并沉淀完整字段规范文档，同步复核重构 Linux 离线全量与增量部署包。",
        "category": "fix",
        "status": "done",
        "module": "AI 基座可观测性 / 工作台 / 离线部署",
        "highlights": [
            "修复 AI 基座配置兜底加载、裸地址自动补全与 HTTP 请求头大小写保留，将默认调用超时由 8 秒提升至 30 秒（上限 120 秒），新增管理员实时连通性探针接口与 401 请求头 A/B 诊断，并将成功、失败与降级记录持久化至数据库台账",
            "精简双版文档对比工作台顶栏与元信息条仅保留文档类型与文档标识，在右侧差异清单区域落地基于真实阶段推进的中文 Agent 过程式进度时间线",
            "从电子保单核心字段对照矩阵中移除附加险保障表，形成涵盖 16 项电子保单与 10 项产品说明书核心字段的规范文档",
            "全面复核并修正 Linux 离线部署手册与升级/回滚脚本，重新构建并校验最新全量与增量离线压缩包",
        ],
        "affectedPaths": [
            "backend/app/services/model_scene.py",
            "backend/app/services/ai_observability_store.py",
            "backend/app/services/pdf_compare_store.py",
            "backend/app/services/doc_policies/policy_contract.py",
            "backend/app/api/v1/governance.py",
            "src/components/RealPdfDualViewer.tsx",
            "src/components/AiObservabilityPanel.tsx",
            "src/components/SystemDiagnosticsSection.tsx",
            "docs/core-fields-reference.md",
            "docs/DEPLOY_OFFLINE_LINUX.md",
            "scripts/build_civs_offline_packages.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261215-02",
        "entryDate": "2026-12-15",
        "title": "信息架构、左侧全局导航与多格式工作台 UI/UX 系统化升级",
        "summary": "重构左侧导航为独立「新建对比」主入口与五大可折叠 RBAC 分组，落地桌面端非覆盖式平滑伸缩与全局快速跳转；专业工作台支持免建文件直接粘贴对比、基准目标互换、参数记忆与常用模板；新增统一任务中心、系统诊断标签页与帮助中心，并全站清除标题前装饰性图标与大型网站式页脚。",
        "category": "ui",
        "status": "done",
        "module": "信息架构与工作台体验",
        "highlights": [
            "重组左侧全局导航为独立「新建对比」主按钮与内容对比、业务核验、任务中心、系统管理、帮助与文档五大可折叠分组，按角色权限动态过滤菜单，桌面端实现 240px 与 64px 非覆盖式平滑伸缩且零横向溢出",
            "专业格式工作台自动锁定对应引擎并移除冗余格式路由选择，为纯文本、结构化数据、Markdown 与代码补齐直接粘贴对比、基准目标互换、参数自动记忆、常用模板及 Ctrl+K 全局快速跳转",
            "新增统一任务中心承接任务管理、历史记录与一键结果恢复；系统设置引入内部标签页并整合实时后端系统诊断；补齐使用指南与关于系统视图",
            "全站清除页面与章节标题前的装饰性图标并移除工作台大型网站式页脚，仅保留紧凑状态栏；修复项目目录更名后本地虚拟环境可编辑映射残留旧路径导致的隔离子进程比对异常，完成四视口布局及双 PDF 上传比对端到端实机浏览器验收",
        ],
        "affectedPaths": [
            "src/workbenchRoutes.ts",
            "src/utils/navPolicy.ts",
            "src/utils/compareWorkbenchPrefs.ts",
            "src/components/SidebarNav.tsx",
            "src/components/AppShell.tsx",
            "src/components/MultiFormatWorkbench.tsx",
            "src/components/TaskCenterPanel.tsx",
            "src/components/SystemDiagnosticsSection.tsx",
            "src/components/HelpCenterPanel.tsx",
            "src/components/CommandPaletteModal.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
            "src/App.tsx",
            "DESIGN.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261215-01",
        "entryDate": "2026-12-15",
        "title": "全系统品牌更名为「瑞智核芯 • 智核比对（IntelliDiff）」与项目仓库重命名",
        "summary": "将全站品牌、前后端展示文案、告警邮件、导出报告、运维脚本、离线部署包命名、核心文档及本地与远程 Git 仓库统一升级为「瑞智核芯 • 智核比对（RZCore · IntelliDiff）」，同时严格保持受保护 PDF 引擎资产零改动与既有内网 /civs 部署路径及协议 100% 兼容。",
        "category": "infra",
        "status": "done",
        "module": "品牌体系与工程治理",
        "highlights": [
            "前端登录页、左侧导航栏、页脚、页面标题与多格式对比报告导出统一切换为「瑞智核芯 • 智核比对（IntelliDiff）」，补充自动化品牌治理单测，并精简更新日志仅展示有实际工作内容的日期",
            "后端接口文档、引擎展示名、邮件告警模板、HTML 证据报告与场景提示词同步更名，既有 API 路径、Cookie、环境变量、加密上下文与数据库结构保持完全兼容",
            "统一 Linux 离线部署目录为 /idiff、服务名为 idiff.service、离线整包与增量包命名为 idiff-1.0.0-linux-x86_64-offline-{full,upgrade}.tar.gz，并在离线部署手册补齐从旧 /civs 实例安全迁移至 /idiff 的完整操作与回滚方案",
            "完成本地项目目录与远程 Git 仓库重命名至 IntelliDiff，经指纹校验全部九十六个受保护冻结文件零字节改动",
        ],
        "affectedPaths": [
            "index.html",
            "src/components/LoginPage.tsx",
            "src/components/SidebarNav.tsx",
            "src/components/DirectoryPrimitives.tsx",
            "src/components/viewers/UnifiedDiffInspector.tsx",
            "backend/app/main.py",
            "backend/app/services/alert_notify.py",
            "backend/app/services/report_export.py",
            "scripts/build_intellidiff_offline_packages.py",
            "docs/DEPLOY_OFFLINE_LINUX.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261214-05",
        "entryDate": "2026-12-14",
        "title": "Phase 5 宿主机与真实内网发布门禁终验",
        "summary": "多格式核心代码与非 PDF 能力已达发布候选标准，正式上线前仍须在真实 Git 宿主机及目标内网环境完成离线打包、实库迁移与真实保单性能终验。",
        "category": "infra",
        "status": "planned",
        "module": "发布验收与运维",
        "highlights": [
            "在真实开发仓库核验主分支提交血缘与四十二个受保护核心文件的零改动状态，并在完整后端运行环境中复跑全量回归测试与三方加速库验证",
            "在目标 MySQL 数据库执行增量迁移升降级演练，拉齐离线字体与运行轮子装配完整离线压缩包并在断网目标机执行零外链安装烟测",
            "在四核八吉字节目标硬件环境对授权真实电子保单执行连续三轮三十秒端到端性能与精度验收并留存仓库外脱敏证据",
        ],
        "affectedPaths": [
            "docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md",
            "docs/DEPLOY_OFFLINE_LINUX.md",
            "docs/INTRANET_ACCEPTANCE_1.0.0.md",
            "ROADMAP.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261214-04",
        "entryDate": "2026-12-14",
        "title": "Phase 4 全系统独立审计、多格式准确性基准、性能优化与安全加固",
        "summary": "建立覆盖全部八类非 PDF 格式的四十八组基准测试集，通过率由百分之六十点四二提升至百分之百；大样本图像与代码引擎最高提速十四点五四倍，并完成全链路安全加固、前端体验打磨与冗余文件清理。",
        "category": "engine",
        "status": "done",
        "module": "多格式引擎 / 安全与质量",
        "highlights": [
            "全部八类非 PDF 格式四十八组基准用例精确率、召回率、结论一致率与失败关闭有效率均达到百分百且零崩溃",
            "重构图像按行差分、代码分块对齐与文档单遍扫描管线，大样本图像提速十四点五四倍、代码提速六点九五倍、文档提速二点六五倍，全部大样本九十五分位耗时低于一百八十五毫秒",
            "新增跨引擎统一资源护栏与服务端并发限流，拦截危险实体扩展、不安全标签、嵌套与解压炸弹、嵌入式脚本及表格公式注入，补齐角色权限校验、字段白名单与安全响应头",
            "优化前端大文本与深层树三百行渐进渲染、点击差异平滑滚动定位、拖拽上传悬停反馈及表格公式风险提示条，清理六个零引用废弃前端文件并同步更新八份核心文档与二十章发布候选验收报告",
        ],
        "affectedPaths": [
            "backend/app/services/compare_platform/resource_guard.py",
            "backend/app/services/compare_engines/",
            "backend/tests/ground_truth/multi_format/manifest.json",
            "backend/tests/test_multi_format_accuracy_and_security.py",
            "backend/scripts/benchmark_multi_format.py",
            "server.ts",
            "src/components/MultiFormatWorkbench.tsx",
            "src/components/viewers/",
            "docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261214-03",
        "entryDate": "2026-12-14",
        "title": "Phase 2–3 八类多格式专业对比引擎与五套前端查看器全面上线",
        "summary": "零新增后端运行依赖落地纯文本、JSON、XML、YAML、CSV、图片、Markdown 与多语言代码八类专业引擎，配套五套切割玻璃前端专业查看器与真实子进程执行桥接。",
        "category": "feature",
        "status": "done",
        "module": "多格式对比工作台",
        "highlights": [
            "纯文本与结构化引擎支持编码与行尾符识别、路径级语义树、数组主键对齐、安全解析拦截及表格差异定位",
            "图片对比引擎支持多格式魔数校验、零依赖纯原生解码、像素差异热图叠加与差异包围框标注；文档引擎同步提供源码与沙箱安全预览对比",
            "多语言代码引擎支持只读静态符号提取与注释空白感知比对，前端开放全部六大格式工作台、离线示例生成、动态参数面板与右侧统一差异联动",
        ],
        "affectedPaths": [
            "backend/app/services/compare_engines/",
            "backend/app/services/compare_platform/cli_runner.py",
            "src/components/MultiFormatWorkbench.tsx",
            "src/components/viewers/",
            "src/utils/compareApi.ts",
            "docs/proposals/multi-format-platform/PHASE_2_3_IMPLEMENTATION_REPORT.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261214-02",
        "entryDate": "2026-12-14",
        "title": "Phase 0–1 统一对比平台底座、无损 PDF 适配与左侧折叠五区工作台重构",
        "summary": "在不改动四十二个受保护 PDF 核心引擎与基线文件的前提下，建成统一差异协议、魔数优先格式防伪识别、增量任务表及左侧可折叠全局导航与五区工作台壳层，并完成首轮独立审计缺陷清零。",
        "category": "ui",
        "status": "done",
        "module": "平台底座 / 界面与交互",
        "highlights": [
            "落地统一差异结果协议、失败关闭契约校验、魔数优先防伪识别与无损 PDF 适配层，既有保单与说明书比对接口及双屏体验保持完全兼容",
            "前端重构为左侧可折叠导航栏、顶部上下文栏、双栏主视口、可折叠属性差异栏与底部状态条五区结构，支持快捷键折叠与专注模式",
            "首轮独立事实审计收敛权限路由矩阵、复核状态双向映射、结构化覆盖度解析及能力状态诚实降级等十项缺陷，并修复嵌入式本地登录接口代理",
        ],
        "affectedPaths": [
            "backend/app/services/compare_platform/",
            "backend/app/services/compare_engines/pdf_engine.py",
            "backend/app/api/v1/compare.py",
            "backend/app/models/compare.py",
            "backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py",
            "src/components/SidebarNav.tsx",
            "src/components/AppShell.tsx",
            "src/types/unifiedCompare.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261214-01",
        "entryDate": "2026-12-14",
        "title": "多格式内容对比与验证平台架构演进设计及文档治理体系建立",
        "summary": "完成现有系统全量事实审计、二十章多格式平台架构与界面重构设计总报告、两份核心架构决策记录及十七份历史阶段报告归档。",
        "category": "infra",
        "status": "done",
        "module": "评测与架构",
        "highlights": [
            "确立渐进式多格式平台五段式架构、统一四层差异协议与保护既有 PDF 核心引擎零侵入的演进红线",
            "收敛七项关键架构决策并沉淀正式架构决策记录，将十七份历史报告归档至统一归档目录，确立单一规范与设计文档体系",
        ],
        "affectedPaths": [
            "docs/proposals/multi-format-platform/CIVS_MULTI_FORMAT_PLATFORM_DESIGN_REPORT.md",
            "docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md",
            "docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md",
            "docs/archive/README.md",
            "docs/development-log.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261211-01",
        "entryDate": "2026-12-11",
        "title": "按业务时区选择手动跑批窗口",
        "summary": "手动跑批可选业务日期和起止时间，系统保存扫描窗口及来源供失败续跑。",
        "category": "feature",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "扫描范围为左闭右开，支持按日和按小时目录，历史任务按原窗口及来源恢复。",
            "对象时间缺失且无法确认其是否位于部分时段时，明确报错。真实数据源全链路仍待现场验收。",
        ],
        "affectedPaths": [
            "src/components/BatchJobsPanel.tsx",
            "backend/tests/test_batch_time_window_boundaries.py",
            "PRODUCT.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261211-02",
        "entryDate": "2026-12-11",
        "title": "整理逐日开发归档并更新工作台日志",
        "summary": "核对历史开发记录、工程报告和提交记录，补齐可确认的日期与事项。",
        "category": "infra",
        "status": "done",
        "module": "更新日志",
        "highlights": [
            "区分已交付、待办和资料待补日期，保留已记录的验收范围。",
        ],
        "affectedPaths": [
            "src/data/roadmapSeed.ts",
            "src/components/RoadmapPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261209-01",
        "entryDate": "2026-12-09",
        "title": "补齐 AI 执行审计与批量邮件源 JSON 附件",
        "summary": "对比页加入可独立展开的 JSON 结果和 AI 调用面板，批量邮件支持按需附加后端生成的完整结果。",
        "category": "ui",
        "status": "done",
        "module": "对比验证 / 批量任务",
        "highlights": [
            "两个面板默认折叠，AI 面板展示实际调用、裁决时间线及可用的耗时和 Token 数据。",
            "邮件附件默认关闭，源 JSON 缺失、生成失败或与目标批次不匹配时阻断发送并记录审计。",
        ],
        "affectedPaths": [
            "src/components/AiObservabilityPanel.tsx",
            "src/components/ComparisonJsonPanel.tsx",
            "backend/app/services/batch_report.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261209-02",
        "entryDate": "2026-12-09",
        "title": "排查长文档延迟并加固离线 OCR 与旧库迁移",
        "summary": "定位表格提取的隐式推理和 PDF 并发开销，处理旧 CPU 上的 PaddleOCR 启动崩溃，收敛增量迁移契约。",
        "category": "infra",
        "status": "done",
        "module": "PDF 引擎 / 数据库",
        "highlights": [
            "对合成及混合文档实施专项性能回归。真实长保单的四核端到端验收于次日单独复测。",
            "迁移补齐复测链回填、唯一性预检和发布记录。当天执行基线回退并保留迁移与 OCR 兼容路径。",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/tables.py",
            "backend/app/services/pdf_compare/ocr_qr.py",
            "backend/app/services/schema_migrate.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261208-01",
        "entryDate": "2026-12-08",
        "title": "接入青云与 MySQL 回传源并补齐批量报告",
        "summary": "新增青云与 MySQL 配对模式，生成核心字段报告，支持间隔调度与故障恢复。",
        "category": "feature",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "补齐批次异常、中断审计和对象存储重试，确保局部失败可定位。",
            "离线环境增加 RapidOCR 支持，记录比对阶段耗时和可用的脱敏 AI 调用信息。",
        ],
        "affectedPaths": [
            "backend/app/services/batch_pipeline.py",
            "backend/app/services/batch_report.py",
            "backend/app/services/s3_client.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261208-02",
        "entryDate": "2026-12-08",
        "title": "完善隔离比对预热与 Linux 离线启动",
        "summary": "长文档比较支持预热和复用工作进程，按主机约束控制并发与内存回收。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎 / 离线交付",
        "highlights": [
            "完善原生文档比对界面及对齐异常处理，避免把未定位的技术差异渲染为业务差异。",
            "离线安装补齐 OCR 运行依赖与环境检查，性能验收按样本、资源与端到端路径另行记录。",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare_store.py",
            "deploy/offline-install.sh",
            "start.sh",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261207-07",
        "entryDate": "2026-12-07",
        "title": "修复整页差异红底遮挡",
        "summary": "收敛无局部定位差异的画布高亮，避免红底遮挡正文。",
        "category": "fix",
        "status": "done",
        "module": "PDF 引擎 / 对比验证",
        "highlights": [
            "延后对大幅嵌图差异的裁决，并加固视觉配准和 OCR 框的位置校验。",
        ],
        "affectedPaths": [
            "src/components/RealPdfDualViewer.tsx",
            "backend/app/services/pdf_compare/visual.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261205-06",
        "entryDate": "2026-12-05",
        "title": "登记离线交付后的技术待办",
        "summary": "当日归档记录了数据库迁移核验、集群队列、长文档提速、退化表格及国密证书链五项待办。",
        "category": "infra",
        "status": "done",
        "module": "评测与架构",
        "highlights": [
            "实施事项及其状态见「后续待办提醒」。",
        ],
        "affectedPaths": [
            "ROADMAP.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261204-01",
        "entryDate": "2026-12-04",
        "title": "落地青云与 Oracle 跑批并复验离线部署",
        "summary": "补齐字段级核验和青云、Oracle 配对入口，提供保留既有配置与数据的离线重部署流程。",
        "category": "infra",
        "status": "done",
        "module": "批量任务 / 离线交付",
        "highlights": [
            "离线包复验覆盖解包、安装、自检与启动，复验记录止于 OCR 推理冒烟前。",
        ],
        "affectedPaths": [
            "docs/OFFLINE_VERIFICATION_REPORT.md",
            "docs/DEPLOY_OFFLINE_LINUX.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261203-03",
        "entryDate": "2026-12-03",
        "title": "落地产品说明书策略和双模式比对工作台",
        "summary": "为产品说明书增加独立字段与风险矩阵，交付双模式回流工作台及通用归档。",
        "category": "feature",
        "status": "done",
        "module": "产品说明书 / 双版比对",
        "highlights": [
            "补齐 AI 辅助的确定性护栏，并完成功能审计、回归和浏览器流程走查。",
        ],
        "affectedPaths": [
            "B2_IMPLEMENTATION_REPORT.md",
            "B3_IMPLEMENTATION_REPORT.md",
            "TRACK_B_AUDIT_AND_E2E_REPORT.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261130-02",
        "entryDate": "2026-11-30",
        "title": "修复快速翻页和缩放的 PDF 渲染冲突",
        "summary": "取消同一画布上尚未完成的渲染任务，避免并发绘制引发报错。",
        "category": "fix",
        "status": "done",
        "module": "PDF 画布",
        "highlights": [
            "快速切换页面及缩放时保留最后一次有效渲染。",
        ],
        "affectedPaths": [
            "src/components/RealPdfDualViewer.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261129-01",
        "entryDate": "2026-11-29",
        "title": "统一三段顶栏并重整验收台账和系统设置",
        "summary": "统一导航与账号区，重排验收台账筛选和分析区域，按用途归并系统设置。",
        "category": "ui",
        "status": "done",
        "module": "导航 / 验收台账 / 设置",
        "highlights": [
            "梳理台账详情、归档文件和深度分析的工作路径，调整设置页分组与操作区。",
        ],
        "affectedPaths": [
            "src/App.tsx",
            "src/components/VerificationRecordsPanel.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261128-02",
        "entryDate": "2026-11-28",
        "title": "切换切割玻璃规范并重排工作台布局",
        "summary": "统一光学景深网格、无外框导航和筛选，重整对比验证及批量任务的纵向布局。",
        "category": "ui",
        "status": "done",
        "module": "工作台 / 设计系统",
        "highlights": [],
        "affectedPaths": [
            "DESIGN.md",
            "src/index.css",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261127-05",
        "entryDate": "2026-11-27",
        "title": "划分跑批源件与结果归档路径",
        "summary": "跑批只读扫描输入 PDF，将处理结果写入独立的核验结果路径。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "同步更新调度设置说明和结果归档口径。",
        ],
        "affectedPaths": [
            "backend/app/services/batch_pipeline.py",
            "docs/batch-s3-layout.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-09",
        "entryDate": "2026-11-26",
        "title": "将合同文件并入验收台账",
        "summary": "台账新增归档文件视图，共用详情抽屉并兼容原合同文件入口。",
        "category": "feature",
        "status": "done",
        "module": "验收台账",
        "highlights": [],
        "affectedPaths": [
            "src/components/VerificationRecordsPanel.tsx",
            "src/workbenchRoutes.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261125-05",
        "entryDate": "2026-11-25",
        "title": "升级多引擎 PDF 比对架构",
        "summary": "补齐文本、视觉和对象检测，收敛差异裁决与失败路径。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [],
        "affectedPaths": [
            "backend/app/services/pdf_compare/engine.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261118-01",
        "entryDate": "2026-11-18",
        "title": "交付分流来件的青云批量核验",
        "summary": "将对象存储分流来件接入批量核验，并接通 MySQL 兼容台账。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "承接前一天的流水线设计与准备工作，提交分流处理与持久化实现。",
        ],
        "affectedPaths": [
            "docs/batch-s3-layout.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261117-02",
        "entryDate": "2026-11-17",
        "title": "接入 AI 基座场景并完善核验台账",
        "summary": "将三个 AI 基座场景接入工作台入口，完善整页 OCR、台账详情和导出。",
        "category": "feature",
        "status": "done",
        "module": "对比验证 / 验收台账",
        "highlights": [],
        "affectedPaths": [
            "src/App.tsx",
            "docs/ai-base-scene-prompts.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261113-01",
        "entryDate": "2026-11-13",
        "title": "初始化电子保单诊断工作台",
        "summary": "建立项目和电子保单核验工作台的初始实现，形成后续前后端分层与批量核验的工程起点。",
        "category": "feature",
        "status": "done",
        "module": "对比工作台",
        "highlights": [],
        "affectedPaths": [
            "README.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261210-04",
        "entryDate": "2026-12-10",
        "title": "隔离主库与电子保单数据源，验证查询和下载链路",
        "summary": "修复容器配置覆盖、兼容模式默认复用主库及历史批次续跑改用当前数据源的问题。合成保单查询与 PDF 完整下载已通过，真实 SQL 和保单下载仍待内网验收。",
        "category": "fix",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "默认由独立 Oracle 连接按保单号查询 EDOR_URL。历史批次按原始来源续跑，兼容 MySQL 模式须显式启用主库复用。",
            "同一保单返回不同 URL 且缺少可判定的业务顺序时，记录冲突并停止配对。",
            "本机到两台内网数据库的 TCP 路径超时。模拟链路命中 1 条记录，HTTP 200 下载单页 PDF，并核对 SHA-256 和合成保单号。",
        ],
        "affectedPaths": [
            "backend/app/core/config.py",
            "backend/app/services/batch_runner.py",
            "backend/app/services/oracle_client.py",
            "backend/app/services/pub_email_client.py",
            "deploy/docker-compose.yml",
            "development-log.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261210-03",
        "entryDate": "2026-12-10",
        "title": "核心矩阵终验收尾与离线交付验证",
        "summary": "人工触发和定时跑批共用核心矩阵客户端，终验仍以已保存的后端矩阵为准。已完成离线部署验证并整理内网验收交接。",
        "category": "infra",
        "status": "done",
        "module": "终验与部署",
        "highlights": [
            "页预审使用矢量文字和本地 OCR。AI 只读辅助，后端校验矩阵引用、字段状态和双侧保单身份。",
            "断网 Rocky Linux 8 容器验证 RapidOCR、静态页面、健康检查、PDF 上传及持久化终验。",
            "青云、真实数据库、AI 基座和真实保单的内网验收仍待执行。",
        ],
        "affectedPaths": [
            "backend/app/services/model_scene.py",
            "backend/app/services/final_verify.py",
            "docs/INTRANET_ACCEPTANCE_1.0.0.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261210-02",
        "entryDate": "2026-12-10",
        "title": "保留差异侧栏筛选并补齐 AI 分诊失败记录",
        "summary": "比对进行中仍显示搜索和分类筛选，完成后呈现差异卡片。AI 辅助分诊失败时，调用记录保留具体错误。",
        "category": "ui",
        "status": "done",
        "module": "对比验证",
        "highlights": [
            "移除侧栏「高亮差异」开关，双栏画布高亮默认开启。",
            "子线程分诊失败会回传错误码和错误信息，并出现在「AI 调用情况」面板。",
        ],
        "affectedPaths": [
            "src/components/RealPdfDualViewer.tsx",
            "backend/app/services/pdf_compare/llm_triage.py",
            "DESIGN.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261210-01",
        "entryDate": "2026-12-10",
        "title": "完成 Windows 四核性能复测并回退较慢候选",
        "summary": "在四核、8 GiB 限制下验证隔离进程的真实 PDF 比对。保留首轮 RapidOCR 改造，回退同期对照中变慢的零拷贝候选。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "首轮三次运行均值由 134.201 秒降至 123.185 秒，计入工作进程回收与重启。",
            "同期复测中候选均值 94.889 秒，对照均值 84.068 秒。30 秒目标尚未达到，真实样本的全量人工真值仍待核对。",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/ocr_qr.py",
            "backend/app/services/pdf_compare_store.py",
            "backend/scripts/perf_e2e.py",
            "development-log.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261207-06",
        "entryDate": "2026-12-07",
        "title": "根治双 PDF 比对 300 秒超时失败，视觉配准提速 3 倍并升级异步轮询与实时进度",
        "summary": "定位并修复长文档比对长时间停在「全量对比引擎扫描中...」最终触发子进程 300 秒硬超时失败的问题：消除视觉复核与全页视觉间的重复配准、修复 PaddleOCR 线程被 OMP_NUM_THREADS=1 节流、前端改为异步入队轮询并实时展示阶段/OCR 页数与已用时；真实 66 页 vs 68 页冷启动子进程端到端 224.5 秒成功完成。",
        "category": "fix",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "visual.py / engine.py 启用灰度 SSIM、下采样 findTransformECC（max_side<=640）与分块短路，并在 verify_ocr_diffs_visually 与 compare_visual 间共享 96 DPI 配准缓存：配准调用由 79 次（45.5 秒）降至 43 次（8.3 秒），视觉总耗时由 84.7 秒降至 27.1 秒（提速 3.1 倍）",
            "ocr_qr.py 修复 import paddleocr 自动注入 OMP_NUM_THREADS=1 导致单线程节流的缺陷，并将 200 DPI OCR 页二维码扫描降采样至 150 DPI；extract.py 原生富文本页跳过冗余 72 DPI dHash 光栅渲染",
            "pdf_compare_store.py 修复异步任务脱离会话访问路径隐患、透传子进程真实失败/超时原因（保留 Fail-Closed 语义），并通过轻量进度文件向前端实时上报 6 个执行阶段与 OCR 进度页数；单文档超时与 Nginx 代理对齐为 480 秒 / 540 秒",
            "App.tsx / RealPdfDualViewer.tsx 切换至 POST /api/v1/pdf-compare/tasks?async=true + 1.2 秒轮询，切换文件或卸载自动调用 /cancel 强杀旧子进程，并实时展示当前阶段与已用时",
        ],
        "affectedPaths": [
            "backend/app/core/config.py",
            "backend/app/services/pdf_compare/engine.py",
            "backend/app/services/pdf_compare/extract.py",
            "backend/app/services/pdf_compare/ocr_qr.py",
            "backend/app/services/pdf_compare/visual.py",
            "backend/app/services/pdf_compare_store.py",
            "deploy/nginx.conf",
            "src/App.tsx",
            "src/components/RealPdfDualViewer.tsx",
            "src/types/pdfCompare.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261207-05",
        "entryDate": "2026-12-07",
        "title": "清零双屏整页红框与大图哈希误报，重构跨尺寸/白边混排 OCR 视觉对齐门禁",
        "summary": "基于真实 66 页 vs 68 页跨版本保单逐页诊断，系统修复整页底图/扫描页被大片红色覆盖及侧边栏大量图像哈希/OCR 误报问题：全文档 ≥50% 面积图形红框由 57 条清零至 0 条，封面 P.1、公司简介 P.2 与 P.65 均收敛至零内容误报，16 项核心字段保持 100% 检出无回归。",
        "category": "fix",
        "status": "done",
        "module": "对比验证",
        "highlights": [
            "graphics.py 对面积 ≥45% 嵌入大图及扁平光栅 vs 密集矢量轮廓页延迟至渲染像素空间定位局部残差，去重同位置堆叠重复 XRef，并将局部图像差异由原始 SHA256 前缀转为可读中文位置说明",
            "RealPdfDualViewer.tsx / pdfCompareHelpers.ts / DESIGN.md 对 >50% 页面面积或整页技术类差异默认不渲染半透明红底遮罩，仅选中卡片时以 1px 透明虚线外框提示",
            "visual.py 升级全局仿射 + 非白边内容边界对齐、重叠分块模糊 NCC 与字符尺度子窗口防漏报护栏，精准过滤跨模板白边缩放与 OCR 误识/断行噪点，同时 100% 检出单数字/否定词/印章/局部涂改变异",
            "ocr_qr.py 修正标题/冒号称谓/句末短行合段边界并恢复 Linux libgomp 预加载与 SystemExit 降级保护；normalize.py 补齐 1–5 位短整数 critical_tokens 护栏",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/graphics.py",
            "backend/app/services/pdf_compare/visual.py",
            "backend/app/services/pdf_compare/ocr_qr.py",
            "backend/app/services/pdf_compare/normalize.py",
            "backend/app/services/pdf_compare/text_diff.py",
            "backend/app/services/pdf_compare/semantic.py",
            "backend/tests/test_visual_and_large_image_accuracy.py",
            "src/components/RealPdfDualViewer.tsx",
            "src/utils/pdfCompareHelpers.ts",
            "DESIGN.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261207-04",
        "entryDate": "2026-12-07",
        "title": "Engine v3.0 五层轻量化高精度引擎落地：80 页提速 7.5 倍、原生零光栅化防线与 P0 漏报清零",
        "summary": "构建「运行时基础 → 原生检测 → 逻辑文档理解 → 确定性裁决 → 只读解释审计」五层单向架构（主链路零重型视觉神经网络），80 页合成原生保单总耗时由 124.4 秒降至 16.6 秒（-86.7%），全页光栅化由 480 次降至 0 次，峰值 RSS 控制在 164.2 MB，跨引擎 0.6pt 微偏移误报从 641 条收敛至 2 条精确业务差异。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "清零六类 P0 确定性漏报：强制比对表格表头单位（元/万元）、修复无主键回退跳过主键列、页脚/边栏规则增加边缘带几何门控（根治受益比例 1/2→1/3 与标题误杀）、修复 reflow uncertain 死代码并上报 DP 超限阻塞区、新增子集字体级 CMap 坏码检测、语义层增补否定词/极性/实体硬拦截",
            "落地 LogicalDocument IR、零模型多页高频聚类剥离页眉/页脚/100+页边栏、章节锚点跨页逻辑流与跨页多段高亮坐标、基于 get_drawings() 的矢量交点/斑马纹建表（支持 1 矩形拆边、0 宽线、虚线与任意列合并单元格）及跨行/全页伪粗体去重",
            "上线 native_roi_fast / strict_full_raster 双视觉模式、按 xref 缓存+矢量 ROI 裁切 QR 解码（耗时 9.6s→23ms）、矢量印章 150 DPI 局部 ROI 验真、seqno 矢量盖字遮挡检出、灰度 SSIM 与 10 项环境变量一键回滚开关",
            "新增按需局部 rawdict 字符级精确 BBox、打印模板排版健康度体检（文字重叠撞车、页边/单元格溢出截断、红字/免责加粗退化）、增量 diffCards[] 红删绿增修订卡片、五级 noiseTier 低噪分层与受控内网 LLM 语义折叠缓存",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/logical_doc.py",
            "backend/app/services/pdf_compare/chrome_stripper.py",
            "backend/app/services/pdf_compare/logical_flow.py",
            "backend/app/services/pdf_compare/vector_table.py",
            "backend/app/services/pdf_compare/char_bbox.py",
            "backend/app/services/pdf_compare/layout_health.py",
            "backend/app/services/pdf_compare/diff_cards.py",
            "backend/app/services/pdf_compare/feature_flags.py",
            "backend/scripts/benchmark_pdf_compare.py",
            "docs/superpowers/plans/2026-12-07-insurance-pdf-diff-engine-v3-plan.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261207-03",
        "entryDate": "2026-12-07",
        "title": "双屏画布升级字符级精确高亮与五级低噪分层着色，对齐前后端白名单契约",
        "summary": "在不新增视觉色相的前提下升级前端双屏对比契约与画布高亮层，优先按字符级精确框与跨页续句多段框定位差异，并按风险分层区分实线樱桃红、品牌蓝与低噪虚线灰框，同步补齐前端白名单对 fieldKey/fieldLabel 的匹配对齐。",
        "category": "ui",
        "status": "done",
        "module": "对比验证",
        "highlights": [
            "RealPdfDualViewer 画布优先渲染 oldCharBBoxes/newCharBBoxes 精确字符框（改 1 位数字精准框选该数字）及跨页续句 oldExtraBoxes/newExtraBoxes 末页高亮框",
            "严格遵循 DESIGN.md 既有色板实现五级低噪着色：critical/substantive 采用樱桃红实线、review 采用品牌蓝实线、informational/noise 采用中性灰虚线弱化展示",
            "同步扩展 pdfCompare.ts 增量契约（diffCards、noiseTier、layoutHealth、visualAuditMode、uninspectedRegions）并补齐 src/utils/ignoreRules.ts 字段键匹配一致性",
        ],
        "affectedPaths": [
            "src/types/pdfCompare.ts",
            "src/components/RealPdfDualViewer.tsx",
            "src/utils/ignoreRules.ts",
            "DESIGN.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261207-01",
        "entryDate": "2026-12-07",
        "title": "Engine v3.0 Phase 5：真实业务长保单双轨对拍、并发长稳压测与灰度回滚演练",
        "summary": "规划在预发与 Linux 离线部署环境下使用真实脱敏/只读长保单样本，开展 native_roi_fast 与 strict_full_raster 双轨零漏报对拍、12–24 小时并发长稳 RSS 监测及单开关 5 分钟回滚演练。",
        "category": "infra",
        "status": "planned",
        "module": "性能与验收",
        "highlights": [
            "覆盖主险、附加险、分红/万能及 60–128 页长保单真实样本，验证 native_roi_fast 对比 strict_full_raster 漏报率为 0%",
            "在混入扫描/坏字体页触发冷门 OCR 场景下监测 24 小时 Worker RSS 回收曲线、FD 与临时目录无泄漏、300s 超时率为 0%",
            "实操验证环境变量单开关回退至旧视觉/旧匹配路径及历史任务详情 100% 兼容读取",
        ],
        "affectedPaths": [
            "backend/scripts/benchmark_pdf_compare.py",
            "backend/app/core/config.py",
            "docs/superpowers/plans/2026-12-07-insurance-pdf-diff-engine-v3-plan.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261206-02",
        "entryDate": "2026-12-06",
        "title": "五大架构体检短板全链路修复：Fail-Closed 收口、国密 SM2/SM3 验签与进程级隔离",
        "summary": "按 P0 至 P2 优先级完成五大核心短板的代码级落地与多维度回归验收：收紧跨页移位降噪与短整数保护、补齐透明通道与矢量勾选/印章/OCR 表格/矢量二维码覆盖、落地单文档与批量单槽位进程故障隔离、增强多附险与中文大写金额互核并收敛前后端核心核验口径，同时零第三方依赖实现国密 SM2/SM3 密码学验签。",
        "category": "fix",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "严守 Fail-Closed 与防漏报底线：跨页移位字段收紧为相邻 1 页严格标签-数值配对，千分位归一并保留 1–5 位短整数拦截等待期与比例漏检，顺序反转实质编辑不再被吞噬，OCR/二维码异常强制拒判一致，终验护栏覆盖全量 16 项保单核心字段与多附险表",
            "补齐视觉与对象覆盖盲区：嵌入图片合成透明掩码与 Alpha 通道，激活扫描页 OCR 表格重建（含精度门控），新增矢量勾选框、红蓝印章与密集矢量方块二维码检测，保单与产品说明书双轨统一消费后端权威核心核验矩阵",
            "强化并发与进程级隔离：单文档比对默认运行于独立子进程（300 秒超时强杀、支持取消抢占终止与 300 页上限，代理层同步对齐 100MB/360s），批量跑批拆分为按槽位独立单 Worker 进程池并解耦 OCR 线程配额",
            "落地多附险结构化核对、中文大写人民币与万元/元互核、等比微缩放与扁平页精细微改视觉检出，以及零外部依赖的国密 SM3/SM2 密码学验签、多签名遍历、防阴影攻击字节区间核查与逻辑校准评分模型",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/objects.py",
            "backend/app/services/pdf_compare/graphics.py",
            "backend/app/services/pdf_compare/ocr_qr.py",
            "backend/app/services/pdf_compare/semantic.py",
            "backend/app/services/pdf_compare/normalize.py",
            "backend/app/services/doc_policies/policy_contract.py",
            "backend/app/services/batch_runner.py",
            "backend/app/services/pdf_compare_store.py",
            "backend/app/services/final_verify.py",
            "src/App.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261206-01",
        "entryDate": "2026-12-06",
        "title": "PDF 比对引擎架构级只读评估（五大维度全面体检）",
        "summary": "从比对维度覆盖矩阵、算法鲁棒性与语义准确性、可信度与 Fail-Closed 安全性、性能内存与并发规模上限、综合能力分级五大维度对双 PDF 比对引擎开展基于代码事实与实测数据的全面体检，定位出 5 项 P0/P1/P2 核心短板并制定修复方案。",
        "category": "infra",
        "status": "done",
        "module": "评测与架构",
        "highlights": [
            "系统核查矢量文本、跨页表格、勾选符号、矢量图形与印章、透明通道图片、扫描 OCR、二维码、PDF 内部对象与国密签章九大维度的真实落地边界与覆盖盲区",
            "逐项审计页面对齐、双通道配准、证据融合去噪、核心字段语义归一与跨险种通用性，并复核单份 10/60/120 页保单耗时、内存峰值与批处理隔离风险",
            "形成可直接上线、需人工兜底与暂不具备三级能力清单，明确 5 项高优先级短板改造路线并进入全链路闭环修复",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/engine.py",
            "PRODUCT.md",
            "AGENTS.md",
            "ROADMAP.md",
            "ARCHITECTURE.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261205-04",
        "entryDate": "2026-12-05",
        "title": "内网连通后执行本地历史数据迁入 MySQL 生产库核验",
        "summary": "在内网数据库地址可达后，运行内置一键迁移工具将本地历史验证台账、差异白名单、工作台设置与操作审计幂等同步至 MySQL 主库。",
        "category": "infra",
        "status": "planned",
        "module": "运维与数据库",
        "highlights": [
            "运行迁移工具比对十二张核心业务表迁入前后记录数一致性并验证重复执行幂等性",
            "在真实多合同跑批负载下复核连接池回收、跨节点触发锁与索引慢查询表现",
        ],
        "affectedPaths": ["scripts/migrate_sqlite_to_mysql.py", "docs/mysql-schema.sql"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261205-03",
        "entryDate": "2026-12-05",
        "title": "多节点横向扩容场景下演进外部分布式任务队列",
        "summary": "当前单机独立子进程池已具备超时硬终止与内存定额回收能力；后续若日均吞吐扩展至万份级多实例集群，可平滑挂载外部分布式消息队列。",
        "category": "infra",
        "status": "planned",
        "module": "批量任务",
        "highlights": [
            "直接复用现有独立子进程任务入口函数对接分布式工作节点，无需重写核验流水线",
            "支持多台计算节点弹性消费青云对象存储待核验批次并统一回写 MySQL 主库",
        ],
        "affectedPaths": ["backend/app/services/batch_worker.py", "backend/app/services/batch_runner.py"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261205-02",
        "entryDate": "2026-12-05",
        "title": "单边表格结构退化时的行级细粒度差异对齐回退",
        "summary": "当一侧电子保单表格有完整网格线而另一侧退化为无框纯文本行时，在现有整表结构告警基础上进一步定位具体变更行与数值。",
        "category": "engine",
        "status": "planned",
        "module": "PDF 引擎",
        "highlights": [
            "在单侧表格缺失网格结构时自动回退至按保单年度或行首锚点的行级文本序列比对",
            "精准高亮退化表格内部发生的个别金额或费率差异，降低人工整表核对成本",
        ],
        "affectedPaths": ["backend/app/services/pdf_compare/tables.py", "backend/app/services/pdf_compare/fusion.py"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261205-01",
        "entryDate": "2026-12-05",
        "title": "超大非同源保单只读解析并行化与二维码候选区域裁剪加速",
        "summary": "针对 60 至 128 页存在实质版本差异的超大保单，进一步压缩全文文本提取与条码解码耗时，降低高并发跑批单页计算开销。",
        "category": "engine",
        "status": "planned",
        "module": "PDF 引擎",
        "highlights": [
            "仅对检测到方形定位特征的二维码候选局部区域执行高分辨率解码，避免无码页整页扫描",
            "将无状态只读页面文本与矢量特征提取按页分片并行化，缩短百页级非同源合同总耗时",
        ],
        "affectedPaths": ["backend/app/services/pdf_compare/extract.py", "backend/app/services/pdf_compare/ocr_qr.py"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261128-01",
        "entryDate": "2026-11-28",
        "title": "多险种回归基线库与模板版本对比",
        "summary": "规划按险种模板维度沉淀历史回归基线，支持新旧模板迭代前后的差异回归率横向对照。",
        "category": "feature",
        "status": "planned",
        "module": "验收看板",
        "highlights": [
            "按险种与模板号聚合近 30 天回归通过率与高频退化字段",
            "支持导出版本发布前签核报告并关联历史复测轮次",
        ],
        "affectedPaths": ["/analytics", "backend/app/services/analytics.py"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261203-02",
        "entryDate": "2026-12-03",
        "title": "语义差异比对引擎全面升级：章节感知对齐、跨页逻辑表与勾选框语义归一",
        "summary": "系统治理不可见非字符填充、页边竖排章节条干扰、跨页重排与勾选符号格式差异等根因，实测真实保单样例将误报噪声从 152 条收敛至 15 条精准差异并完整检出全部 5 处高风险实质缺陷。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "清洗不可见非字符填充并剥离页边竖排章节条与横向表格左侧竖排表头，消除整页行索引错位与正文串字",
            "统一勾选符号、币种千分位、日期与全半角标点语义判定，同时精准捕获投保单交费方式、红利领取方式等关键勾选丢失的高风险告警",
            "支持目录页、保险单跨页移位字段、现金价值跨页逻辑表、投保单跨页重排与健康告知问卷按列对齐，并对纯图像渲染页输出统一的视觉复核提示，前后端及逐页要素解析全链路同步落地",
        ],
        "affectedPaths": [
            "server/semanticCompare.ts",
            "server/pdfCompareEngine.ts",
            "backend/app/services/pdf_compare/semantic.py",
            "backend/app/services/pdf_compare/normalize.py",
            "backend/app/services/pdf_compare/text_diff.py",
            "src/utils/pageElements.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261203-01",
        "entryDate": "2026-12-03",
        "title": "核心四字段核验精度修复、双端规则同步与兼容后端代理完善",
        "summary": "定位并修复交费方式、保险期间、身故受益人与被保险人证件有效期四个核心字段的抽取和语义比对偏差，同步前后端核验规则并修复本地开发环境后端代理连不通问题。",
        "category": "fix",
        "status": "done",
        "module": "对比验证",
        "highlights": [
            "交费方式与保险期间优先按保障计划表列序抽取并兼容粘连文本与同义表述，避免误取条款正文枚举项",
            "修复单字符重复检测阈值过宽导致证件号栅格数字丢失的问题，严格限定被保险人区段作用域以准确识别打印平台版证件有效期",
            "身故受益人抽取阶段保留原文表述（如「法定受益人」），比对阶段按法定语义等价判定并同步前后端测试基线；完善单进程兼容后端服务消除本地接口连接拒绝异常",
        ],
        "affectedPaths": [
            "src/utils/pdfReconciler.ts",
            "backend/app/services/doc_policies/policy_contract.py",
            "server.ts",
            "src/utils/pdfReconciler.test.ts",
            "backend/tests/test_policy_contract_fields.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261127-04",
        "entryDate": "2026-11-27",
        "title": "全站高通透玻璃拟态视觉升级与水平滑块单选组件统一覆盖",
        "summary": "大幅提升全站面板、卡片、导航、表单与弹窗的光学通透度，让底层冰白柔光与蓝色网格自然透现，并将水平发光滑块单选组统一覆盖至全部业务页面。",
        "category": "ui",
        "status": "done",
        "module": "设计系统",
        "highlights": [
            "重构主面板、嵌套子卡片、凹陷工具井、悬浮顶栏、登录卡与弹窗四级高通透磨砂层次，清理冗余实色遮挡色块并补齐浏览器兼容降级",
            "全站单选筛选与视图切换统一升级为高通透水平滑块单选组，支持不等宽选项自适应对齐、底部品牌蓝柔光滑条平滑过渡与键盘方向键无障碍切换",
            "覆盖对比验证双屏工具栏、逐页要素检查、快速白名单豁免、批量任务、验收台账、操作审计弹窗、系统设置及更新日志全部单选交互",
        ],
        "affectedPaths": [
            "DESIGN.md",
            "src/index.css",
            "src/components/GlassRadioGroup.tsx",
            "src/components/VerificationRecordsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261127-03",
        "entryDate": "2026-11-27",
        "title": "登录与账号身份精简及系统设置「告警与推送」折叠交互",
        "summary": "移除登录页与顶栏账号菜单中的复核人姓名输入项，仅保留工号与密码认证；同时为系统设置页「告警与推送」区块增加默认展开的平滑收起与展开能力。",
        "category": "feature",
        "status": "done",
        "module": "认证与设置",
        "highlights": [
            "登录界面仅保留工号、密码与统一认证入口，右上角账号菜单同步精简并保持后端登录认证契约完全兼容",
            "系统设置「告警与推送」支持点击标题栏平滑折叠与展开，收起态持续展示自动告警开关、值班收件人数与最近发送结果摘要徽章",
            "更新日志支持服务端持久化记录与内置交付里程碑自动合并展示，确保最新交付进展实时完整呈现",
        ],
        "affectedPaths": [
            "src/components/LoginPage.tsx",
            "src/components/OperatorIdentityBar.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
            "src/components/RoadmapPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261127-02",
        "entryDate": "2026-11-27",
        "title": "切换主数据库至 MySQL 并落地独立子进程池批量隔离架构",
        "summary": "将系统默认持久化主库切换至 MySQL（自动建库、连接池预检回收与跨实例触发锁），并将单合同跑批执行器迁移至独立子进程池，实现单合同超时硬终止与内存定额回收。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "默认配置、启动脚本与容器编排全面切换至 MySQL，配套本地历史数据一键幂等迁移工具",
            "单合同核验运行于独立子进程池，单进程每满定额任务自动重建回收内存，超时直接强杀问题子进程且不波及同批正常合同",
            "批量任务页新增数据库方言与子进程隔离执行器状态指示，更新日志页新增「后续待办提醒」视图",
        ],
        "affectedPaths": [
            "backend/app/core/config.py",
            "backend/app/services/batch_worker.py",
            "backend/app/services/batch_runner.py",
            "scripts/migrate_sqlite_to_mysql.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261127-01",
        "entryDate": "2026-11-27",
        "title": "PDF 对比引擎与多合同并发跑批深度审计及全链路修复",
        "summary": "基于真实百页电子保单完成对比引擎与批量任务端到端实测治理，清零重存细线误报、补齐图文混排扫描图局部篡改检出，并解决并发跑批锁冲突与统计双计问题。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "修复零宽细矢量线重存误报（12 页真实保单误报由 174 条清零）与表格单列改名失配问题",
            "打通图文混排页混合识别、嵌入大图分块峰值校验与局部高对比度残差检测，60 页同源快检由 57.87 秒降至 0.49 秒",
            "修复并发跑批事务锁冲突、双侧未载明可选字段误判、运行中取消回滚、同前缀防重入及明细与台账差异计数口径对齐",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/engine.py",
            "backend/app/services/pdf_compare/visual.py",
            "backend/app/services/batch_pipeline.py",
            "backend/app/services/batch_verify.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-08",
        "entryDate": "2026-11-26",
        "title": "全站光学玻璃质感与字阶留白系统升级",
        "summary": "参考现代光学玻璃界面与微浮雕层次语言，统一升级全站四级磨砂表面、磨砂玻璃图标容器、字号行高阶梯与响应式留白。",
        "category": "ui",
        "status": "done",
        "module": "设计系统",
        "highlights": [
            "建立主面板、嵌套子卡片、凹陷工具井与高清晰弹窗四级光学磨砂层次及发丝镜面高光",
            "全站清零小于 12px 的微字，正文升级至 15.5px / 1.72 行高，适配桌面宽屏与移动端五列顶栏零裁切",
        ],
        "affectedPaths": ["src/index.css", "DESIGN.md", "src/components/DirectoryPrimitives.tsx"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-07",
        "entryDate": "2026-11-26",
        "title": "P1/P2/P3 值班告警邮件分级推送落地",
        "summary": "按已批准方案实现恢复通知、WAITING_PAIR 超阈、任务中断与终验失败等分级邮件，并写入审计与设置项。",
        "category": "feature",
        "status": "done",
        "module": "值班告警",
        "highlights": [
            "P1 恢复、P2 WAITING_PAIR≥10 / INTERRUPTED、P3 lastResult 终验失败联动 ALERT_EMAIL",
            "workbench_settings 与审计日志贯通告警事件，并补齐邮件单测",
        ],
        "affectedPaths": [
            "backend/app/services/alert_notify.py",
            "backend/app/services/workbench_settings.py",
            "backend/tests/test_alert_email.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-06",
        "entryDate": "2026-11-26",
        "title": "AI Base model_scene 调用链加固",
        "summary": "在正式配置密钥前先修调用契约：域名校验、正文裁剪、图片参数与失败重试，避免空参泄漏与误触未配置场景。",
        "category": "engine",
        "status": "done",
        "module": "AI 终验",
        "highlights": [
            "configured() 校验域名与凭证；文章正文裁剪；IMAGE_PARAM 空值兜底为 pageImage",
            "vision / semantic / final_verify 统一重试与内容组装，并补齐 model_scene 单测",
        ],
        "affectedPaths": [
            "backend/app/services/model_scene.py",
            "backend/app/services/vision.py",
            "backend/app/services/final_verify.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-05",
        "entryDate": "2026-11-26",
        "title": "青云对象存储路径、健康探测与入口脚本加固",
        "summary": "新合同根目录改为 pdf/，兼容旧本地 /tmp/pdf；补齐 endpoint 与缺配字段探测；启动脚本自动回收占用的 8001。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "s3_layout/config 切换至 pdf/ 并保留 /tmp/pdf；endpoint 规范化为 https",
            "health/doctor 暴露 s3_config_gaps；start 脚本先释放占用端口再拉起",
        ],
        "affectedPaths": [
            "backend/app/services/s3_layout.py",
            "backend/app/services/s3_client.py",
            "start.ps1",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-04",
        "entryDate": "2026-11-26",
        "title": "登录壁纸、导航层级与对象存储对外文案收敛",
        "summary": "更换登录壁纸并居中标题；主导航下移并加大字号；用户可见文案退役「S3」，统一为「青云对象存储」。",
        "category": "ui",
        "status": "done",
        "module": "登录门禁",
        "highlights": [
            "更新壁纸；登录卡标题居中、去除返回、直立 or 分隔并上调一级字号",
            "顶栏导航下移加大；设置/台账/文档中对外 S3 改写为对象存储表述",
        ],
        "affectedPaths": [
            "src/components/LoginPage.tsx",
            "src/App.tsx",
            "public/assets/RUI_wallpaper.jpg",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-03",
        "entryDate": "2026-11-26",
        "title": "批量核对全链路加固与文档/Schema 对齐",
        "summary": "全面审查批量扫描→配对→比对→台账→告警衔接，修复取消/续跑/异步与看板口径问题，并补齐生产 DDL 缺口。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "跑批/续跑支持异步返回；取消可中止未完成合同；续跑沿用任务旧件快照并支持含跳过项",
            "看板待续跑排除已取消批次；health 校验本地旧合同目录；补齐 roadmap_entries DDL 与双端旧件文档",
        ],
        "affectedPaths": [
            "backend/app/services/batch_runner.py",
            "src/components/BatchJobsPanel.tsx",
            "docs/mysql-schema.sql",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-02",
        "entryDate": "2026-11-26",
        "title": "术语收敛为「打印服务商」并精修更新日志字体",
        "summary": "全站将「打印服务提供商」统一为「打印服务商」，更新日志日期改衬线、相对时间改无衬线正体。",
        "category": "ui",
        "status": "done",
        "module": "比对工作台",
        "highlights": [
            "UI、后端备注、文档与导出报告统一「打印服务商 / 打印平台」",
            "更新日志 L1 日期 Adobe Jenson Pro，相对时间 Inter 正体并略增间距",
        ],
        "affectedPaths": ["src/index.css", "DESIGN.md", "PRODUCT.md"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261126-01",
        "entryDate": "2026-11-26",
        "title": "批量任务差异自动归因与厂商整改单导出",
        "summary": "正在将高频缺陷字段与模板定位规则联动，自动按外采模板归类生成限期整改清单。",
        "category": "engine",
        "status": "in_progress",
        "module": "批量任务",
        "highlights": [
            "聚合批量跑批中的同源版式错位与 XPath 映射缺陷",
            "一键打包带坐标截图的供应商定责清单",
        ],
        "affectedPaths": ["/batch-jobs", "backend/app/services/batch_pipeline.py"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261125-04",
        "entryDate": "2026-11-25",
        "title": "新增开发路线图与每日变更日志页",
        "summary": "在工作台主导航新增「路线图」页面（/roadmap），按日时间轴展示系统历次更改与后续迭代规划，支持在线登记、编辑与导出。",
        "category": "feature",
        "status": "done",
        "module": "工作台壳层",
        "highlights": [
            "新增 roadmap_entries 数据表与 /api/v1/roadmap-entries CRUD 接口及操作审计留痕",
            "支持按日期时间轴、状态、分类与关键字检索每日系统变更，并提供 Markdown 导出",
            "支持在界面内新增、修订、切换状态及删除开发记录",
        ],
        "affectedPaths": [
            "/roadmap",
            "src/components/RoadmapPanel.tsx",
            "backend/app/api/v1/roadmap.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261125-03",
        "entryDate": "2026-11-25",
        "title": "统一业务术语、品牌命名与设置项精简",
        "summary": "全站将「旧平台 / 新平台」统一规范为「打印服务商 / 打印平台」，品牌名定为「瑞智核芯•电子保单核验」，并精简界面冗余元素。",
        "category": "ui",
        "status": "done",
        "module": "比对工作台",
        "highlights": [
            "统一核心字段矩阵、上传区、台账与文档中的双端术语与品牌锁区间距",
            "原件画面预览标题与双屏画布合并为单块玻璃卡片，要素页去除冗余识别引擎说明",
            "设置页移除本地保单原件 TTL 清理配置分区及相关前端状态",
        ],
        "affectedPaths": [
            "src/components/ThreeWayUploadPanel.tsx",
            "src/components/RealPdfDualViewer.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261125-02",
        "entryDate": "2026-11-25",
        "title": "高通透单层光学玻璃体系与上传解析进度条",
        "summary": "重构全局玻璃拟态表面，退役嵌套双框，升级 80px 径向蒙版光学网格背景，并为双端 PDF 上传增加实时解析进度反馈。",
        "category": "ui",
        "status": "done",
        "module": "设计系统",
        "highlights": [
            "建立面板 25% / 子卡片 20% / 按钮 30% 无描边高通透玻璃层级与顶部内高光",
            "背景网格升级为 80px 多层径向蒙版，页脚移除水印并收敛主内容呼吸节奏",
            "打印服务商与打印平台 PDF 上传槽新增无描边玻璃进度条，绑定读取与逐页解析百分比",
        ],
        "affectedPaths": ["src/index.css", "DESIGN.md", "src/components/ThreeWayUploadPanel.tsx"],
        "author": "研发团队",
    },
    {
        "id": "RM-20261125-01",
        "entryDate": "2026-11-25",
        "title": "全屏壁纸登录门禁与 RESTful 资源路径改造",
        "summary": "默认入口收敛至 /login 会话门禁，采用瑞众主题全屏壁纸与居中玻璃登录卡片，并将业务视图与 API 统一为资源路径。",
        "category": "infra",
        "status": "done",
        "module": "认证与治理",
        "highlights": [
            "未登录访问业务路径自动重定向至 /login，接口返回 401 时清除会话并回退登录页",
            "登录页重构为 RUI_wallpaper 全屏壁纸 + 居中 25% 通透玻璃卡，支持统一认证与工号密码",
            "工作台路由切换为 /、/contracts、/verification-records、/analytics、/batch-jobs 等资源路径",
        ],
        "affectedPaths": [
            "src/components/LoginPage.tsx",
            "src/workbenchRoutes.ts",
            "backend/app/api/v1/auth.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261124-04",
        "entryDate": "2026-11-24",
        "title": "双轨验收看板上线与台账一键下钻",
        "summary": "新增 /analytics「验收看板」视图，分轨道核算手工上传与批量对象存储的通过率、风险等级与高频缺陷字段，并支持点击指标直达偏差清单。",
        "category": "feature",
        "status": "done",
        "module": "验收看板",
        "highlights": [
            "新增 GET /api/v1/analytics/overview，支持最新合同去重口径与近 7/30 天/全部历史切换",
            "左右 1:1 对照呈现手工上传轨道与批量对象存储轨道通过率进度条、终验引擎占比与最近动态",
            "Top 8 高频缺陷字段与每日双轨趋势支持点击一键下钻并预填偏差清单筛选条件",
        ],
        "affectedPaths": [
            "src/components/AcceptanceDashboardPanel.tsx",
            "backend/app/api/v1/analytics.py",
            "backend/app/services/analytics.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261124-03",
        "entryDate": "2026-11-24",
        "title": "误报白名单、缺陷截图固化与多轮复测对比",
        "summary": "围绕上线验收痛点落地字段/区域容差白名单、缺陷现场局部截图持久化、多轮复测演化对比及批量中断断点续跑。",
        "category": "feature",
        "status": "done",
        "module": "偏差清单",
        "highlights": [
            "新增 ignore_rules 字段与归一化坐标区域白名单，支持就地快捷豁免并折叠留痕审计",
            "自动裁剪固化缺陷局部截图至 .data/evidence，支持台账放大灯箱与带图 ZIP / 离线 HTML 导出",
            "台账新增上线质量评估概览条、同合同多轮复测对比（已复测关闭 / 仍未修复 / 本轮新增）",
            "批量任务支持旧合同本地目录 / 青云对象存储双模配置、跨批补齐配对与失败断点续跑",
        ],
        "affectedPaths": [
            "src/components/QuickExemptControl.tsx",
            "src/components/VerificationRecordsPanel.tsx",
            "backend/app/services/ignore_rules.py",
            "backend/app/services/evidence_crop.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261124-02",
        "entryDate": "2026-11-24",
        "title": "合规治理加固：操作审计日志、回收站与终验引擎标识",
        "summary": "补齐台账软删除回收站与恢复、全链路操作审计日志弹窗，并显式标注每份记录的终验引擎来源（AI 终验 / 规则降级 / 本地 OCR 预览）。",
        "category": "infra",
        "status": "done",
        "module": "认证与治理",
        "highlights": [
            "新增 audit_logs 审计表与 AuditLogsModal 查看器，记录归档、编辑、删改、导出与跑批动作",
            "台账支持软删除进入回收站与一键恢复，并对 local_ocr_preview 展示琥珀风险提示横幅",
            "引入 OperatorIdentityBar 维护复核人姓名/工号并随 X-Operator-Name 请求头上报",
        ],
        "affectedPaths": [
            "src/components/AuditLogsModal.tsx",
            "src/components/OperatorIdentityBar.tsx",
            "backend/app/api/v1/governance.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261124-01",
        "entryDate": "2026-11-24",
        "title": "值班邮件告警推送与四字体视觉基线确立",
        "summary": "实现批量失败、致命阻断与定时调度异常的 SMTP 邮件告警通道，并确立「汇文明朝体 + 思源宋体 + 思源黑体 + Inter」四字体排版体系。",
        "category": "feature",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "workbench_settings 扩展 alerts_json 配置，支持 STARTTLS、多值班收件人与测试邮件发送",
            "告警发送失败与批处理主流程隔离，避免网络异常阻断批量任务结算",
            "确立冷白纯蓝四字体规范与 StudioAnalytics 零依赖 SVG 趋势图表组件",
        ],
        "affectedPaths": [
            "backend/app/services/alert_notify.py",
            "src/components/StudioAnalytics.tsx",
            "src/components/WorkbenchSettingsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261120-01",
        "entryDate": "2026-11-20",
        "title": "批量任务全链路审计与中断自愈体系重构",
        "summary": "重构批量任务持久化链路：任务在扫描前落库，每份合同独立事务提交，新增执行事件与字段差异表，服务重启自动标识中断任务。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "新增 batch_job_events 与 batch_job_findings 表，实现任务→合同→字段三级差异溯源",
            "缺侧未配对合同保留为 SKIPPED 待补齐态，不再静默消失",
            "服务重启时自动将遗留 RUNNING 任务置为 INTERRUPTED，避免误判成功",
        ],
        "affectedPaths": [
            "backend/app/services/batch_audit.py",
            "backend/app/services/batch_runner.py",
            "src/components/BatchJobsPanel.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261119-01",
        "entryDate": "2026-11-19",
        "title": "PDF 深度比对引擎 Phases 3–5 交付",
        "summary": "补齐矢量图元与嵌入图片比对、ECC 配准视觉热力图、扫描页 OCR 与二维码解码能力，并建立标注语料库精确率/召回率评测。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "实现 graphics.py 矢量绘图与图片几何特征提取和差异比对",
            "实现 visual.py 渲染配准、SSIM 前后指标计算与差异热力图接口",
            "实现 ocr_qr.py 无矢量文字页 OCR 补充与二维码内容解码，建立语料库自动化回归测试",
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/graphics.py",
            "backend/app/services/pdf_compare/visual.py",
            "backend/app/services/pdf_compare/ocr_qr.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261117-01",
        "entryDate": "2026-11-17",
        "title": "青云对象存储批量验证流水线与 MySQL 持久化支持",
        "summary": "新增服务端青云对象存储批量拉取、并发比对与定时调度能力，支持 SQLite 本地与 MySQL 生产双模式平滑切换。",
        "category": "infra",
        "status": "done",
        "module": "批量任务",
        "highlights": [
            "建立 batch_jobs / batch_job_items 任务表与 incoming/processing/done/failed 对象生命周期",
            "集成 APScheduler 每日定时跑批与进程内并发控制",
            "支持通过 DATABASE_URL 切换生产 MySQL（PyMySQL）持久化",
        ],
        "affectedPaths": [
            "backend/app/services/s3_client.py",
            "backend/app/services/batch_scheduler.py",
            "backend/app/api/v1/batch.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261116-01",
        "entryDate": "2026-11-16",
        "title": "初始化电子保单核验工作台与核心数据表",
        "summary": "完成 FastAPI + React/Vite 全栈骨架、Alembic 初始迁移（验证记录与认证会话表）及双版本 PDF 浏览器预览与核心字段比对原型。",
        "category": "feature",
        "status": "done",
        "module": "比对工作台",
        "highlights": [
            "创建 verification_records、users、sessions 初始数据库表结构与迁移脚本",
            "落地浏览器端 PDF 双屏渲染、核心字段抽取对账矩阵与验证台账归档能力",
        ],
        "affectedPaths": [
            "backend/alembic/versions/20261116_0001_verification_records.py",
            "backend/alembic/versions/20261116_0002_users_and_sessions.py",
            "src/App.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261205-05",
        "entryDate": "2026-12-05",
        "title": "百页重型扫描保单多进程 OCR 加速与国密签章密码学校验演进",
        "summary": "围绕结项封板沉淀的两项长期演进方向，规划百页级跨版本扫描件的多进程并行 OCR 加速及合规国密 SM2/SM3 证书链验签能力。",
        "category": "engine",
        "status": "planned",
        "module": "PDF 引擎",
        "highlights": [
            "针对 120 页级跨版本全扫描电子保单，在独立进程并行提取基础上推进多进程扫描识别加速，稳定控制百页耗时在批处理上限以内",
            "在现有国密 OID 识别、字节范围边界与签后增量防篡改校验基础上，按需接入合规国密密码学模块完成 SM2/SM3 签名数学验签"
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/objects.py",
            "backend/app/services/pdf_compare/ocr_qr.py"
        ],
        "author": "研发团队"
    },
    {
        "id": "RM-20261202-01",
        "entryDate": "2026-12-02",
        "title": "双 PDF 比对引擎可靠性系统升级正式封板验收",
        "summary": "完成五大核心可靠性专项改造与两轮封板验证，54 页跨版本真实保单比对提速 2.22 倍、节省约 3 GB 内存，开发与验证集页面及四态裁定双达 100%，盲测实现零安全违规。",
        "category": "engine",
        "status": "done",
        "module": "PDF 引擎",
        "highlights": [
            "全局页面对齐与双通道安全配准：构建五维页面特征与全局动态规划匹配，并行输出原图位移与配准内容双通道并通过正逆仿射回映坐标",
            "不可变证据账本与安全融合：废除无序表格洗白和大框误屏蔽，保护表格内部彩色印章并彻底清零平移动态碎片误报",
            "零渲染 PDF 对象与国密签章全检：覆盖表单、链接、附件、批注、图层、元数据及国密电子签章签后增量防篡改校验，同步拆解检测、对齐与覆盖独立三维评分与保守兜底裁定"
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare/engine.py",
            "backend/app/services/pdf_compare/evidence.py",
            "backend/app/services/pdf_compare/objects.py",
            "backend/app/services/pdf_compare/match.py",
            "backend/app/services/pdf_compare/visual.py"
        ],
        "author": "研发团队"
    },
    {
        "id": "RM-20261201-02",
        "entryDate": "2026-12-01",
        "title": "建设标准化评测语料体系与系统技术架构演进文档",
        "summary": "建立涵盖 43 对对照、对抗与真实保单样本的标准化基线评测体系并严格隔离盲测集，同步沉淀系统当前技术架构与分阶段演进路线图。",
        "category": "infra",
        "status": "done",
        "module": "评测与架构",
        "highlights": [
            "构建开发、验证与盲测三层隔离语料规范与自动化评估脚本，支持逐项指标回归、盲测防泄漏扫描及性能内存水位跟踪",
            "系统梳理前后端分层架构、关键技术决策、现有技术债清单及后续演进优先级，形成可追溯的项目架构基准文档"
        ],
        "affectedPaths": [
            "ARCHITECTURE.md",
            "ROADMAP.md",
            "backend/tests/ground_truth/SPECIFICATION.md"
        ],
        "author": "研发团队"
    },
    {
        "id": "RM-20261201-01",
        "entryDate": "2026-12-01",
        "title": "修复同步比对阻塞登录写锁并收口画布与页码交互",
        "summary": "解决长文档同步比对期间长时间占用数据库写锁导致登录请求超时的问题，并进一步收口顶栏标题比例、整页 100% 缩放与页缘滚轮翻页体验。",
        "category": "fix",
        "status": "done",
        "module": "对比验证",
        "highlights": [
            "比对任务落库创建运行记录后立即提交释放写锁，长耗时识别完成后再短事务回写结果，保障并发登录与页面切换瞬时响应",
            "将画布 100% 统一定义为视口整页适配，支持页内无溢出时滚轮自动翻页及闭合态克制的自定义页码下拉选择器"
        ],
        "affectedPaths": [
            "backend/app/services/pdf_compare_store.py",
            "src/components/RealPdfDualViewer.tsx",
            "src/App.tsx"
        ],
        "author": "研发团队"
    },
    {
        "id": "RM-20261130-01",
        "entryDate": "2026-11-30",
        "title": "对比验证页升级为三栏语义对比工作台",
        "summary": "将对比验证主界面重构为「左基准文档 | 中候选文档 | 右差异清单」三栏协同工作台，优化上传双态自适应并修复画布并发渲染冲突。",
        "category": "ui",
        "status": "done",
        "module": "对比验证",
        "highlights": [
            "三栏协同支持双屏并排与热力叠加模式、独立同步缩放与滚动开关，以及差异高亮定位框与右侧差异卡片双向脉冲联动",
            "支持在差异清单行内直接执行快捷白名单豁免，并串行化画布渲染队列彻底解决快速翻页缩放时的并发渲染冲突异常"
        ],
        "affectedPaths": [
            "src/components/RealPdfDualViewer.tsx",
            "src/components/ThreeWayUploadPanel.tsx",
            "src/App.tsx"
        ],
        "author": "研发团队"
    },
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_entry_id(entry_date: str) -> str:
    compact = entry_date.replace("-", "")
    return f"RM-{compact}-{secrets.token_hex(2).upper()}"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _load_str_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def _parse_str_list(value: object, *, max_items: int = 20, max_len: int = 300) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [line.strip() for line in value.splitlines() if line.strip()]
    elif isinstance(value, list):
        items = [str(x).strip() for x in value if str(x).strip()]
    else:
        raise ApiError(400, "validation_error", "列表字段格式无效")
    return [item[:max_len] for item in items[:max_items]]


def _validate_date(value: object) -> str:
    raw = str(value or "").strip()
    if not _DATE_RE.match(raw):
        raise ApiError(400, "validation_error", "变更日期格式必须为 YYYY-MM-DD")
    try:
        datetime.strptime(raw, "%Y-%m-%d")
    except ValueError as exc:
        raise ApiError(400, "validation_error", "变更日期不是有效日历日期") from exc
    return raw


def to_api(row: RoadmapEntryRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "entryDate": row.entry_date,
        "title": row.title,
        "summary": row.summary or "",
        "category": row.category,
        "status": row.status,
        "module": row.module or "比对工作台",
        "highlights": _load_str_list(row.highlights_json),
        "affectedPaths": _load_str_list(row.affected_paths_json),
        "author": row.author or "研发团队",
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }


_SUPERSEDED_SEED_TITLES: dict[str, str] = {
    "RM-20261207-02": "五大架构体检短板全链路补漏：Fail-Closed 收口、国密 SM2/SM3 验签与进程级隔离",
}


def ensure_seed_roadmap_entries(session: Session) -> int:
    changed = False
    for old_id, old_title in _SUPERSEDED_SEED_TITLES.items():
        stale_row = session.get(RoadmapEntryRow, old_id)
        if stale_row is not None and stale_row.title == old_title:
            session.delete(stale_row)
            changed = True
    if changed:
        session.flush()
    existing_ids = set(session.scalars(select(RoadmapEntryRow.id)).all())
    now = _now()
    inserted = 0
    from app.services.roadmap_seed_20261224 import SEED_ROADMAP_ENTRIES_20261224
    from app.services.roadmap_seed_20261225 import SEED_ROADMAP_ENTRIES_20261225
    from app.services.roadmap_seed_20261226 import SEED_ROADMAP_ENTRIES_20261226
    from app.services.roadmap_seed_20261231 import SEED_ROADMAP_ENTRIES_20261231

    for idx, item in enumerate([*SEED_ROADMAP_ENTRIES_20261231, *SEED_ROADMAP_ENTRIES_20261226, *SEED_ROADMAP_ENTRIES_20261225, *SEED_ROADMAP_ENTRIES_20261224, *SEED_ROADMAP_ENTRIES]):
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


def list_roadmap_entries(
    session: Session,
    *,
    status: str | None = None,
    category: str | None = None,
    module: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    ensure_seed_roadmap_entries(session)
    stmt = select(RoadmapEntryRow)
    if status and status.strip() and status.strip().upper() != "ALL":
        st = status.strip().lower()
        if st not in ROADMAP_STATUSES:
            raise ApiError(400, "validation_error", "无效的变更状态筛选")
        stmt = stmt.where(RoadmapEntryRow.status == st)
    if category and category.strip() and category.strip().upper() != "ALL":
        cat = category.strip().lower()
        if cat not in ROADMAP_CATEGORIES:
            raise ApiError(400, "validation_error", "无效的变更分类筛选")
        stmt = stmt.where(RoadmapEntryRow.category == cat)
    if module and module.strip() and module.strip().upper() != "ALL":
        stmt = stmt.where(RoadmapEntryRow.module == module.strip())

    rows = list(
        session.scalars(
            stmt.order_by(RoadmapEntryRow.entry_date.desc(), RoadmapEntryRow.created_at.desc())
        ).all()
    )
    items = [to_api(row) for row in rows]
    if query and query.strip():
        needle = query.strip().lower()
        items = [
            it
            for it in items
            if needle in it["title"].lower()
            or needle in it["summary"].lower()
            or needle in it["module"].lower()
            or needle in it["entryDate"].lower()
            or needle in it["author"].lower()
            or any(needle in h.lower() for h in it["highlights"])
            or any(needle in p.lower() for p in it["affectedPaths"])
        ]
    return items


def create_roadmap_entry(
    session: Session,
    payload: object,
    *,
    author: str,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ApiError(400, "validation_error", "请求体必须为 JSON 对象")
    entry_date = _validate_date(payload.get("entryDate"))
    title = str(payload.get("title") or "").strip()[:200]
    if not title:
        raise ApiError(400, "validation_error", "请填写变更标题")
    summary = str(payload.get("summary") or "").strip()[:2000]
    category = str(payload.get("category") or "feature").strip().lower()
    if category not in ROADMAP_CATEGORIES:
        raise ApiError(400, "validation_error", "变更分类无效")
    status = str(payload.get("status") or "done").strip().lower()
    if status not in ROADMAP_STATUSES:
        raise ApiError(400, "validation_error", "变更状态无效")
    module = str(payload.get("module") or "比对工作台").strip()[:120] or "比对工作台"
    highlights = _parse_str_list(payload.get("highlights"), max_items=15, max_len=300)
    affected_paths = _parse_str_list(payload.get("affectedPaths"), max_items=15, max_len=200)
    resolved_author = str(payload.get("author") or author or "研发团队").strip()[:200] or "研发团队"

    now = _now()
    row = RoadmapEntryRow(
        id=_new_entry_id(entry_date),
        entry_date=entry_date,
        title=title,
        summary=summary,
        category=category,
        status=status,
        module=module,
        highlights_json=json.dumps(highlights, ensure_ascii=False),
        affected_paths_json=json.dumps(affected_paths, ensure_ascii=False),
        author=resolved_author,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return to_api(row)


def update_roadmap_entry(
    session: Session,
    entry_id: str,
    payload: object,
) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        raise ApiError(400, "validation_error", "请求体必须为 JSON 对象")
    row = session.get(RoadmapEntryRow, entry_id)
    if row is None:
        return None
    if "entryDate" in payload:
        row.entry_date = _validate_date(payload.get("entryDate"))
    if "title" in payload:
        title = str(payload.get("title") or "").strip()[:200]
        if not title:
            raise ApiError(400, "validation_error", "变更标题不能为空")
        row.title = title
    if "summary" in payload:
        row.summary = str(payload.get("summary") or "").strip()[:2000]
    if "category" in payload:
        category = str(payload.get("category") or "").strip().lower()
        if category not in ROADMAP_CATEGORIES:
            raise ApiError(400, "validation_error", "变更分类无效")
        row.category = category
    if "status" in payload:
        status = str(payload.get("status") or "").strip().lower()
        if status not in ROADMAP_STATUSES:
            raise ApiError(400, "validation_error", "变更状态无效")
        row.status = status
    if "module" in payload:
        row.module = str(payload.get("module") or "").strip()[:120] or "比对工作台"
    if "highlights" in payload:
        highlights = _parse_str_list(payload.get("highlights"), max_items=15, max_len=300)
        row.highlights_json = json.dumps(highlights, ensure_ascii=False)
    if "affectedPaths" in payload:
        paths = _parse_str_list(payload.get("affectedPaths"), max_items=15, max_len=200)
        row.affected_paths_json = json.dumps(paths, ensure_ascii=False)
    if "author" in payload:
        author = str(payload.get("author") or "").strip()[:200]
        if author:
            row.author = author

    row.updated_at = _now()
    session.flush()
    return to_api(row)


def delete_roadmap_entry(session: Session, entry_id: str) -> dict[str, Any] | None:
    row = session.get(RoadmapEntryRow, entry_id)
    if row is None:
        return None
    snapshot = to_api(row)
    session.delete(row)
    session.flush()
    return snapshot
