# CIVS 系统技术架构规范（修订草案）

> **文档状态**：`[目标设计草案 / 修订建议稿]` — 本文件为根目录 `ARCHITECTURE.md` 的修订草案，**尚未正式替换现行 `/ARCHITECTURE.md`**。评审通过后将作为本仓库唯一架构权威文档，同时归档旧版 `docs/architecture.md`。
> **当前代码基线事实**：截至 `2026-12-14`，仓库已落地 `engine-v3.1-recovery-rc1`（`backend/app/services/pdf_compare/` 共 33 模块 28,541 LOC、`doc_policies/` 7 模块 2,833 LOC、19 张 ORM 表、7 个 Alembic 迁移、RBAC+Cookie+CSRF+4层上传限流、无 Docker Linux 离线全量/增量打包体系）。下文区分 `[现已落地]` 与 `[目标演进]`。

---

## 1. 总体架构模式

平台采用 **“统一对比平台 + 多专业对比引擎 + 可插拔格式适配器 + 行业业务验证插件 + 专业结果查看器”** 五段式架构：

```text
React 19 + TS (左侧折叠导航 + 五区工作台 + 6类查看器插件)
                     │ REST JSON (Cookie + CSRF / ServiceAccount Bearer)
FastAPI + ASGI (StreamingUploadLimitMiddleware + RbacCsrfMiddleware)
   ├── /api/v1/compare/*       [目标演进] 统一多格式对比/能力/复核/导出入口
   └── /api/v1/pdf-compare/*   [现已落地，永久兼容] 委托至统一核心；batch/records/governance 全量保留
                     │
Platform Core (FormatSniffer + EngineRegistry + Two-Tier Orchestrator + Fail-Closed Verdict)
   ├── CompareEnginePlugin:
   │    ├── pdf_v31            [现已落地封装] 完整保护 pdf_compare 五层引擎 (33模块)
   │    ├── image_v1           [目标演进] 复用 OpenCV/SSIM/ORB+ECC/DeltaE/RapidOCR
   │    ├── text_v1            [目标演进] 编码检测 + Patience/Myers + 行内词/数字对齐
   │    ├── markdown_v1        [目标演进] markdown-it-py AST + nh3 安全离线渲染
   │    ├── code_v1            [目标演进] Token + tree-sitter(5语言) + ast + sqlglot
   │    └── structured_v1      [目标演进] JSON / defusedxml+lxml XML / ruamel YAML / CSV
   └── DomainVerificationPlugin:
        ├── policy_contract    [现已落地] 电子保单核心字段与附约表核验
        ├── product_manual     [现已落地] 产品说明书条款/费率/续表核验
        └── generic_doc        [现已落地] 通用文档策略
                     │
Infrastructure Core [现已落地复用]:
   execution_governance + win_job_governance │ MySQL/SQLite (Alembic) │ DistributedLock
   NotificationOutbox │ AuditLogs │ LegalHolds │ FileCleanup │ AiObservabilityStore
```

---

## 2. 强制五层单向依赖不变量

所有对比引擎（既有 `pdf_v31` 及全部新增格式引擎）均须遵守单向分层，严禁跨层逆向引用：
1. **L5 Runtime**：进程/内存/超时隔离、文件魔数与安全预检、编码探测、并发与租约控制；
2. **L4 Native Detection**：格式原生解析与原始差异检测（PDF 严禁开启 PyMuPDF 隐藏 ONNX 布局 `use_layout=False`，`pypdfium2` 严守 `_PDFIUM_LOCK`；XML 严禁外部实体/DTD；YAML 严禁 `UnsafeLoader`）；
3. **L3 Normalized / Structural IR**：逻辑文档流、表格矩阵、AST 符号树、规范化 JSON/XML/CSV 结构树；
4. **L2 Deterministic Verdict & Coverage**：不可变 `DetectionEvidence`、确定性根因融合（禁止静默删除证据）、通道级 `UnifiedCoverageLedger` 与 Fail-Closed 权威判定（`FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS`）；
5. **L1 Presentation & Read-Only AI**：面向前端的 `UnifiedDiffCard`、锚点高亮、人工复核状态展示与受严格护栏约束的只读 AI 解释（Matrix-Only / 非关键降噪）。

---

## 3. 统一协议与数据模型设计

- **统一协议版本**：`unified-diff-protocol-v1.0`（向下兼容 PDF `diff-event-ir-v1.0` 与 `coverage-contract-v3.1`）。
- **四层表达**：`DetectionEvidence`（分页只读）→ `AtomicDifference`（兼容 `diffs[]`）→ `DifferenceEvent` → `DiffCard`（含 5 级 `noiseTier` 与多态 `UnifiedAnchor`：`pdf_bbox | image_bbox | text_range | markdown_node | code_symbol | structured_path`）。
- **数据库演进原则**：
  - 既有 **19 张表**（含认证、批次、验收台账、分布锁、Outbox、AI 观测、法律保留、文件清理审计）**零破坏保留**；
  - 新增 `compare_tasks`、`compare_artifacts`、`compare_diff_reviews` 三张核心表；`verification_records` 仅做向前兼容的可空列增量扩展；
  - 所有表变更必须通过 `backend/alembic/versions/` 显式迁移管理（`database_auto_migrate=False`）。

---

## 4. 两级执行隔离与安全治理

- **重型隔离池 (`HEAVY_ISOLATED_SUBPROCESS`)**：承载 PDF、大图/OCR 图片、超大结构化文件（>10MB）；沿用 `spawn` 独立子进程 + 温进程复用 + Win32 Job / Linux 内存上限 + RSS 2048MB 回收 + 超时强杀。
- **轻量工作池 (`LIGHT_WORKER`)**：承载普通文本、Markdown、代码与中小结构化数据；常驻低内存独立进程池，受单任务 30–60s 超时与任务数轮换保护，不挤占 PDF 重型槽位。
- **纵深安全边界**：默认拒绝型 `RbacCsrfMiddleware`（Cookie+CSRF / ServiceAccount）、4 层流式上传限流、AES-256-GCM 凭据加密、SSRF 域名白名单、XXE/YAML 炸弹/图解压炸弹/Markdown XSS 与外链阻断、CSV 导出公式转义。

---

## 5. 前端技术架构 `[目标演进]`

- **技术栈**：React 19 + TypeScript + Vite 8 + Tailwind CSS 4 + `react-router`（路由级懒加载）+ `zustand`（分域轻量状态）+ `@tanstack/react-virtual`（大文件/大表虚拟滚动）。
- **查看器插件机制 (`ViewerRegistry`)**：6 类专业查看器按路由独立分包懒加载，统一实现 `CompareViewerProps`（接收 `UnifiedCompareResult` + `activeAnchor` + `onSelectCard`），与五区工作台壳体解耦。
- **离线约束**：前端构建产物 `dist/` 零外部 CDN，PDF.js / Tesseract / 语法高亮语言包全部本地静态自托管。
