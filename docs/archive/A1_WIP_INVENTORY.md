# Track A1 — 原工作区 WIP 只读盘点清单（`A1_WIP_INVENTORY.md`）

- **盘点时间**：2026-12-02T20:06:30+08:00
- **原工作区路径**：`D:\Print-Platform`
- **Git 根目录**：`D:/Print-Platform`
- **原工作区 HEAD / 分支**：`42d526897ea5c35754f347a366158575f7533320` / `main`
- **Round 2 封板 Commit**：`42d5268` (`feat(pdf-compare): complete P0-1..P0-5 reliability upgrade, ground truth eval, and roadmap changelog`)
- **隔离开发工作区**：`D:\Print-Platform-engine-v2-a1`（独立分支 `codex/engine-v2.0-a1`，基于 `42d5268` 创建）
- **原工作区暂存区（Staged）**：0 个文件
- **原工作区未提交修改（Unstaged Modified）**：22 个文件（`+485 / -345`）
- **原工作区未跟踪文件（Untracked）**：1 个文件（`.claude/launch.json`）

---

## 一、与 Track A1 涉及路径重叠的 WIP 文件（5 个）

> 注：经只读 `git diff` 核验，以下 5 个文件虽路径与 A1 重叠，但修改内容均为视觉配色、界面文案或辅助单测，**均非 A1 安全止血所必需**，未向 `codex/engine-v2.0-a1` 合并或复制。

| 文件路径 | Diff 行数 | 修改性质与功能归属 | 分类 | 是否为 A1 必需 | 处理方式 |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `backend/app/services/pdf_compare/engine.py` | `+1 / -1` | L37 `LIMITATIONS` 文案将“热力图”微调为“差异高亮图” | 文案微调 | 否 | 保留在原工作区，不合并 |
| `backend/app/services/pdf_compare/visual.py` | `+63 / -6` | 新增 `_diff_highlight` 替代原 `COLORMAP_JET` 热力图着色 | 视觉展示增强 | 否 | 保留在原工作区，不合并 |
| `backend/app/services/report_export.py` | `+1 / -1` | L133 将 `FAIL` 文案从“存在差异（严禁上线）”微调为“核验不通过（存在差异）” | 文案微调 | 否 | 保留在原工作区，不合并 |
| `backend/tests/test_pdf_compare.py` | `+46 / -0` | 新增 3 个针对 `_diff_highlight` 像素颜色方向的单元测试 | 已有新增测试 | 否 | 保留在原工作区，不合并 |
| `src/App.tsx` | `+42 / -15` | 顶部浮动导航 `WORKBENCH_NAV_ITEMS`、裁定徽章文案（`严禁上线`→`核验不通过 · 高风险`）等 UI 文案调整 | UI 文案/交互 WIP | 否 | 保留在原工作区，不合并 |

---

## 二、与 Track A1 不重叠的 WIP 文件（17 个已修改 + 1 个未跟踪）

| 文件路径 | Diff 概要 | 修改性质与功能归属 | 分类 | 处理方式 |
| :--- | :--- | :--- | :--- | :--- |
| `DESIGN.md` | `+35 / -34` | 前端视觉规范文档更新 | 设计规范 | 完整保留于原工作区 |
| `index.html` | `+22 / -0` | 页面标题/元信息/字体资源调整 | 前端基础 | 完整保留于原工作区 |
| `src/index.css` | `+148 / -167` | 设计系统样式变量与玻璃拟态类重构 | UI 样式重构 | 完整保留于原工作区 |
| `vite.config.ts` | `+9 / -6` | 本地开发构建/代理配置调整 | 构建配置 | 完整保留于原工作区 |
| `backend/app/services/alert_notify.py` | `+1 / -1` | 告警文案“严禁上线”→“高风险（致命差异）”微调 | 文案微调 | 完整保留于原工作区 |
| `src/utils/diffEngine.ts` | `+5 / -5` | 前端 diff 辅助函数文案/字段微调 | 前端工具 WIP | 完整保留于原工作区 |
| `src/utils/pdfReconciler.ts` | `+2 / -2` | 前端保单对账文案微调 | 前端工具 WIP | 完整保留于原工作区 |
| `src/components/AcceptanceAnalyticsSection.tsx` | `+12 / -12` | 验收统计看板展示微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/BatchJobsPanel.tsx` | `+2 / -2` | 批量任务面板文案微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/DirectoryPrimitives.tsx` | `+4 / -3` | 目录与导航基础组件微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/LoginPage.tsx` | `+2 / -2` | 登录页文案/样式微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/MethodologyGuide.tsx` | `+4 / -4` | 方法论说明文案微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/OperatorIdentityBar.tsx` | `+1 / -1` | 操作员身份栏微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/PageElementsInspector.tsx` | `+3 / -3` | 页面要素检视组件微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/RealPdfDualViewer.tsx` | `+105 / -39` | 双版查看器 UI 交互/布局 WIP | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/VerificationRecordsPanel.tsx` | `+7 / -7` | 验收台账面板展示微调 | UI 组件 WIP | 完整保留于原工作区 |
| `src/components/WorkbenchSettingsPanel.tsx` | `+2 / -2` | 工作台设置面板微调 | UI 组件 WIP | 完整保留于原工作区 |
| `.claude/launch.json` | Untracked | 本地开发启动配置 | 本地工具配置 | 完整保留于原工作区 |

---

## 三、保护声明

1. 未读取、复制或打印任何 `.env`、密钥、凭证或个人敏感数据。
2. 未对 `D:\Print-Platform` 执行 `git reset`、`git restore`、`git clean`、`git stash` 或任何写入操作。
3. 本次 Track A1 所有改动均只在 `D:\Print-Platform-engine-v2-a1`（分支 `codex/engine-v2.0-a1`）中进行，不自动合并或覆盖原工作区的任何 WIP 改动。
