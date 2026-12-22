from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.roadmap import RoadmapEntryRow

SEED_ROADMAP_ENTRIES_20261222: list[dict[str, Any]] = [
    {
        "id": "RM-20261222-08",
        "entryDate": "2026-12-22",
        "title": "调度列宽双层防御、SMTP 推送诊断优化、单管理员约束与企业临时邮箱推送",
        "summary": "根治离线升级后因 schedule_time 列宽不足触发的「报告中心」503 错误，加固 SMTP 主机清洗与 DNS 错误可诊断提示，落地严格单管理员策略与仅限管理员使用的 @ruiinsurance.com 临时企业邮箱推送，并完成全量回归与离线部署包重签发。",
        "category": "fix",
        "status": "done",
        "module": "报告推送 / 数据库契约 / 权限与部署",
        "highlights": [
            "启动校验新增 MySQL workbench_settings.schedule_time 列长度 >= 64 检查，同时在 ensure_settings() 自动升级路径引入 SAVEPOINT 防御性回滚，避免遗漏 v3 扩列时击穿「报告中心」与「工作台设置」",
            "新增 SMTP 主机名自动清洗（剥离空格、误填协议头、尾部路径与端口后缀）并优化 DNS 解析失败中文提示（直接显示失败的 host:port 与排查指引），同时补齐 STARTTLS 与离线迁移排障手册",
            "对比报告推送新增「临时企业邮箱」能力：仅限管理员可用，严格限定 @ruiinsurance.com 企业域名（其他域名/子域/伪造后缀一律拒绝并返回 400），自动与账号邮箱去重并落盘推送记录与操作审计",
            "实施严格单管理员护栏（系统仅允许存在一名启用管理员，生产环境由配置指定为 linbowen，禁止新增或提权第二名管理员），用户管理角色下拉同步锁定",
            "同步更新 DEVLOG.md、ENGINEERING_KNOWLEDGE.md（新增 EK-DB-06）、AGENTS.md、PRODUCT.md、离线部署手册并完成 Linux 全量与增量离线包重签发",
        ],
        "affectedPaths": [
            "backend/app/services/schema_migrate.py",
            "backend/app/services/workbench_settings.py",
            "backend/app/services/alert_notify.py",
            "backend/app/services/report_push.py",
            "backend/app/api/v1/report_push.py",
            "backend/app/services/auth.py",
            "src/components/ReportPushModal.tsx",
            "src/components/UsersManagementPanel.tsx",
            "docs/DEPLOY_OFFLINE_LINUX.md",
            "ENGINEERING_KNOWLEDGE.md",
            "DEVLOG.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-07",
        "entryDate": "2026-12-22",
        "title": "全系统测试契约一致性审计、安全漏洞修复与发布质量门禁",
        "summary": "全面修复启动阻断依赖、移除硬编码管理员提权分支、对齐 4 角色路由级权限与报告推送最小权限、补齐多格式解压/别名炸弹防御，并建立动态接口契约校验与离线构建强制全量回归门禁。",
        "category": "fix",
        "status": "done",
        "module": "质量治理 / 安全加固",
        "highlights": [
            "补齐报告推送接口缺失的依赖导入，修复后端服务启动阻断；拦截更新账号时将绑定邮箱清空的异常请求",
            "彻底移除硬编码账号提权与覆盖逻辑，改为基于配置与启用管理员数量的可审计保护机制，并对齐审计员与复核员的实际访问权限，防止只读用户查看推送收件人邮箱列表",
            "加固多格式 YAML 别名炸弹与 PNG 压缩流解压炸弹拦截，修复产品说明书低风险说明性差异误判为异常的问题",
            "同步全部 109 条后端接口契约快照并改为动态路由覆盖校验；正式离线打包前默认强制执行前后端自动化质量门禁（本轮前端 113 项与后端 564 项全部通过）",
        ],
        "affectedPaths": [
            "backend/app/api/deps.py",
            "backend/app/api/v1/auth.py",
            "backend/app/api/v1/governance.py",
            "backend/app/api/v1/records.py",
            "backend/app/services/auth.py",
            "backend/app/services/rbac_policy.py",
            "backend/app/services/compare_engines/yaml_engine.py",
            "backend/app/services/compare_engines/image_engine.py",
            "backend/app/services/pdf_compare/engine.py",
            "backend/tests/snapshots/openapi_v1_contract.json",
            "scripts/build_civs_offline_packages.py",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-06",
        "entryDate": "2026-12-22",
        "title": "离线部署包全面复核：迁移脚本补齐、增量升级与回滚加固",
        "summary": "全面复核 Linux 离线全量包与增量升级包，补齐最新数据库迁移脚本与版本清单，加固自升级防误删与版本回滚机制，修正首装手册与默认配置模板，并完成升级与回滚沙箱演练。",
        "category": "infra",
        "status": "done",
        "module": "离线部署 / 运维保障",
        "highlights": [
            "离线打包清单补齐最新用户权限、邮箱绑定及报告推送增量迁移脚本，缺失时自动中止构建",
            "首装建库脚本补齐版本元数据初始化，增量迁移脚本新增条件式版本标记同步且不覆盖高版本",
            "增量升级脚本新增同目录防误删守卫并同步更新版本清单与手册，回滚脚本同步恢复旧版清单与文档并保护现场配置及数据",
            "统一环境变量模板中的默认每日两次调度与管理员邮箱配置，修正部署手册首装指引并完成沙箱实测",
        ],
        "affectedPaths": [
            "scripts/build_civs_offline_packages.py",
            "deploy/offline-install.sh",
            "deploy/offline-upgrade.sh",
            "deploy/offline-rollback.sh",
            "docs/mysql-schema.sql",
            "docs/mysql-migration-v2.1-users-org-rbac.sql",
            "docs/mysql-migration-v2.2-users-email-report-push.sql",
            "docs/mysql-migration-v3.sql",
            "docs/DEPLOY_OFFLINE_LINUX.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-05",
        "entryDate": "2026-12-22",
        "title": "对比报告可选择推送：支持按报告、按角色或指定人员邮件推送与审计追踪",
        "summary": "新增对比报告可选择推送能力，复核员与管理员可在「验收台账」和「批量任务报告」中自由勾选要推送的对比报告，并按角色或指定人员发送至对应账号的绑定邮箱，系统自动按邮箱去重并记录完整推送历史与操作审计。",
        "category": "feature",
        "status": "done",
        "module": "报告推送 / 验收台账 / 批量任务",
        "highlights": [
            "新增对比报告推送记录数据表及后端推送服务，支持单份核验台账报告（HTML / Markdown / 摘要正文）与批量任务报告（JSON 源报告 / 摘要正文）按需推送",
            "支持按角色（管理员 / 复核员 / 审计员 / 只读用户）与按指定人员叠加选择，自动解析启用账号的绑定邮箱并去重预览，复用既有 SMTP 与发件箱投递链路并写入操作审计",
            "新增通用推送弹窗组件并接入「验收台账」与「批量任务报告」，支持按需勾选报告、实时预览去重后的实际收件人清单、自定义邮件主题/附言及查看推送历史",
        ],
        "affectedPaths": [
            "backend/app/models/reliability.py",
            "backend/app/services/report_push.py",
            "backend/app/api/v1/report_push.py",
            "backend/app/api/v1/router.py",
            "backend/app/services/rbac_policy.py",
            "backend/alembic/versions/20261222_0011_users_email_and_report_push.py",
            "docs/mysql-migration-v2.2-users-email-report-push.sql",
            "src/components/ReportPushModal.tsx",
            "src/components/VerificationRecordsPanel.tsx",
            "src/components/BatchLedgerReportsSection.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-04",
        "entryDate": "2026-12-22",
        "title": "账号强制绑定唯一邮箱，支持账号或邮箱登录并默认绑定管理员邮箱",
        "summary": "系统账号体系升级为强制绑定唯一企业邮箱，默认将总公司管理员 linbowen 绑定至 linbowen@ruiinsurance.com；登录入口同时支持使用账号或绑定邮箱认证，用户管理与右上角账号状态卡同步展示并校验邮箱。",
        "category": "feature",
        "status": "done",
        "module": "认证与安全 / 用户管理",
        "highlights": [
            "系统账号表新增必填且唯一的绑定邮箱字段及唯一索引，提供幂等增量迁移脚本自动回填管理员与存量账号邮箱",
            "登录认证同时支持输入账号或绑定邮箱登录；创建与编辑账号时强制校验邮箱格式及全局唯一性",
            "用户与权限管理页新增绑定邮箱录入、搜索与编辑列，右上角账号菜单同步展示当前登录账号的绑定邮箱",
        ],
        "affectedPaths": [
            "backend/app/models/identity.py",
            "backend/app/services/auth.py",
            "backend/app/api/v1/auth.py",
            "backend/app/core/config.py",
            "backend/app/services/schema_migrate.py",
            "backend/alembic/versions/20261222_0011_users_email_and_report_push.py",
            "docs/mysql-schema.sql",
            "src/components/UsersManagementPanel.tsx",
            "src/components/OperatorIdentityBar.tsx",
            "src/utils/api.ts",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-03",
        "entryDate": "2026-12-22",
        "title": "全系统「工号」统一更名为「账号」",
        "summary": "将登录页、右上角账号状态栏、用户管理、验收台账、后端认证报错文案、数据库表列注释及术语规范中的「工号」统一调整为「账号」，同时保持电子保单业务字段（如网点销售人员工号）不受影响。",
        "category": "ui",
        "status": "done",
        "module": "认证与术语统一",
        "highlights": [
            "登录页输入框标签、占位符、校验与错误提示全面改为「账号」，前端本地身份缓存平滑兼容历史字段",
            "右上角账号状态菜单移除硬编码工号映射，统一展示账号、所属单位与角色标识",
            "同步更新后端登录/创建校验文案、数据库账号表注释、术语文档与产品说明",
        ],
        "affectedPaths": [
            "src/components/LoginPage.tsx",
            "src/components/OperatorIdentityBar.tsx",
            "src/components/UsersManagementPanel.tsx",
            "src/components/VerificationRecordsPanel.tsx",
            "src/utils/api.ts",
            "backend/app/api/v1/auth.py",
            "backend/app/services/auth.py",
            "docs/mysql-schema.sql",
            "docs/NAMING_AND_TERMINOLOGY.md",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-02",
        "entryDate": "2026-12-22",
        "title": "升级 4 角色 RBAC 权限体系、新增所属单位（总公司/分公司）与「用户与权限」控制台",
        "summary": "将权限模型升级为 4 角色 RBAC（Admin / Reviewer / Auditor / Viewer）+ 最小权限 Service Account，为每个账号新增所属单位（总公司 / 分公司）与启用状态字段，初始化总公司管理员 linbowen，并上线「用户与权限」管理控制台。",
        "category": "infra",
        "status": "done",
        "module": "权限治理 / 系统管理",
        "highlights": [
            "新增独立正交只读角色「审计员（Auditor）」，可查阅操作审计、系统状态与 AI 调用追踪，但不具备业务写操作或系统配置权限",
            "账号数据表新增所属单位（默认总公司，带索引）与启用状态，提供增量迁移脚本并保护系统至少保留一名启用管理员",
            "上线「用户与权限」管理控制台，支持按单位/关键词筛选、新建与编辑账号、启停与强制下线以及 Service Account 最小权限凭证签发与吊销",
        ],
        "affectedPaths": [
            "backend/app/models/identity.py",
            "backend/app/services/auth.py",
            "backend/app/services/rbac_policy.py",
            "backend/app/api/v1/auth.py",
            "backend/alembic/versions/20261222_0010_users_org_and_rbac_v2.py",
            "docs/mysql-migration-v2.1-users-org-rbac.sql",
            "src/components/UsersManagementPanel.tsx",
            "src/utils/navPolicy.ts",
            "src/config/navigationRegistry.ts",
            "src/App.tsx",
        ],
        "author": "研发团队",
    },
    {
        "id": "RM-20261222-01",
        "entryDate": "2026-12-22",
        "title": "登录页 4K WebGL2 画质全面升级、导航精简与侧边栏交互清理",
        "summary": "将登录页动态山水与液态玻璃折射管线升级至 4K 原生 WebGL2（含三线性 Mipmap、各向异性过滤、60fps/30fps 整数帧步进与 IGN 抖动去色带），同步清理「实施指南」「关于系统」冗余页面及侧边栏展开/收起按钮悬停快捷键提示。",
        "category": "ui",
        "status": "done",
        "module": "登录体验 / 导航交互",
        "highlights": [
            "登录页画布原生分辨率由 1024×576 提升至 3840×2160（4K UHD），优先加载 4K 壁纸、羽化分区遮罩与品牌保护遮罩，飞鹤精灵图集同步升级至 4096×448",
            "WebGL2 启用三线性 Mipmap 与最高 8x 各向异性过滤，片元着色器引入 5 层 FBM、4K 细微水纹与 IGN 抖动消除 8-bit 天空色带，帧率治理收敛为 60fps/30fps 整数步进",
            "移除「实施指南」与「关于系统」两个页面，精简帮助中心为纯「使用指南」；移除侧边栏展开/收起按钮悬停时的快捷键提示气泡与原生 title 提示",
        ],
        "affectedPaths": [
            "src/components/login/LandscapeLiquidGlassRenderer.ts",
            "src/components/login/sceneMath.ts",
            "src/components/login/craneSprites.ts",
            "src/components/login/LoginSceneCanvas.tsx",
            "src/components/SidebarNav.tsx",
            "src/components/HelpCenterPanel.tsx",
            "src/components/DirectoryPrimitives.tsx",
            "src/workbenchRoutes.ts",
        ],
        "author": "研发团队",
    },
]


def ensure_seed_roadmap_entries_20261222(session: Session) -> int:
    """Idempotently seed 2026-12-22 roadmap entries into roadmap_entries table."""
    existing_ids = set(session.scalars(select(RoadmapEntryRow.id)).all())
    now = datetime.now(timezone.utc)
    inserted = 0
    for idx, item in enumerate(SEED_ROADMAP_ENTRIES_20261222):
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
