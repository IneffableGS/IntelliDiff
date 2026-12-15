# CIVS Linux 内网离线部署与升级操作手册（修订草案）

> **文档状态**：`[目标设计草案 / 修订建议稿]` — 本文件为 `docs/DEPLOY_OFFLINE_LINUX.md` 的修订草案，**尚未正式替换现行 `/docs/DEPLOY_OFFLINE_LINUX.md`**。本草案统一了冲突的包文件名、移除了内网不使用的 Docker 干扰章节，并预留了多格式离线 wheel 与启动自检规范。

---

## 1. 部署约束与环境基线

- **目标运行环境**：公司内网纯离线 **Linux x86_64**（无公网、无 Docker/K8s、无 CI/CD、无外部云模型、无外部前端 CDN）。
- **权限兼容**：原生支持**无 `root` 权限**普通用户部署（基于 `deploy/offline-nohup.sh` + 内置独立 Python 3.11.18），同时支持有 `root` 环境下的 `systemd` + `nginx` 托管。
- **硬件推荐**：最低 4 核 CPU / 8 GiB 内存 / 50 GiB 可用磁盘（建议 8 核 / 16 GiB 以获得更高并发与批量吞吐）。
- **待现场核验项**：首次部署前务必在目标机执行 `uname -m`、`ldd --version`（确认 `glibc >= 2.17`）、`df -h` 与内网 MySQL/Oracle/S3 端口联通性检查。

---

## 2. 统一离线发布包命名规范

彻底废止历史混用名 `print-platform-linux-x86_64-offline.tar.gz`，全仓统一使用以下命名：
- **全量离线包**：`civs-<version>-linux-x86_64-offline-full.tar.gz`（含前端 `dist/`、后端源码、独立 Python 3.11.18 运行时、全部 Linux x86_64 `cp311 manylinux` wheel、`libgomp.so.1`、PP-OCRv4 模型、部署脚本与 SHA-256 清单）
- **增量升级包**：`civs-<version>-linux-x86_64-offline-upgrade.tar.gz`（仅含代码、`dist/`、新增 Alembic 迁移及当次变更的增量 wheel）

**多格式离线依赖增量管理原则**：
- 构建机打包脚本 `scripts/build_civs_offline_packages.py` 必须强制 `--only-binary=:all: --platform manylinux_2_17_x86_64 --python-version 311`，禁止任何源码 `.tar.gz` 混入，确保内网无 `gcc`/`rust` 编译器也可 100% 安装；
- 所有依赖清单统一沉淀至 `docs/audit/OFFLINE_DEPENDENCIES_MANIFEST.json`，前端 `dist/` 打包完成后自动扫描确认零外网 CDN 引用。

---

## 3. 构建机离线打包流程（有网/镜像环境）

```bash
# 1. 构建前端纯离线静态资源
npm ci
npm run build

# 2. 运行离线全量与增量打包脚本（排除 Docker、Windows wheel、.env、.data、真实业务 PDF）
python scripts/build_civs_offline_packages.py --version <version> --mode full
python scripts/build_civs_offline_packages.py --version <version> --mode upgrade

# 3. 核验产物校验和
sha256sum dist_offline/civs-<version>-linux-x86_64-offline-*.tar.gz
```

---

## 4. 内网目标机首次安装（非 root 与 root 双路径）

### 4.1 解压与目录约定（支持版本软链回滚）
```bash
mkdir -p ~/civs/releases ~/civs/shared/{data,logs,env}
tar -xzf civs-<version>-linux-x86_64-offline-full.tar.gz -C ~/civs/releases/civs-<version>
ln -sfn ~/civs/releases/civs-<version> ~/civs/current
```

### 4.2 离线虚拟环境安装（零联网、零系统 Python 污染）
```bash
cd ~/civs/current
# 使用包内自带独立 Python 3.11.18 创建虚拟环境并纯离线安装 wheel
./runtime/python/bin/python3 -m venv .venv
./.venv/bin/pip install --no-index --find-links=./wheelhouse -r ./requirements-offline.txt
```

### 4.3 环境配置与数据库迁移
1. 复制 `.env.example` 至 `~/civs/shared/env/.env`，按内网实际参数配置：
   - `DATABASE_URL`（内网 MySQL `utf8mb4`，确认账号具备 DDL/DML 权限，保持 `DATABASE_AUTO_MIGRATE=false`）；
   - `CIVS_CREDENTIAL_KEY`（32 字节强随机密钥，用于 AES-256-GCM 凭据加密）；
   - `COMPARE_MAX_CONCURRENCY`、`OCR_ENGINE_PREFERENCE=rapidocr`、`PADDLE_OCR_CPU_THREADS`；
   - `PDF_DOWNLOAD_ALLOWED_DOMAINS`（内网 S3/对象存储白名单域名，Fail-Closed）。
2. 执行数据库迁移（升级前必须先备份数据库）：
   ```bash
   cd ~/civs/current/backend
   ../.venv/bin/alembic upgrade head
   ```

### 4.4 离线启动前自检（推荐必做）
```bash
cd ~/civs/current
./.venv/bin/python scripts/offline_selfcheck.py
```
自检覆盖：Python/glibc 兼容性、`libgomp.so.1` 预加载、数据库连接、`RapidOCR` 推理可用性、已启用多格式引擎（`pdf_v31` / `image_v1` / `text_v1` / `structured_v1` / `markdown_v1` / `code_v1`）导入与安全策略校验（XXE/YAML 禁用确认）。

### 4.5 启停服务
- **无 root 环境（推荐通用方式）**：
  ```bash
  cd ~/civs/current
  bash deploy/offline-nohup.sh start
  bash deploy/offline-nohup.sh status
  ```
- **有 root 环境（`systemd` + `nginx`）**：按 `deploy/nginx.conf`（确保 `client_max_body_size` 与后端上传限流一致）与 `systemd` 单元文件配置后执行 `systemctl enable --now civs-backend`。

---

## 5. 增量升级与快速回滚

### 5.1 平滑升级
1. 备份目标 MySQL 数据库与 `~/civs/shared/env/.env`；
2. 解压新版本包至 `~/civs/releases/civs-<new_version>`，仅安装增量 wheel（如无新增 wheel 可复用/重建 `.venv`）；
3. 执行 `alembic upgrade head`（所有迁移严守“只增新表与可空列，不破坏旧表列”原则）；
4. 执行 `offline_selfcheck.py` 通过后切换软链 `ln -sfn ~/civs/releases/civs-<new_version> ~/civs/current` 并重启服务；
5. 核验 `GET /api/v1/health` 与 `/api/v1/compare/capabilities` 正常返回，执行 1 组核心业务抽检。

### 5.2 快速回滚
若新版本出现功能或性能异常：
- **单引擎隔离降级**：在 `.env` 设置 `COMPARE_DISABLED_ENGINES=<engine_id>` 重启即可秒级关闭异常新格式引擎，不影响 PDF 与保险核心业务；
- **整版本回滚**：切回软链 `ln -sfn ~/civs/releases/civs-<prev_version> ~/civs/current` 并执行 `deploy/offline-nohup.sh restart`（必要时从升级前备份恢复数据库）。
