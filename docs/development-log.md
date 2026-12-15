# IntelliDiff（瑞智核芯 • 智核比对）开发与审计日志（Development Log）

> **日志规范**：本文件仅客观记录**已实际完成**的代码变更、审计核验、架构设计交付、测试结果与文档治理动作；严禁将未评审或未实施的规划目标写作已完成事项。
> **Git 追踪状态**：已在 Phase 0 调整 `.gitignore` 放行 `docs/development-log.md`（保留对根目录临时 `development-log.md` 的忽略），确保本开发与审计日志可纳入版本控制。

---

## 2026-12-15 — IntelliDiff 全系统品牌更名与项目重命名

### 一、统一品牌命名规范

- **中文全称**：瑞智核芯 • 智核比对（品牌前缀：`瑞智核芯`；中文简称：`智核比对`）
- **英文全称**：IntelliDiff（英文简称：`IDiff`；英文品牌全称：`RZCore · IntelliDiff`）
- **本地目录与远程仓库**：本地目录由 `D:\Print-Platform` 迁至 `D:\IntelliDiff`，GitHub 远程仓库重命名为 `IneffableGS/IntelliDiff`（完整保留分支、提交历史与远程关联）。

### 二、改造范围与兼容保护

1. **前端与用户可见文案**：统一更新 `index.html`、`metadata.json`、`package.json`、登录页 `LoginPage.tsx`、左侧导航与移动抽屉 `SidebarNav.tsx`、页脚 `DirectoryPrimitives.tsx`、多格式工作台示例 `MultiFormatWorkbench.tsx`、差异报告导出 `UnifiedDiffInspector.tsx`（导出文件前缀 `intellidiff-`）及引擎展示名 `unifiedCompare.ts`，在 `u1DesignGovernance.test.ts` 新增品牌命名规范守卫单测，并清理前端「更新日志」（`RoadmapPanel.tsx` / `RoadmapFileTree.tsx` / `roadmapSeed.ts`）中无工作内容的空日期占位，仅展示有实际工作内容的日期。
2. **后端展示、通知与导出**：统一更新 `main.py` FastAPI 文档标题、`pdf_engine.py` 引擎展示名称、`alert_notify.py` 邮件标题前缀 `[IntelliDiff]` 与系统署名、`report_export.py` HTML 导出报告标题、`prompts/scenes/` 场景提示词、`docs/ai-base-scene-prompts.md` 及 `backend/pyproject.toml` 服务描述，同步更新 `test_alert_email.py` 断言，并修复工作区错名文件 `backend/app/models/compare (1).py` → `compare.py`。
3. **工程脚本与 Linux 离线部署（统一至 `/idiff` 与 `idiff`）**：更新 `start.bat`、`start.ps1`、`start.sh`、`scripts/doctor.py`、`deploy/offline-*.sh`、`deploy/service-port.py`、`deploy/install-oracle-thick.py`、`.env.example`、`deploy/env.example`，新增标准单元 `deploy/idiff.service`（服务名 `idiff.service`、默认部署目录 `/idiff`、PID 文件 `idiff.pid`）与主打包入口 `scripts/build_idiff_offline_packages.py`（兼容保留 `build_intellidiff_offline_packages.py` 与 `build_civs_offline_packages.py` 委托）；离线整包与增量升级包统一命名为 `idiff-1.0.0-linux-x86_64-offline-full.tar.gz` 与 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（已清理废弃旧产物）；在 `docs/DEPLOY_OFFLINE_LINUX.md` 全面切换至 `/idiff` 并新增第十二节「现有内网实例从 `/civs` 安全迁移至 `/idiff` 操作方案」；完整保留 `civs_session` / `civs_csrf` Cookie、`civs_svc_` 服务令牌、`civs-aead-v1` 加密上下文、`civs_sidebar_collapsed` 本地存储键与既有环境变量/数据库结构兼容。
4. **文档与冻结资产零改动**：同步更新 `README.md`、`PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`ROADMAP.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`docs/development-log.md`、`src/data/roadmapSeed.ts` 与 `backend/app/services/roadmap.py`；历史归档、ADR 与过往日志保留原貌；经 SHA-256 逐文件指纹核验，`backend/app/services/pdf_compare/`、`backend/app/services/execution_governance.py` 与 `backend/tests/ground_truth/baseline/` 全部 96 个受保护文件零字节改动。

### 三、实测验证与离线包产物

| 验证项 | 实测结果 |
|---|---|
| TypeScript 类型检查 / 前端单测 / 生产构建 | `tsc --noEmit` 0 错误；`npm test` **70/70 PASS**；`vite build` **PASS**（1.73s） |
| 品牌与契约相关后端测试 / 全量 `pytest` | 品牌相关套件 **21 passed, 3 skipped, 0 failed**；全量 **514 passed, 4 skipped**（9 项为改造前未提交 Phase 1–4 演进在宿主机 `.venv` 的既有差异） |
| 实机浏览器界面核验 (`http://127.0.0.1:8019`) | **5/5 PASS**（登录页、侧边栏、页脚、更新日志、`Swagger /docs`） |
| 受保护 96 文件 SHA-256 校验 | **0 字节改动**；无 `CLAUDE.md`，保留 `.claude/launch.json` |
| 离线全量包 (`05febae`) | `intellidiff-1.0.0-linux-x86_64-offline-full.tar.gz`（529,629,369 B，1,866 文件，SHA-256 `686afbcc...42f39d`） |
| 离线增量包 (`05febae`) | `intellidiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（62,033,911 B，1,756 文件，SHA-256 `d32d2d14...ba44`） |
| Git 仓库重命名与远端同步 | 远程仓库重命名为 `IneffableGS/IntelliDiff`，`main` 与 `origin/main` 已同步 |

---

## 2026-12-14 — Phase 4 全系统独立事实审计、准确性评估、性能优化、安全治理与 RC 发布候选建设

### 一、实际完成范围与核心度量

1. **多格式 Ground Truth 基准体系与准确性提升**：
   - 新增版本化多格式 Ground Truth 清单 `backend/tests/ground_truth/multi_format/manifest.json` 与自动化评测套件 `backend/tests/test_multi_format_accuracy_and_security.py`（覆盖全部 8 种非 PDF 格式共 **48 组确定性用例**，涵盖正常语义、边界容错、Fail-Closed 与安全攻击 PoC）。
   - **修复前 vs 修复后实测对比**：通过用例 `29/48 → 48/48`（0 崩溃），Precision `0.8696 → 1.0000`，Recall `0.7692 → 1.0000`，F1 `0.8163 → 1.0000`，FPR `0.2727 → 0.0000`，FNR `0.2308 → 0.0000`，Verdict Agreement `0.7500 → 1.0000`，Coverage Accuracy `0.8958 → 1.0000`，Location Accuracy `0.7692 → 1.0000`，Evidence Completeness `0.7692 → 1.0000`，Fail-Closed Effectiveness `0.5455 → 1.0000`。
2. **全引擎算法缺陷、安全漏洞与架构治理收敛（16 个后端与服务端文件）**：
   - **纯文本（`text_common.py`、`text_engine.py`）**：二进制伪装 Fail-Closed `INCOMPLETE`、严格模式末尾换行与 `"NONE"` 行尾符差异、段落模式空白规范化、行移动检测规范化、$O(N)$ 首尾剪枝与 `413` 体积预算守卫。
   - **结构化数据（`structured_engine.py`、`json_engine.py`、`xml_engine.py`、`yaml_engine.py`、`csv_engine.py`）**：JSON 64 位整数 `Decimal` 精确对比、`MAX_JSON_DEPTH = 128` 与 `by_key` 重复键告警；XML 全量 `DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION` 拦截、完整子树 SHA-256 与混合内容 `.tail` 差异、`MAX_XML_DEPTH = 128`；YAML 引号感知流式解析、PyYAML `_StrictSafeLoader` 与回退解析器统一 `MAX_YAML_DEPTH=64`/`MAX_YAML_NODES=20000` 炸弹守卫、补齐 `ignoreKeyOrder`/`numericTolerance`/`unordered` 选项；CSV 重复表头消歧、参差行溢出列检测、重复主键跳过行记入 `uninspected` 与公式前缀注入检测（`stats.formulaCellCount` + `security/formula_risk`）。
   - **图像视觉（`image_engine.py`）**：PNG IDAT 有界流式解压拦截压缩炸弹（Fail-Closed `INCOMPLETE`）、`bytearray` 切片 RGB/Gray 转 RGBA、同行字节快路、大图步进 SSIM、全透明像素视觉等价与 `strict_pixel` 容器字节差异说明。
   - **Markdown（`markdown_engine.py`）**：剔除控制字符的白名单 URL 校验、GFM 表格单元格内联安全扫描、预转义拦截 `<script|iframe|svg|math|object|embed|style|form>` 与 `on*`/`srcdoc`/`formaction` 属性、标题层级与代码块语言键、真实链接/图片行号与 $O(N)$ 剪枝。
   - **多语言代码（`code_engine.py`、`base_native.py`）**：Python 三引号多行字符串注释剔除、AST 默认参数/装饰器/模块常量捕获与确定性 SHA-256 `bodyDigest`、语法降级强制 `REVIEW_REQUIRED`、`O(T)` Token 首尾剪枝。
   - **平台解耦与资源背压（`resource_guard.py`、`formats.py`、`task_model.py`、`service.py`、`cli_runner.py`、`server.ts`）**：新增 `resource_guard.py` 按 `ResourceProfile` 执行体积/超时/并发槽位控制；解除 `formats.py` 对 `code_engine.py` 的反向依赖；`server.ts` 补齐 3 项安全响应头、13 处 RBAC 角色守卫、4 类接口字段白名单（防批量赋值）、并发上限 `4`（`429`）与 `504` 超时处理。
3. **性能优化实测（`backend/scripts/benchmark_multi_format.py`，5 轮独立计时 + 峰值内存分离测量）**：
   - 图像 Large P50：`912.67ms → 62.75ms`（**14.54×**），Medium P50：`267.71ms → 31.58ms`（**8.48×**）；
   - 代码 Large P50：`874.48ms → 125.75ms`（**6.95×**），Medium P50：`96.76ms → 30.37ms`（**3.19×**）；
   - Markdown Large P50：`474.13ms → 179.14ms`（**2.65×**）；
   - 文本/JSON/YAML/CSV 同步提速 **1.02×–1.94×**，所有 24 组规模组合 P95 均低于 `185ms`、峰值内存低于 `6.9 MiB`。
4. **前端 UI/UX 优化与 6 个零引用死文件清理**：
   - `MultiFormatWorkbench.tsx` 补齐 `REVIEW_REQUIRED` 样式与双槽拖拽上传反馈；`TextDiffViewer.tsx` / `StructuredDataViewer.tsx` / `MarkdownDiffViewer.tsx` / `UnifiedDiffInspector.tsx` 落地差异点击居中滚动、大文件渐进窗口渲染与 CSV 公式风险中性警示条。
   - 删除 6 个经全库检索零引用的历史死文件（`BatchSimulator.tsx`、`ContractViewer.tsx`、`DiagnosticWorkbench.tsx`、`DiffTable.tsx`、`XmlInspectorModal.tsx`、`workspacePanelState.ts`）并同步更新 `DESIGN.md`。
5. **文档同步、更新日志对齐与 20 章节 RC 验收报告**：
   - 同步更新 8 份核心文档（`PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`docs/development-log.md`），产出 20 章节独立审计与 RC 报告 `docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md`，并同步更新前端「更新日志」`src/data/roadmapSeed.ts` 与后端 `backend/app/services/roadmap.py`（补齐 `RM-20261214-01` 至 `RM-20261214-05`，确保前端页面与开发日志一致）。

### 二、本轮实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端语法编译与全部单元测试（协议 + 引擎 + 48 用例 Ground Truth & 安全 PoC） | `python3 -m py_compile ...` + `python3 -m unittest ... -v` | **PASS**（43/43 测试、48/48 GT 用例，2.581s，0 崩溃） |
| 依赖安全审计 | `bun audit` | **PASS**（239 包，0 漏洞） |
| 隔离 SQLite DDL / CRUD / 回滚验证 | 内存 SQLite 复现 `compare_tasks`（`20261214_0008`） | **PASS**（`SQLITE_DDL_CRUD_ROLLBACK=OK`） |
| 前端单测与 Cut-Glass 设计治理测试 | `npm test` | **PASS**（69/69，0 失败） |
| 前端 TypeScript 检查与 Vite 生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 实机运行中 HTTP E2E（含安全头 / 401 / CSRF 403 / 5 格式对比 / 复核 / 防批量赋值） | 实测 `http://localhost:3000/api/v1/*` | **PASS**（全项断言通过并恢复预览存储） |
| 受保护 42 文件（PDF 引擎 + 治理 + Baseline GT）零字节校验 | 42 文件联合哈希与原始时间戳核验 | **PASS**（42 文件 0 字节改动，无 `CLAUDE.md`，保留 `.claude/launch.json`） |

### 三、诚实披露的 Phase 5 宿主机/内网阻塞项

- 因当前容器为无 `.git`、无 `backend/.venv`（无 FastAPI/SQLAlchemy/Pillow/OpenCV/PyYAML/PyMuPDF 轮子）、无 Chromium 与无 `public/fonts`/`backend/vendor/paddleocr` 的受限预览沙箱，**Offline Deployment Readiness**（宿主机离线 `.tar.gz` 组装与目标机安装）与 **Production Release Readiness**（真实 Git 仓库 `D:\Print-Platform` 血缘、宿主 `.venv` 全量 `pytest`、MySQL Alembic 实库升降级与 4C/8G/30s 真实保单内网实测）严格标记为 **`BLOCKED`**，已附完整 Phase 5 可执行命令清单。

---

## 2026-12-14 — Phase 2–3 全量多格式对比引擎与专业前端工作台建设

### 一、实际完成范围

1. **Phase 2A：纯文本与结构化数据对比引擎（`text_v1` + `structured_v1`）**
   - 新增 `backend/app/services/compare_engines/base_native.py`、`text_common.py`、`text_engine.py`、`json_engine.py`、`xml_engine.py`、`yaml_engine.py`、`csv_engine.py`、`structured_engine.py`。
   - **TXT（`text_v1`）**：支持 UTF-8/BOM/GB18030/Latin-1 编码检测、行尾符识别、行级对齐与行内字符级 diff、空白/空行/大小写/行尾符过滤、文件截断与二进制 Fail-Closed 保护。
   - **JSON / XML / YAML / CSV（`structured_v1`）**：覆盖 JSON 路径级递归语义树与数值精度/数组对齐、XML 安全解析（显式拒绝 `<!DOCTYPE`/`<!ENTITY` 防 XXE）、YAML 安全解析（优先 `PyYAML SafeLoader`，无 PyYAML 时走纯 Python 安全子集并内置流式/块级别名展开节点上限 `MAX_YAML_NODES=60000` 防 Billion Laughs 炸弹）、CSV/TSV 表格按表头与主键列对齐。
2. **Phase 2B：图片对比引擎（`image_v1`）**
   - 新增 `backend/app/services/compare_engines/image_engine.py`：支持 PNG/JPEG/BMP/TIFF/WebP 魔数校验与尺寸/模式解析；零依赖纯 Python 原生解码 PNG/BMP，已装 Pillow/OpenCV 时自动启用全格式像素分析；输出像素差异占比、容差掩码、差异包围框与可视化差异高亮图（base64 data URI，严格无外链）；对无法完整像素解码的退化场景严格执行 Fail-Closed（绝不静默返回 `PASS`）。
3. **Phase 3A：Markdown 文档对比引擎（`markdown_v1`）**
   - 新增 `backend/app/services/compare_engines/markdown_engine.py`：同步输出源码行级差异、Markdown 结构区块树（标题/段落/列表/表格/围栏代码块/引用/分隔线）与严格白名单 XSS 清洗后的安全 HTML（过滤 `<script>`、`<iframe>`、`on*` 事件与 `javascript:` / `data:` 危险协议）。
4. **Phase 3B：多语言代码对比引擎（`code_v1`）**
   - 新增 `backend/app/services/compare_engines/code_engine.py`：纯静态只读分析（绝不执行待对比代码），支持 Python 原生 `ast` 符号提取（类/函数/签名/装饰器/导入）以及 Java / TypeScript / JavaScript / SQL / Go / Shell / HTML / CSS / C / C++ 的轻量结构化符号与注释/空白感知对比。
5. **平台统一执行桥接与安全边界**
   - 更新 `backend/app/services/compare_platform/{formats,registry,service}.py` 与 `backend/app/api/v1/compare.py`，新增 `backend/app/services/compare_platform/cli_runner.py` 供 `server.ts`（嵌入节点 API 模式，配合 `multer` 与隔离临时目录 `.data/tmp`）通过 `execFile('python3', ...)` 真实调用 5 个 Python 原生引擎，实现开发与预览环境下 100% 真实引擎端到端运行（非前端 Mock）。
6. **前端 5 套 Cut-Glass 专业查看器与统一工作台**
   - 新增 `src/utils/compareApi.ts`、`src/components/MultiFormatWorkbench.tsx` 以及 `src/components/viewers/{UnifiedDiffInspector,TextDiffViewer,StructuredDataViewer,ImageDiffViewer,MarkdownDiffViewer,CodeDiffViewer}.tsx`。
   - 更新 `src/types/unifiedCompare.ts`、`src/utils/viewerRegistry.ts`、`src/workbenchRoutes.ts`、`src/components/SidebarNav.tsx`、`src/App.tsx`：启用全部 6 个格式路由与查看器（`pdf` / `image` / `text` / `markdown` / `structured_data` / `code`），保留 `RealPdfDualViewer` 与既有 PDF 保险/产品说明书工作台 100% 无损；为所有非 PDF 格式内置纯离线示例生成（含客户端零依赖合法 PNG 生成器）、动态格式参数面板、实时任务历史与统一差异侧栏联动。
7. **测试中发现并即时修复的真实缺陷**
   - 修复 `structured_engine.py` 中 `primaryKey` 为字符串数组（如 `["id"]`）时被 `str()` 拼接为 `"['id']"` 导致主键匹配失效的缺陷。
   - 修复 `yaml_engine.py` 纯 Python 回退解析器未展开流式容器（`[*prev, *prev]`）别名且未计入节点上限的 Billion Laughs 防护漏检，现确定性拦截并返回 `INCOMPLETE`。
   - 修复 `StructuredDataViewer`、`CodeDiffViewer`、`MarkdownDiffViewer` 中 `useMemo` 位于提前 `return` 之后违反 React Hooks 规则的问题。
8. **核心文档同步与交付报告**
   - 同步更新 `PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`ROADMAP.md`、`README.md`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `docs/development-log.md`，并产出 11 章节交付报告 `docs/proposals/multi-format-platform/PHASE_2_3_IMPLEMENTATION_REPORT.md`。

### 二、本轮容器内实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端全部引擎/平台/API 语法编译 | `python3 -m py_compile backend/app/services/compare_engines/*.py backend/app/services/compare_platform/*.py backend/app/api/v1/compare.py` | **PASS**（退出码 0） |
| 后端协议与 Phase 2–3 全引擎单测（含 XXE/YAML 炸弹/XSS/PNG 像素/Python AST/CLI 端到端） | `python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py -v` | **PASS**（40/40，0.434s） |
| 前端单测与 Cut-Glass 设计治理测试 | `npm test` | **PASS**（69/69，0 失败） |
| 前端类型检查与生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 实机开发服务器 HTTP 联调探针 | `GET /`、`GET /api/v1/health`、`GET /api/v1/auth/bootstrap-status`、未登录 `GET /api/v1/compare/capabilities` | **PASS**（200 / 200 / 200 / 401 默认拒绝 RBAC 生效） |
| 受保护 PDF 引擎、治理模块与 Frozen Ground Truth 0 字节校验 | 42 个受保护文件联合 SHA-256 核对 | **PASS**（`PROTECTED_COUNT=42 MANIFEST_SHA256=35076a272d4befa2cfd288a7bff97aa9aa84f02f8fda9a37d9bab626bc7b9ed2`，0 字节改动） |

### 三、保留的未验证边界（留待 Phase 4–5 集中验收）

- Phase 0–1 既有的生产发布门禁（Gate 0–3：真实 Git 仓库 `D:\Print-Platform` 提交与 `1bce595` 血缘核验、宿主机完整 `backend/.venv` 全量 `pytest` 与 Pillow/OpenCV/PyYAML 实测、Alembic 实库升降级、离线压缩包重构与内网实机/4C8G30s 保单性能验收）**全部如实保留为 `BLOCKED`**，不在本阶段越权放行。

---

## 2026-12-14 — Phase 0–1 独立事实审计、P0/P1 缺陷收敛与跨语言契约核验

### 一、独立审计与缺陷修复摘要

针对 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md` 开展不预设信任的源码级独立事实审计，完整保留原报告不覆盖，并产出 20 章节独立审计与验收报告 `docs/proposals/multi-format-platform/PHASE_0_1_INDEPENDENT_AUDIT_AND_ACCEPTANCE_REPORT.md`。本轮共定位并修复 **3 项 P0、4 项 P1、3 项 P2 缺陷**：

1. **P0 缺陷收敛（后端协议、复核闭环与 RBAC 路由矩阵）**：
   - **P0-01**：修复 `backend/tests/test_track_s1_rbac_and_sessions.py` 中硬编码路由总数 `93` 与实际 `101`（`79 + 2 E0 + 5 S1 + 7 L1 + 8 P1A`）的必挂回归，同步更新 `rbac_policy.py` 与 `docs/audit/API_ROUTE_PERMISSION_MATRIX.md`。
   - **P0-02**：修复 `PATCH /api/v1/compare/tasks/{id}/diffs/{diffId}` 将统一复核状态直传 `pdf_compare_store.set_review()` 导致的 HTTP 400 崩溃与 `"rejected"` 读回静默变 `"pending"` 缺陷；在 `protocol.py` / `pdf_engine.py` / `service.py` 补齐双向状态映射、严格入参校验及不改写不可变证据的复核投影。
   - **P0-03**：修复 `protocol.py` 与 `src/types/unifiedCompare.ts` 未按真实 Engine v3.1 输出（`{x0,y0,x1,y1}` 坐标字典、`diffType`/`risk`/`method`/`fieldLabel`/`evidence.reason`、`coverage-contract-v3.1` 结构化 `coverageCompleteness` 字典）解析导致坐标丢失与 `completeness == "unknown"` 漏放 `PASS` 的 Fail-Closed 漏洞；同步将 `UnifiedLocation` 扩展覆盖全部 8 类规划格式（PDF/TXT/Markdown/JSON/XML/CSV/Image/Code）。
2. **P1 缺陷收敛（DDL、打包脚本、服务编排与前端诚实状态）**：
   - **P1-01**：在 `docs/mysql-schema.sql` 补齐 `compare_tasks` 建表 DDL 与索引，并通过 AST 自动化测试与 `models/compare.py`、`schema_contract.py` 绑定一致。
   - **P1-02**：修复 `scripts/build_civs_offline_packages.py` 移除已归档失效的 `docs/architecture.md`、改为打包根目录 `ARCHITECTURE.md` 并在 `UPGRADE_MANIFEST.json` 补全 `20261214_0008` 迁移版本。
   - **P1-03**：优化 `compare_platform/service.py`：消除 `list_tasks()` N+1 查询并统一 verdict 归一化、为 `create_task()` 增加异常回滚与孤儿 PDF 任务异步取消补偿、为 `cancel_task()` 与元数据同步补齐状态机终态守卫。
   - **P1-04**：在 `src/App.tsx` 引入显式 `capabilitiesStatus`（`'loading' | 'live' | 'fallback_offline' | 'denied'`）并透传至 `AppShell` / `SidebarNav`，移除侧栏硬编码“PDF 引擎 v3.1 已就绪”；将移动端抽屉宽度由 `w-[256px]` 对齐至 `DESIGN.md` 的 `w-[248px]`；将 `adaptPdfTaskToUnifiedResult()` 展示投影接入底栏状态条（同时纠偏上一条日志中桌面侧栏宽度 `220px / 60px` 误写，实际规范与代码均为 `240px / 64px`）。
3. **P2 文档口径收敛**：
   - 修正 `docs/DEPLOY_OFFLINE_LINUX.md` 第 109 行 `92 → 99` wheel 口径并补充 `alembic downgrade` 破坏性删除 `compare_tasks` 警告与 Oracle 只读边界；明确 `PRODUCT.md` 第 15 行 Phase 2 与 Phase 3 格式顺序。

### 二、本轮容器内实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端 15 个核心与测试文件语法编译 | `python3 -m py_compile ...` | **PASS**（15/15） |
| 后端统一协议 / 真实 Engine v3.1 / 8 格式锚点 / MySQL DDL 单测 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（19/19，0.125s） |
| Python vs TypeScript 跨语言协议一致性对比 | 同一真实 Engine v3.1 JSON 样本双端对比 | **PASS**（100% 等价） |
| 前端单测与设计治理守护 | `npm test` | **PASS**（69/69，0 失败） |
| 前端类型检查与生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 受保护 PDF 引擎与 Frozen Ground Truth 校验 | 独立 SHA-256 核验 | **PASS**（33 个 `pdf_compare/*.py` 与 8 个基准文件 0 改动；`ENGINE_V3_1_RECOVERY_MANIFEST.json` 9/10 `CRLF_MATCH`，`engine_version.py` 15B 既有差异维持 Gate 0 `BLOCKED` 待真实 Git 仓库 `git diff 1bce595` 核验） |

### 三、分门禁结论（未执行项严格标记 `BLOCKED`）

- **工程代码就绪度**：**PASS**（P0/P1/P2 已全部收敛）。
- **Gate 0 / Gate 1 / Gate 2 / Gate 3 宿主待补齐项**：因沙箱缺少 `.git`、`backend/.venv`、Chromium 与离线 wheel/字体资源，真实 Git 血缘、`engine_version.py` 15B 溯源、宿主全量 `pytest`、Alembic 实库升降级、浏览器 E2E、离线压缩包构建及 4C/8G/30s 真实保单性能验收维持 **`BLOCKED`**，完整命令清单已写入独立审计报告第十九节。

---

## 2026-12-14 — Phase 0 & Phase 1（Phase 1A 统一后端底座 + Phase 1B 左侧折叠导航与五区工作台）正式实施与验收

### 一、实际完成范围

1. **Phase 0：基线核验、决策收敛、ADR 与文档治理**
   - **可信引擎指纹核验**：针对 `docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json` 完成实施前后双次 SHA-256 校验，10 项核心文件中 9 项完全一致（全部 8 个 `backend/app/services/pdf_compare/*.py` 核心模块 + `backend/app/services/execution_governance.py` 零字节改动；仅 `engine_version.py` 存在既有 15 字节 CRLF/元数据差异且保持 `DEFAULT_ENGINE_BASELINE = "engine-v3.1-recovery-rc1"`）。
   - **设计决策与 ADR**：收敛 DEC-01 至 DEC-07，新建 `docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md` 与 `docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md`。
   - **历史报告归档与文档权威收敛**：将根目录 16 份历史报告及过期的 `docs/architecture.md`（共 17 份）归档至 `docs/archive/2026-reports/` 并新增 `docs/archive/README.md`；正式修订 `PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md` 与 `docs/DEPLOY_OFFLINE_LINUX.md` 共 7 份核心权威文档；未创建 `CLAUDE.md`，保留 `.claude/launch.json`。
2. **Phase 1A：统一对比平台后端底座与无损 PDF 适配（零新增 Python 依赖）**
   - 新增 `backend/app/services/compare_platform/`（`protocol.py`、`formats.py`、`registry.py`、`task_model.py`、`service.py`）：落地 `unified-diff-protocol-v1.0`、Fail-Closed 契约校验、魔数/内容优先的格式识别与伪装拦截、引擎注册/路由机制与显式状态机。
   - 新增 `backend/app/services/compare_engines/pdf_engine.py`：以只读薄封装方式无损复用既有 `pdf_compare_store` 与 `_enrich_task_v31_response`，未修改 `backend/app/services/pdf_compare/*` 或 `execution_governance.py` 的任何字节。
   - 新增 `backend/app/models/compare.py`（`compare_tasks` 单一权威表，PDF 任务 `unified_result_json=NULL` 避免双写）与增量迁移 `backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py`（`down_revision = "20261213_0007"`）。
   - 新增 `/api/v1/compare/*` 8 个统一端点（`backend/app/api/v1/compare.py`），并完整接入 `router.py`、`rbac_policy.py`（默认拒绝 RBAC + CSRF + Service Account 作用域）、`upload_guard.py`（90 MB 流式体积限制）、`schema_contract.py` 与 `main.py`；既有 `/api/v1/pdf-compare/*` 保持 100% 兼容。
   - 新增后端协议单元测试 `backend/tests/test_compare_platform_protocol.py` 与 API 集成测试 `backend/tests/test_compare_platform_api.py`。
3. **Phase 1B：前端左侧可折叠导航、五区 AppShell 与前端统一协议（零新增 npm 依赖）**
   - 新增 `src/types/unifiedCompare.ts`、`src/utils/viewerRegistry.ts`、`src/components/SidebarNav.tsx`、`src/components/AppShell.tsx`、`src/utils/unifiedCompare.test.ts`。
   - 改造 `src/App.tsx`、`src/workbenchRoutes.ts`、`src/components/ThreeWayUploadPanel.tsx`、`src/index.css` 与 `src/utils/u1DesignGovernance.test.ts`：落地左侧可折叠全局导航（`220px` / `60px` + 移动端抽屉）、五区 `AppShell`（含专注模式与底栏状态条）、`/compare/new` 与 `/compare/pdf` 路由、前端 `ViewerRegistry`（仅启用真实 PDF 视图器）以及 `/api/v1/compare/capabilities` 能力查询与诚实降级展示；完整保留既有双栏 PDF 对比、核验矩阵、忽略规则、可折叠可观测性面板、批次任务、核验记录、系统设置、审计日志与 Cut-Glass 设计规范。
4. **阶段实施与验收报告**：
   - 产出完整 20 章节交付报告 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md`。

### 二、容器内实际验证结果

| 验证项 | 命令 / 方式 | 实际结果 |
|---|---|---|
| 后端 18 个新增/修改 Python 文件语法编译 | `python3 -m py_compile ...` | **PASS**（18/18 通过） |
| 统一协议与格式识别单元测试 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（16/16 通过，0.503s） |
| 可信 PDF 引擎指纹校验（实施后） | SHA-256 核对 `ENGINE_V3_1_RECOVERY_MANIFEST.json` | **PASS**（9/10 完全一致，8 个 `pdf_compare/*.py` + `execution_governance.py` 0 字节改动） |
| 治理文件校验 | 核验无 `CLAUDE.md`、保留 `.claude/launch.json` | **PASS**（`GOVERNANCE_FILES_OK`） |
| 前端单测与设计治理守护 | `npm test` | **PASS**（67/67 通过，0 失败，2.33s） |
| 前端生产构建 | Vite build (`compile_applet`) | **PASS** |
| 前端 TypeScript 类型检查 | `tsc --noEmit` (`lint_applet`) | **PASS**（0 错误） |

### 三、容器环境未执行项（需在真实 Git 仓库与 Windows/Linux 目标 venv 补跑）

- 当前容器无 `.git` 目录：真实 Git 分支、`candidate/engine-v3.1-recovery-win` / `1bce595` 历史核验及本地 Git 提交需在真实 Git 宿主仓库执行。
- 当前容器 Python 3.11.2 仅含标准库（无 `pytest`/`fastapi`/`sqlalchemy`/`pymupdf`/`alembic`）：`backend/tests/test_compare_platform_api.py`、后端全量 `pytest`、Alembic `upgrade head` / `downgrade -1` 及真实 MySQL/Oracle/青云 S3/4 核 8 GiB 真实保单 PDF 30 秒性能验收需在完整 `backend/.venv` 或离线 Linux 目标环境执行。

---

## 2026-12-14 — 多格式内容对比与差异验证平台专项审计、架构/UIUX 设计与文档治理

### 本次实际完成范围（纯审计、设计与文档治理，零业务源码/引擎/数据库/依赖改动）

1. **全量事实审计**：
   - 核验当前工作区代码基线与 `engine-v3.1-recovery-rc1`（`coverage-contract-v3.1`、`diff-event-ir-v1.0`）一致；确认 `backend/app/services/pdf_compare/` 实际包含 33 个 Python 模块（28,541 LOC）、`doc_policies/` 7 个模块（2,833 LOC）、数据库 19 张 ORM 表与 7 个 Alembic 迁移、前端 29 个组件（17,728 LOC）+ `src/App.tsx`（2,109 LOC）+ `src/index.css`（3,552 LOC）、离线 Linux x86_64 清单含 99 个 wheel（408.7 MB）与独立 Python 3.11.18。
   - 核验当前容器内缺少 `.git` 目录，已将本地 Git 分支/提交实测与内网真实宿主机/数据库/Linux 原生测试明确登记为 `[待确认环境项]`。
2. **产出 20 章节专项设计总报告**：
   - 新增 `docs/proposals/multi-format-platform/CIVS_MULTI_FORMAT_PLATFORM_DESIGN_REPORT.md`，完整涵盖现有系统事实审计、技术债务、产品重定位、目标五段式多格式架构、六大专业引擎方案（PDF 保护封装 / 图片 / 纯文本 / Markdown / 代码 / 结构化数据）、统一四层协议与多态锚点、左侧可折叠导航与五区工作台 UI/UX 设计、核心页面 ASCII 低保真原型、开源选型对比、新旧模块映射、目录结构、安全/性能/资源治理、内网离线部署增量评估、文档治理、分阶段路线、测试回滚与决策清单。
3. **产出核心文档修订草案与 ADR 模板（待评审，不覆盖现行权威文档）**：
   - `docs/proposals/multi-format-platform/drafts/PRODUCT.draft.md`
   - `docs/proposals/multi-format-platform/drafts/DESIGN.draft.md`
   - `docs/proposals/multi-format-platform/drafts/ARCHITECTURE.draft.md`
   - `docs/proposals/multi-format-platform/drafts/AGENTS.draft.md`
   - `docs/proposals/multi-format-platform/drafts/README.draft.md`
   - `docs/proposals/multi-format-platform/drafts/DEPLOY_OFFLINE_LINUX.draft.md`
   - `docs/proposals/multi-format-platform/drafts/ADR_TEMPLATE.md`
4. **`CLAUDE.md` 存在性与引用全仓核验**：
   - 实测确认全仓已不存在 `CLAUDE.md`，且全仓零处引用 `CLAUDE.md`；`AGENTS.md` 当前已是唯一 AI Coding Agent 工程规范文件；`.claude/launch.json` 仅为 12 行本地开发启动器配置，无规则冲突。核验结论与后续兼容策略已写入专项报告第 15 节。
5. **现行文档纯事实性修复（不注入未评审目标架构）**：
   - 修复 `ARCHITECTURE.md` 与 `ROADMAP.md` 中失效的 Windows 本地绝对路径链接（`file:///d:/Print-Platform/...`）为可移植相对路径，并在 `ARCHITECTURE.md` 顶部补充截至 `engine-v3.1-recovery-rc1` 的精确规模事实提示；
   - 在过期副本 `docs/architecture.md` 顶部添加防误导弃用提示，明确以根目录 `ARCHITECTURE.md` 与实际源码为准，消除双权威文档混淆。
