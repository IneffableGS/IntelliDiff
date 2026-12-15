# CIVS • 瑞智核芯（多格式内容对比与差异验证平台）— README 修订草案

> **文档状态**：`[目标设计草案 / 修订建议稿]` — 本文件为根目录 `README.md` 的修订草案，**尚未正式替换现行 `/README.md`**。评审通过并随对应阶段实施落地后再正式启用。

---

## 项目简介

**CIVS（Content Integrity & Verification System / 瑞智核芯）** 是一套面向企业内网离线环境的**高精度多格式内容对比、差异证据追溯与合规验证平台**。

系统以统一的可信对比底座为核心，同时提供：
- **通用多格式内容对比**：覆盖 **PDF**（已落地 `engine-v3.1`）、**结构化数据**（JSON / XML / YAML / CSV）、**纯文本**（TXT）、**图片**（PNG / JPEG / BMP / TIFF / WebP + 可选本地 OCR）、**Markdown**（源码 / AST 结构 / 安全渲染）与 **代码**（Python / Java / JS / TS / SQL AST）；
- **保险业务专项验证**：内置电子保单核心字段与附约表核验、产品说明书条款/费率/续表核验，以及基于 Oracle / MySQL / S3 的多源批量跑批与可审计报告通知闭环；
- **企业级治理与纯离线交付**：默认拒绝型 RBAC + Cookie/CSRF + ServiceAccount 鉴权、4 层上传防护、分级子进程内存/超时隔离、Fail-Closed 覆盖率账本，以及无 Docker / 无外网 / 支持非 root 的 Linux x86_64 离线全量与增量发布包。

---

## 技术栈概览

- **前端**：React 19 + TypeScript + Vite 8 + Tailwind CSS 4 + 自托管离线 PDF.js / 字体 / 图标资源（演进引入 `react-router`、`zustand`、`@tanstack/react-virtual`）
- **后端**：Python 3.11 + FastAPI + SQLAlchemy 2 + Alembic（默认 MySQL `utf8mb4`，本地/测试支持 SQLite WAL）
- **核心引擎**：`pdf_compare` 五层引擎（PyMuPDF / pypdfium2 / RapidOCR / PaddleOCR / OpenCV / 纯 Python SM2-SM3）+ 可插拔多格式对比引擎体系

---

## 核心文档导航（唯一权威来源地图）

| 文档 | 职责 |
|---|---|
| [PRODUCT.md](PRODUCT.md) | 产品定位、能力矩阵、Fail-Closed 判定口径与业务验收标准 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 系统分层架构、统一协议、数据模型、隔离与安全设计 |
| [DESIGN.md](DESIGN.md) | 前端视觉规范、Cut-Glass 令牌、左侧导航与五区工作台交互规则 |
| [AGENTS.md](AGENTS.md) | AI Coding Agent 与工程师必须遵守的工程红线与不变量 |
| [docs/DEPLOY_OFFLINE_LINUX.md](docs/DEPLOY_OFFLINE_LINUX.md) | 公司内网纯离线 Linux x86_64 打包、安装、升级与回滚手册 |
| [docs/INTRANET_ACCEPTANCE_1.0.0.md](docs/INTRANET_ACCEPTANCE_1.0.0.md) | 内网交付验收检查单 |
| [docs/development-log.md](docs/development-log.md) | 持续演进开发与审计实录（仅记真实已完成工作） |
| [docs/adr/](docs/adr/) | 重大架构决策记录（ADR） |

---

## 本地快速启动（开发环境）

1. **安装前端依赖并启动 Vite 开发服务（默认端口 `3000`）**：
   ```bash
   npm install
   npm run dev
   ```
2. **安装后端依赖并初始化数据库迁移**：
   ```bash
   cd backend
   pip install -e ".[dev]"
   alembic upgrade head
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
3. **运行测试验证**：
   ```bash
   # 后端测试
   pytest backend/tests
   # 前端测试与构建
   npm test
   npm run build
   ```

> 生产/准生产内网部署请严格按照 [docs/DEPLOY_OFFLINE_LINUX.md](docs/DEPLOY_OFFLINE_LINUX.md) 执行，禁止在无外网生产机直接联网安装依赖。
