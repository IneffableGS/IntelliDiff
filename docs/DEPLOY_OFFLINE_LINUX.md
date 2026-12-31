# IntelliDiff（瑞智核芯 • 智核比对）无网络 Linux 服务器离线部署手册

本文档面向**完全不联网（无外网访问）**的 Linux x86_64 生产或测试服务器（传统原生离线部署，**不使用 Docker / Docker Compose / CI-CD**，**不要求服务器联网、Git 或 Node.js**），覆盖从**准备机离线打包**到**目标服务器安装、数据库初始化/Alembic 审批升级、服务启动（支持 `systemd` 与非 root `nohup`）、健康检查、运维启停、增量升级/回滚及 V1/V2/V3 验收**的完整操作流程。

已部署实例需要升级时，可直接按[第九节第 4 项](#4-现有实例增量升级整包升级与回滚)执行（推荐使用最新 `v1.1.0-rc.1` 增量升级包 `idiff-1.1.0-rc.1-linux-x86_64-offline-upgrade.tar.gz`）。首装按第三至八节执行。

> **网络边界总览**
>
> | 阶段 | 执行位置 | 网络要求 | 说明 |
> |---|---|---|---|
> | 阶段 A：准备与构建 | 开发机 / 联网打包机 | **【需联网准备】**（离线素材齐备后可离线构建） | 构建前端 `dist/`，用 `scripts/build_idiff_offline_packages.py`（兼容旧入口 `scripts/build_civs_offline_packages.py`）校验 99 个 Linux wheels、Python 3.11.18、OCR 模型和 `libgomp.so.1`，生成全量包与增量升级包 |
> | 阶段 B：发布包传输与校验 | 开发机 → 目标 Linux 服务器 | **【仅内网/离线介质传输】** | 通过 SFTP 或受控介质传输 `idiff-1.1.0-rc.1-linux-x86_64-offline-full.tar.gz`（首装）或 `idiff-1.1.0-rc.1-linux-x86_64-offline-upgrade.tar.gz`（增量升级）及同名 `.sha256` 文件 |
> | 阶段 C：安装、配置、建库、启动、验收、运维 | 目标 Linux 服务器 | **【完全离线】** | 全程不访问 PyPI、npm、GitHub、CDN 或任何外网地址；不使用 `--index-url`，全程 `--no-index` |

---

## 一、目标服务器前置条件与权限要求

### 1. 硬件与操作系统要求（目标离线服务器）

| 检查项 | 要求 | 说明 / 检查命令 |
|---|---|---|
| CPU 架构 | **x86_64 (`amd64`)** | `uname -m` 应输出 `x86_64`（离线包内的 Python、wheel 与 `libgomp.so.1` 均为 x86_64） |
| CPU 指令集 | **支持 AVX**（PaddleOCR 强要求） | `grep -c -w avx /proc/cpuinfo` 应大于 `0`；物理机基本均满足，虚拟机需宿主机开启 AVX 直通 |
| 系统 glibc | **`glibc >= 2.27`** | `ldd --version \| head -n 1`；推荐 Rocky/RHEL/Alma 8+、麒麟 Kylin V10 SP2/SP3（2.28）、openEuler 20.03+、Ubuntu 18.04+、Debian 10+。**不支持 CentOS 7（glibc 2.17）**，因 `scipy-1.17.1` 为 `manylinux_2_27` |
| 磁盘空间 | 建议可用 **≥ 5 GB** | 解压后约 1.2 GB（含虚拟环境），另预留 `.data/` 比对缓存、证据截图与日志空间（`doctor.py` 硬阈值 200 MiB，低于 1 GiB 告警） |
| 内存 | 建议 **≥ 4 GB**（启用批量并发建议 ≥ 8 GB） | 单文档比对与批量任务均采用 `spawn` 子进程隔离 |
| 基础系统工具 | `bash`、`tar`、`gzip`、`sha256sum`、`flock`（util-linux）、`systemd`（可选）、`mysql` 客户端（如用 MySQL） | 常规 Linux 最小化安装均自带 |
| 网络端口 | 默认后端监听 `8011`（可通过 `PORT` 调整），如前置 Nginx 则需 `80`/`443` | `ss -ltnp \| grep 8011` 检查端口占用 |

### 2. 目标服务器**无需**预装的组件

- **无需**系统预装 Python 3.11 或 `python3-venv`（离线包已自带独立 `Python 3.11.18` 运行时）。
- **无需**安装 Node.js / npm（离线包已含构建完成的 `dist/` 静态产物，由 FastAPI 进程或 Nginx 直接托管）。
- **无需**在服务器上安装 Chrome/Chromium/Playwright（前端在用户端浏览器运行；服务端 PDF 渲染基于 `pymupdf` / `pypdfium2` + `opencv-python-headless`，无 X11/OpenGL 依赖）。
- Oracle 默认以 Thin 模式运行。Oracle 11.2 部署需要另行准备 Instant Client 19c，见 [Oracle Thick 部署与验证](#oracle-thick-部署与验证)。
- **无需**通过 `yum`/`apt` 安装 `libgomp1`（离线包已在 `backend/vendor/syslibs/x86_64/libgomp.so.1` 自带并在加载 PaddleOCR 前自动预加载，非 root 用户也可生效）。

### 3. 执行用户与权限约定

IntelliDiff 原生离线部署同时支持**有 root/sudo（systemd 托管）**与**无 root/sudo（普通业务账号 + `nohup` 后台托管）**两种模式（默认部署目录统一为 `/idiff`、服务名为 `idiff.service`；存量 `/civs` 实例迁移请见[第十二节](#十二现有内网实例从-civs-安全迁移至-idiff-操作方案)）：

| 模式 | 执行账号 | 默认部署目录 | 服务管理方式 | 是否需要管理员配合 |
|---|---|---|---|---|
| 生产推荐（有 root/sudo） | `root` 或具备 `sudo` 权限账号 | `/idiff` | `bash deploy/offline-service.sh {start\|restart\|deploy}`（`systemd` 单元 `idiff.service`） | 仅需 DBA 配合主库 DDL 及运维开放端口 |
| 非 root 业务账号模式 | 普通应用账号（如 `ruiapp`） | `/home/ruiapp/idiff`（或业务用户可写目录） | `bash deploy/offline-nohup.sh {start\|stop\|restart\|status\|logs}` | **无需 root 即可安装 Python/wheels/OCR 并启动服务**；仅在缺少系统级 `libaio`/`libnsl`（Oracle Thick）或需开防火墙端口时联系管理员 |

> **说明**：离线包内置 `Python 3.11.18` 与 `backend/vendor/syslibs/x86_64/libgomp.so.1`，非 root 用户解压至自有目录即可直接执行 `./deploy/offline-install.sh` 完成离线安装。

---

## 二、离线部署包结构说明

本版本提供两类离线压缩包（均**不包含** Docker/Compose 文件、Windows wheel、真实保单 PDF、`.env` 凭据或 `.data` 本地数据）：

1. **完整离线部署包**：`idiff-1.1.0-rc.1-linux-x86_64-offline-full.tar.gz`（及 `.sha256`），用于首次安装或完整重建，包含内置 Python 3.11.18、99 个 Linux x86_64 wheel、PP-OCRv4 模型、`libgomp.so.1`、前端 `dist/` 及全部脚本和文档。
2. **增量升级包**：`idiff-1.1.0-rc.1-linux-x86_64-offline-upgrade.tar.gz`（及 `.sha256`），用于已有内网实例升级，仅包含变动的前后端运行产物、Alembic 迁移、脚本、手册、`.env.example`、`BUILD_MANIFEST.json`、`UPGRADE_MANIFEST.json` 与 `SHA256SUMS`，不触碰目标机 `.env`、`.data/`、OCR 模型与 `backend/.venv`。`UPGRADE_MANIFEST.json` 的 `replacedPaths` 与 `deploy/offline-upgrade.sh` / `offline-rollback.sh` 备份替换清单严格一致（含 `docs`、`.env.example`、`BUILD_MANIFEST.json`、`UPGRADE_MANIFEST.json`）。

> **Phase 2–4 多格式引擎离线依赖与打包审计说明**：新增的 `text_v1`（TXT）、`structured_v1`（JSON/XML/YAML/CSV）、`image_v1`（图片）、`markdown_v1`（Markdown）、`code_v1`（多语言代码）与资源守卫（`resource_guard.py`）全部以 **Python 3.11 标准库为核心**，**零新增必选 Linux wheel 依赖**；前端 `dist/index.html` 与本地字体表经打包脚本硬校验**零外网 CDN 引用**（`dist/tesseract/worker.min.js` 内部保留上游库默认字符串但运行时已由前端显式覆盖指向站内 `/tesseract/` 路径）。离线包内置的 `Pillow`、`opencv-python-headless` 与 `PyYAML` 会被引擎自动检测并用于加速/扩展。

解压完整部署包后，核心目录结构如下：

```text
idiff-linux-x86_64-offline-full/
├── dist/                          # 前端预构建产物（零外网 CDN 引用）
│   ├── assets/                    # 打包后的 JS/CSS 与本地图片资源
│   ├── fonts/                     # 7 套全量自托管字体（汇文明朝体、源云明体、EB Garamond、Inter、Geist Mono、Noto Sans/Serif SC）
│   ├── pdfjs/                     # pdf.worker.min.mjs、169 个 cmaps、16 个 standard_fonts
│   ├── tesseract/                 # 浏览器端纯图兜底 OCR（worker.min.js、3 套 WASM 核心、chi_sim/eng 语言包）
│   └── index.html                 # 仅引用站内相对路径，零外链
├── backend/
│   ├── app/                       # FastAPI 后端源码及内置提示词模板（prompts/）
│   ├── alembic/ & alembic.ini     # Alembic 迁移脚本
│   ├── pyproject.toml             # 依赖清单（含 scipy、pymupdf、opencv-python-headless 等）
│   └── vendor/
│       ├── wheels/                # Linux x86_64 (cp311) 离线 wheel，实际数量见 RELEASE.json
│       ├── paddleocr/             # PP-OCRv4 det / rec / cls 离线模型 + ppocr_keys_v1.txt（运行时不联网下载）
│       └── syslibs/x86_64/        # 自带 libgomp.so.1（最小化服务器缺失时后端自动预加载，无需 root）
├── vendor/
│   └── python-3.11.18-linux-x86_64.tar.gz  # 内置独立 Python 3.11.18 运行时（含 pip/setuptools）
├── docs/
│   ├── mysql-schema.sql           # 全新部署完整 MySQL 8.0+ 建表脚本（含 4 角色 RBAC、users.email、report_push_logs）
│   ├── mysql-migration-v2.sql     # 存量库幂等增量升级脚本（基线 v2）
│   ├── mysql-migration-v2-rollback.sql  # v2 增量回滚脚本
│   ├── mysql-migration-v2.1-users-org-rbac.sql       # 存量库幂等增量升级脚本（v2.1 / Alembic 20261222_0010：org_name/is_active/4 角色 RBAC）
│   ├── mysql-migration-v2.2-users-email-report-push.sql  # 存量库幂等增量升级脚本（v2.2 / Alembic 20261222_0011：users.email/report_push_logs）
│   ├── mysql-migration-v3.sql     # 存量库幂等增量升级脚本（v3 / Alembic 0004→0009，含台账排序索引与 schedule_time 扩容）
│   ├── mysql-migration-v3-rollback.sql  # v3 安全回滚脚本
│   ├── core-fields-reference.md   # 电子保单（16 项）与产品说明书（10 项）核心字段对照矩阵规范
│   ├── OFFLINE_VERIFICATION_REPORT.md  # 离线验证记录
│   └── DEPLOY_OFFLINE_LINUX.md    # 本部署手册
├── scripts/
│   ├── doctor.py                  # 启动前/后离线环境诊断脚本（输出脱敏报告）
│   ├── doctor_diagnose.py          # 本机、应用、AI 与内网集成分组探针
│   ├── ocr_smoke_test.py          # OCR 冒烟测试（屏蔽用户缓存与网络，验证仅靠包内模型识别）
│   ├── verify_manual_batch_rerun.py  # 零依赖内网手动跑批连续 3 次同窗口全量重跑验收脚本
│   ├── verify_document_ai_intranet.py  # 内网 Document AI 分阶段受控验收脚本（--dry-run / 共享单并发锁）
│   ├── verify_intranet_linux_mysql.py  # 麒麟 Linux POSIX fcntl.flock、0700 权限与 MySQL 并发实机验收脚本
│   ├── collect_paddle_contract_evidence.py  # 10.154.0.54 真实 Paddle API 契约与宿主机规格只读取证脚本（零推理默认安全）
│   ├── profile_paddle_cpu_bottleneck.sh  # 模型机 Layer 1/2 只读 CPU/线程/cgroup 诊断脚本
│   └── migrate_sqlite_to_mysql.py # 历史 SQLite 数据幂等迁入 MySQL 工具
├── deploy/
│   ├── offline-install.sh         # 一键离线安装脚本（含 glibc 检查、venv、依赖、OCR 栈安装与冒烟测试）
│   ├── offline-upgrade.sh         # 增量升级脚本（校验 SHA256SUMS、自动备份旧文件、不触碰 .env/.data）
│   ├── offline-rollback.sh        # 增量升级一键回滚脚本（按 STAMP 恢复旧运行文件）
│   ├── offline-nohup.sh           # 非 root / 无 systemd 环境后台运维脚本（start/stop/restart/status/logs）
│   ├── install-ocr-offline.sh     # PaddleOCR 离线栈安装 + 冒烟测试（--no-index --no-deps，固定版本）
│   ├── ocr-requirements-linux.txt # PaddleOCR 离线栈 29 个固定版本清单
│   ├── rapidocr-requirements-linux.txt  # RapidOCR (ONNXRuntime) 兜底引擎 7 个固定版本清单
│   ├── offline-verify.sh          # 一键接口、零外链、7 套字体与离线资源自检脚本
│   ├── nginx.conf                 # Docker 用 Nginx 参考配置（宿主机部署请使用本文第七节配置）
│   ├── offline-service.sh         # 注册、启动、重启及带健康检查的离线安装
│   ├── service-port.py            # Linux 监听归属、端口释放与 API 就绪检查
│   ├── idiff.service              # systemd 托管单元模板文件（部署时注册为 idiff.service）
│   └── env.example                # 完整环境变量参考示例
├── .env.example                   # 根目录环境变量模板
├── start.sh                       # 统一启动脚本（自动读取 .env，优先使用内置 Python 与离线 wheel）
└── DEPLOY_OFFLINE_LINUX.md        # 根目录副本
```

---

## 三、阶段 A：部署包准备（在开发机 / 准备机执行）

> **网络标记**：
> - 若仓库中已有齐全的 `backend/vendor/wheels/`（99 个 `.whl`，详见 `docs/audit/OFFLINE_DEPENDENCIES_MANIFEST.json`）、`backend/vendor/paddleocr/`、`backend/vendor/syslibs/x86_64/libgomp.so.1`、`backend/vendor/python-3.11.18-linux-x86_64.tar.gz`（或 `offline_wheels/python-3.11.18-linux-x86_64.tar.gz`）与 `node_modules/`，重新构建与打包**可完全离线**完成。
> - 若在全新克隆的仓库中首次补齐 wheel / Python 归档 / npm 依赖，则该准备步骤**【需要联网】**（仅在准备机执行，绝不在离线目标服务器上执行）。

### 1. 【按需联网】确认准备机离线素材齐全

在仓库根目录确认以下目录/文件存在且完整：
- `node_modules/`（如缺失需在准备机联网执行 `npm ci`）
- `backend/vendor/python-3.11.18-linux-x86_64.tar.gz`（或 `offline_wheels/python-3.11.18-linux-x86_64.tar.gz`，Linux x86_64 standalone Python 3.11.18）
- `backend/vendor/wheels/*.whl`（Linux x86_64 `cp311`，覆盖核心、`[dev,mysql,s3,oracle,batch,pdf]` 和 OCR 两份固定依赖清单）
- `backend/vendor/paddleocr/{det,rec,cls}/inference.pd{model,iparams}` 与 `ppocr_keys_v1.txt`
- `backend/vendor/syslibs/x86_64/libgomp.so.1`

### 2. 【准备机】生成最新全量部署包与增量升级包

> **执行用户**：普通开发/构建用户（无需 root）；**前置条件**：准备机已安装 Python 3.11+ 和 Node.js 22+（若已提前 `npm run build` 生成最新 `dist/`，可加 `--skip-build`）。

```bash
# 在仓库根目录执行（自动构建前端、校验零外链、校验 99 个 Linux wheel 与 OCR 模型、剔除 Docker 文件、统一 LF 换行，同时产出全量包与增量升级包）
python3 scripts/build_idiff_offline_packages.py
```

如已在准备机完成 `npm run build`，可跳过前端重构建直接打包：

```bash
python3 scripts/build_idiff_offline_packages.py --skip-build
```

产物位于 `dist-offline/`：
- `dist-offline/idiff-1.0.0-linux-x86_64-offline-full.tar.gz` 与 `.sha256`（完整离线部署包）
- `dist-offline/idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz` 与 `.sha256`（增量升级包）

> **打包硬守卫**：脚本在打包前自动拦截任何外网 CDN 引用、Windows/macOS wheel、Docker/Compose 文件、`.env`、`.data/`、真实 `.pdf` 及缺失的 OCR 模型/`libgomp.so.1`，同时强制将所有 `.sh` 转为 Unix LF 并赋权 `0755`，生成 `BUILD_MANIFEST.json`、`RELEASE.json` 与完整 `SHA256SUMS`。

### 3. 部署方式说明（非容器化）

公司内网统一采用上述**传统 Linux 原生离线压缩包部署**，**不使用 Docker、Docker Compose、容器镜像或 CI/CD**。仓库中保留的历史 Docker 文件仅供本地参考，不会打包进入内网部署压缩包。

---

## 四、阶段 B：上传并校验离线包

将 `idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（首装）或 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（存量增量升级）和同名 `.sha256` 文件上传到目标机。使用新目录进行首装或验收。已有生产实例按第九节备份和升级。

```bash
cd /home/ruiapp
sha256sum -c idiff-1.0.0-linux-x86_64-offline-full.tar.gz.sha256
install -d /idiff
tar -xzf idiff-1.0.0-linux-x86_64-offline-full.tar.gz -C /idiff --strip-components=1
cd /idiff
sha256sum --check --strict --quiet SHA256SUMS
cat RELEASE.json
```

包内包含应用、静态站点、Linux Python、离线 wheels、OCR 模型和运维脚本。部署环境的 `.env`、本地数据与真实保单文件由所在环境单独管理。

## 五、阶段 C：完全离线安装依赖与环境配置（目标服务器）

### 1. 【完全离线】一键安装 Python 运行时、后端依赖与 PaddleOCR 栈

> **执行用户**：`root`；**前置条件**：当前目录为 `/idiff`。

```bash
cd /idiff
./deploy/offline-install.sh
```

脚本全程使用 `--no-index --no-build-isolation` / `--no-index --no-deps`，**零网络请求**，依次自动完成 5 步：
1. 校验 `dist/`（前端、7 套字体、PDF.js、Tesseract）与 SQL 脚本完整性；
2. 解压内置 `Python 3.11.18` 至 `/idiff/vendor/python/`，并校验 `glibc >= 2.27`；
3. 创建隔离虚拟环境 `/idiff/backend/.venv`；
4. 离线安装核心、批量、MySQL、S3、Oracle 和 PDF 依赖。随后按固定清单安装两套 OCR 引擎并执行限时推理冒烟。支持 AVX 时优先验证 PaddleOCR，无 AVX 或 PaddleOCR 冒烟失败时验证 RapidOCR。两套引擎均使用包内模型。
5. 若尚无 `.env`，自动从 `.env.example` 生成并写入 `OFFLINE_MODE=1`、`SKIP_BUILD=1`，最后校验全部核心模块导入并运行 `scripts/doctor.py post`。

> **注意事项**：
> - 默认使用包内 `vendor/python/bin/python3`（CPython 3.11.18），与所有 `cp311` wheel 严格匹配。**不要**设置 `USE_SYSTEM_PYTHON=1`，除非确认系统自带的是 Python 3.11。
> - 如需重新创建虚拟环境（例如升级版本后清理旧包），执行：`REBUILD_VENV=1 ./deploy/offline-install.sh`。

### 2. 【完全离线】配置环境变量 `/idiff/.env`

> **执行用户**：`root`；修改后建议设置 `chmod 600 /idiff/.env` 保护密钥。

```bash
cd /idiff
vi .env
chmod 600 .env
```

按实际场景核对并填写以下关键配置项：

```dotenv
# === 1. 离线运行与服务监听（offline-install.sh 已默认写入前两项） ===
OFFLINE_MODE=1
SKIP_BUILD=1
HOST_ADDRESS=0.0.0.0
PORT=8011

# === 2. 应用主数据库配置（二选一：决定系统把比对任务、差异记录、验收台账存在哪里） ===
# 方案 A（生产推荐）：内网 MySQL 8.0+ 主库。地址、库名和账号以现有部署记录为准。
# 注意：密码中若包含 % 需 URL 编码为 %25（例如 %%% 写成 %25%25%25）
DATABASE_URL="mysql+pymysql://verify:CHANGE_ME@10.0.141.83:3306/ppf?charset=utf8mb4"
# 方案 B（无 MySQL 单机验证时使用）：内置本地 SQLite（注意 Linux 绝对路径为四斜杠 sqlite+pysqlite:////...）
# DATABASE_URL="sqlite+pysqlite:////idiff/.data/print_platform.db"

# === 3. 初始管理员账号（首次启动自动创建，请按需修改） ===
BOOTSTRAP_ADMIN_USERNAME="linbowen"
BOOTSTRAP_ADMIN_PASSWORD=""
BOOTSTRAP_ADMIN_EMAIL="linbowen@ruiinsurance.com"
BOOTSTRAP_ADMIN_ORG_NAME="总公司"

# === 4. 本地文件存储与性能参数（均按需自动建目录） ===
STATIC_DIR="/idiff/dist"
PDF_COMPARE_DIR="/idiff/.data/pdf-compare"
EVIDENCE_DIR="/idiff/.data/evidence"
DOWNLOADED_QINGCLOUD_PDF_DIR="/idiff/.data/qingcloud-pdfs"
DOWNLOADED_NEW_PDF_DIR="/idiff/.data/new-pdfs"
OLD_CONTRACT_DIR="/tmp/pdf"
COMPARE_USE_SUBPROCESS="true"
COMPARE_TASK_TIMEOUT_SECONDS="480"
COMPARE_TIMEOUT_PER_SCAN_PAGE_SECONDS="8"
COMPARE_TIMEOUT_MAX_SECONDS="2400"
BATCH_ITEM_TIMEOUT_SECONDS="480"
BATCH_ITEM_TIMEOUT_PER_EXTRA_PAGE_SECONDS="3"
BATCH_ITEM_TIMEOUT_PER_SCAN_PAGE_SECONDS="8"
BATCH_ITEM_TIMEOUT_MAX_SECONDS="2400"
COMPARE_MAX_PAGES="300"
# 根据服务器 CPU 核数与并发度显式设置（避免被 OMP_NUM_THREADS=1 限速）
PADDLE_OCR_CPU_THREADS="4"

# === 5. 青云对象存储（S3 兼容，批量扫描基准/目标 PDF 依赖以下配置） ===
S3_ENDPOINT_URL="https://s3zjqstest.ruiinsurance.com"
S3_REGION="bjt"
S3_ACCESS_KEY_ID=""
S3_SECRET_ACCESS_KEY=""
S3_BUCKET="dispatchdiffservice"
S3_PREFIX="pdf-verify/"
S3_QINGCLOUD_SCAN_ROOT="print-verify/inbound/new-pdf/"
S3_NEW_PDF_ROOT="pdf/"
S3_OLD_PDF_ROOT="pdf/old/"
S3_FORCE_PATH_STYLE="true"
S3_UPLOAD_RESULT_JSON="true"

# === 6. 打印商电子保单来源（本地只读目录；原 Oracle 查询已注释停用） ===
# 打印平台 PDF 保持青云对象存储获取不变；打印商 PDF 直接从部署服务器本地目录读取 {保单号}.pdf
BATCH_PIPELINE_MODE="qingcloud_local"
BATCH_CRON="30 11,16 * * *"
BATCH_SCHEDULE_INTERVAL_MINUTES="1440"
BATCH_TIMEZONE="Asia/Shanghai"
# 部署服务器 10.154.0.73 默认目录 /home/ruiapp/rzpdf（支持根目录平铺及任意日期/业务子目录递归检索、.pdf/.PDF 与标准化保单号精确配对），请确保服务运行用户对该目录及全部子目录具有读权限；如实际落地目录不同（如 /home/ruiapp/rzapp），请以实际目录为准修改此处
VENDOR_PDF_DIR="/home/ruiapp/rzpdf"
# [已注释停用 - 2026-12-16] 原 Oracle 查询配置保留以便后续恢复：
# BATCH_PIPELINE_MODE="qingcloud_oracle"
# ORACLE_CLIENT_MODE="thin"
# ORACLE_HOST="10.0.15.115"
# ORACLE_PORT="1521"
# ORACLE_SERVICE_NAME="dev4"
# ORACLE_USER="<ORACLE_USER>"
# ORACLE_PASSWORD=""
# ORACLE_SCHEMA="PUBDATA"
# ORACLE_TABLE="PUB_EMAIL_SEND"
# ORACLE_POLICY_NO_COLUMN="BUSINESS_NO"
# ORACLE_EDOR_URL_COLUMN="EDOR_URL"
# 兼容部署可显式选择 qingcloud_mysql，并配置独立 PUB_EMAIL_MYSQL_URL。
# 仅经确认业务表确实位于主库的兼容部署可设 PUB_EMAIL_USE_APP_DB=true。
PUB_EMAIL_USE_APP_DB=false

# === 7. 可选私有化 AI 基座（内网瑞博士 AI 场景接口，留空不影响 PDF 比对与 OCR） ===
# 支持填写裸地址 http://10.0.131.90（后端自动补全 /api/domain/call/ 与 /api/getToken）
# MODEL_BASE_URL="http://10.0.131.90/api/domain/call/"
# MODEL_TOKEN_URL="http://10.0.131.90/api/getToken"
# MODEL_DOMAIN_AUDIT="<已发布核心矩阵提示词的文本场景 domainCode>"
# MODEL_VERSION="1.0"
# MODEL_APP_ID="rizecore-aip"
# MODEL_CLIENT_KEY=""
# MODEL_CLIENT_SEC=""
# MODEL_USER_INFO='{"userId":1,"appId":"rizecore-aip","businessId":1,"orgId":1,"channelId":1}'
# 调用场景接口时默认仅发送 token Header（不附带 appId Header）；若个别网关要求携带 appId Header 可设为 true
MODEL_SEND_APP_ID_HEADER="false"
# AI 场景接口超时秒数（默认 30，上限 120）
# MODEL_TIMEOUT_SECONDS="30"

# === 8. Phase 0–3 安全治理与 OCR/S3/数据库运行参数 ===
# 禁止生产启动时隐式自动执行 DDL，须由 DBA 审批后通过 Alembic 迁移
DATABASE_AUTO_MIGRATE="false"
# PaddleOCR 文本检测最大边长（按 Roadmap / O1 契约恢复为 2000）
OCR_DET_MAX_SIDE_LEN="2000"
# SMTP / 敏感凭据 AES-256-GCM 加密主密钥（须由安全运维提供 32 字节 Base64 密钥，严禁使用示例值）
# SECRET_ENCRYPTION_KEY=""
# SECRET_ENCRYPTION_KID="k1"
# SSRF 下载域名白名单（逗号分隔；未配置时按 Fail-Closed 拦截内网/环回/元数据地址）
# PDF_DOWNLOAD_ALLOWED_DOMAINS=""
# HTTPS 场景下开启 Secure Cookie（纯内网 HTTP 入口可设为 false）
COOKIE_SECURE="false"
# S3 代理绕过与 TLS 校验（私有 CA 证书路径按实际内网配置）
S3_BYPASS_PROXY="true"
S3_VERIFY_SSL="true"
# S3_CA_BUNDLE="/etc/pki/tls/certs/ca-bundle.crt"
```

> **说明**：`start.sh` 在脚本开头即自动加载 `.env`（且命令行显式传入的环境变量优先级更高），并会自动创建 `.data/diagnostics` 等本地目录；`PDF_COMPARE_DIR`、`EVIDENCE_DIR`、`DOWNLOADED_NEW_PDF_DIR` 均由应用在写入时自动创建。

### Oracle Thick 部署与验证

批量任务报 `DPY-3010` 时，先核对实际连接的 Oracle 实例及补丁版本。对于兼容的 Oracle 11.2 实例，选与后端 Python 架构匹配的 [Oracle Instant Client 19c Basic](https://www.oracle.com/database/technologies/instant-client/linux-x86-64-downloads.html)。目标版本和客户端的组合以 [Oracle 客户端兼容性说明](https://python-oracledb.readthedocs.io/en/stable/user_guide/installation.html#supported-oracle-database-versions) 为准。

**Linux 宿主机（包括麒麟 V10 x86_64）**

将 Basic ZIP 和同名 `.sha256` 文件一起传入，例如放在 `/root/oracle-offline/`。校验文件使用 Oracle 下载页公布的 SHA256，内容为「64 位十六进制摘要、两个空格、ZIP 文件名」。ZIP 和校验文件独立于应用离线包传输。

已安装支持 Thick 的版本时，从 `/idiff` 执行以下命令。补发脚本时，把 `deploy/install-oracle-thick.py` 放入现有安装目录的 `deploy/`。文件名示例用 19.33，部署其他 19c 补丁时替换为实际 ZIP 路径。

```bash
cd /idiff
ZIP=/home/ruiapp/instantclient-basic-linux.x64-19.33.0.0.0dbru.zip
backend/.venv/bin/python deploy/install-oracle-thick.py "$ZIP"
backend/.venv/bin/python scripts/doctor.py diagnose --check oracle --env-file .env
```

脚本校验 ZIP、解压至 `/opt/oracle/instantclient_19_<补丁号>`、用 `ldd` 检查依赖，并注册系统加载路径。实际加载指定 19c 客户端成功后，才会将 `.env` 中的 `ORACLE_CLIENT_MODE` 改成 `thick` 并清空 `ORACLE_LIB_DIR`。重复执行同一版本可复用客户端目录。缺少 `unzip`、`libaio.so.1` 或 `libnsl.so.1` 时，从与目标机匹配的麒麟 V10 安装介质或内部软件源准备对应 RPM 及依赖，装好后重试。 [Linux 客户端运行库说明](https://python-oracledb.readthedocs.io/en/stable/user_guide/installation.html#oracle-instant-client-zip-files)

报 `libnsl.so.1 => not found` 时，使用麒麟媒体仓库查询提供者。将 `kylin-local` 换成实际仓库 ID，再执行下列命令。

```bash
sudo yum --disablerepo='*' --enablerepo=kylin-local provides 'libnsl.so.1()(64bit)'
sudo yum --disablerepo='*' --enablerepo=kylin-local install 'libnsl.so.1()(64bit)'
```

诊断显示 `PASS oracle.login ... (mode=thick)` 和 `PASS oracle.table` 后，执行 `bash deploy/offline-service.sh restart`，等待服务通过健康检查，再续跑失败批次。

首装或整包升级时，可把 ZIP 路径传给现有一键部署命令。该参数会在安装依赖后执行上面同一个安装脚本，然后由部署流程启动服务。

```bash
cd /idiff
ORACLE_INSTANT_CLIENT_ZIP=/root/oracle-offline/instantclient-basic-linux.x64-19.33.0.0.0dbru.zip \
  bash deploy/offline-install.sh --deploy
backend/.venv/bin/python scripts/doctor.py diagnose --check oracle --env-file .env
```

**Docker Compose**

在 Docker 宿主机解压 Linux 版 19c Basic，在 `.env` 中设置 `ORACLE_INSTANT_CLIENT_HOST_DIR=/opt/oracle/instantclient_19`。同时使用基础文件和 Thick 覆盖文件。覆盖文件会为 API 镜像安装 `libaio` 运行库、将客户端目录只读挂入容器，并配置容器内的动态库搜索路径。

```bash
compose_thick() {
  docker compose --env-file .env -f deploy/docker-compose.yml \
    -f deploy/docker-compose.oracle-thick.yml "$@"
}

# 联网准备机构建并导出 API 镜像
compose_thick build api
docker save -o print-platform-oracle-api.tar print-platform-api:oracle-thick

# 离线目标机加载镜像并更新 API 容器
docker load -i print-platform-oracle-api.tar
compose_thick up -d --no-build --pull never api
compose_thick exec -T api python /app/doctor.py diagnose --root /app --check oracle
```

**验收与排错**

- 确认 `oracle.login` 显示 `mode=thick`，且 `oracle.table` 通过。再用 `--policy-file` 和授权保单验证目标 PDF 查询，然后续跑原失败批次。完整步骤见 [内网验收清单](INTRANET_ACCEPTANCE_1.0.0.md)。
- `DPI-1047` 表示客户端动态库加载失败。检查架构、目录权限、加载路径和依赖。Docker 场景在 API 容器内运行 `ldd /opt/oracle/instantclient/libclntsh.so.19.1` 排查。
- 使用自定义 `ORACLE_DSN` 时，Thick 由 Oracle Net 解析连接串。需要控制连接超时时，在连接描述符或 TNS 别名中配置 `TRANSPORT_CONNECT_TIMEOUT`。应用生成的连接串会使用 `ORACLE_CONNECT_TIMEOUT_SECONDS`。

---

## 六、阶段 D：数据库初始化或增量升级（完全离线）

> **执行用户**：具备目标 MySQL 库 DDL 权限的操作员（使用内网 `mysql` 客户端）。

### 场景 A：全新空 MySQL 8.0+ 数据库（生产首装）

> **注意**：`docs/mysql-schema.sql` 默认创建并使用库名 `print_platform`，同时已包含全部 22 张业务/治理表、`pp_schema_meta`（`schema_release=2026.12.09.h1`）以及 `alembic_version=20261222_0011`。若生产库名使用 `ppf` 等自定义名称，请在导入前先替换脚本顶部的 `CREATE DATABASE` / `USE` 语句，并确保 `.env` 中 `DATABASE_URL` 库名一致。**不要**在导入 `mysql-schema.sql` 后重复执行 `alembic upgrade head`（`20261116_0001` 初始迁移无 `IF NOT EXISTS`），改用 `doctor.py diagnose --check mysql` 只读验证即可。

```bash
cd /idiff
mysql -h 127.0.0.1 -P 3306 -u root -p < docs/mysql-schema.sql
# 仅只读验证架构兼容性与当前 Alembic 版本（应返回 20261222_0011）
backend/.venv/bin/python scripts/doctor.py diagnose --check mysql --env-file .env
cd /idiff/backend
.venv/bin/python -m alembic current
```

建议为应用创建最小权限业务账号（示例）：

```bash
mysql -h 127.0.0.1 -P 3306 -u root -p -e "
CREATE USER IF NOT EXISTS 'print_user'@'%' IDENTIFIED BY 'CHANGE_STRONG_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX ON print_platform.* TO 'print_user'@'%';
FLUSH PRIVILEGES;
"
```

### 场景 B：已有库 `ppf`（已跑过初始建表 SQL，保留数据增量升级）

`docs/mysql-migration-v2.sql` 面向**存量库 ppf**：不建库、不删表；缺表才建、缺列/索引才补。库名校验失败会 `SIGNAL` 中止。

1. **先做逻辑备份（强烈推荐）**：

```bash
mysqldump --single-transaction --routines --triggers -h 127.0.0.1 -P 3306 -u root -p ppf > /idiff/backup_before_v2_$(date +%Y%m%d_%H%M%S).sql
```

2. **执行幂等增量迁移 SQL**（可安全重复执行，不删表、不删数据）：

```bash
cd /idiff
mysql -h 127.0.0.1 -P 3306 -u root -p ppf < docs/mysql-migration-v2.sql
```

3. **启动前复核架构**。使用发布包的 `doctor.py diagnose --check mysql` 检查登录和架构版本。默认 `DATABASE_AUTO_MIGRATE=false` 时启动会校验已部署的 MySQL 架构，迁移由 DBA 按该版本的 SQL 完成。

4. **如需回滚**：仅支持用升级前 `mysqldump` 全量恢复。`docs/mysql-migration-v2-rollback.sql` **故意不执行 DROP COLUMN**；执行该文件只会输出备份恢复指引。
### 场景 B-2：Alembic 统一迁移链（`20261116_0001` → `20261222_0011`，或等效按序执行 `v3` → `v2.1` → `v2.2`）

> **DBA 升级指引**：
> - 若内网存量 MySQL `ppf` 库此前仅执行过 `mysql-schema.sql` 或 `mysql-migration-v2.sql`，强烈推荐备份后**按序执行**幂等增量脚本（零 DROP / 零数据丢失，均自动同步 `alembic_version`）：
>   1. `docs/mysql-migration-v3.sql`（`20261213_0004` → `20261217_0009`：补齐 `v31_contract_json`、`service_accounts`、`distributed_locks`、`notification_outbox`、`ai_invocation_logs`、`legal_holds`、`file_cleanup_audits`、`compare_tasks`、台账排序索引及 `schedule_time VARCHAR(64)` 默认 `11:30,16:30` / `1440`）
>   2. `docs/mysql-migration-v2.1-users-org-rbac.sql`（`20261222_0010`：新增 `users.org_name`、`users.is_active`、`ix_users_org_name`，统一 4 角色 RBAC 注释并将 `linbowen` 置为 `总公司` 管理员）
>   3. `docs/mysql-migration-v2.2-users-email-report-push.sql`（`20261222_0011`：新增必填唯一列 `users.email` 与 `ux_users_email`、绑定 `linbowen@ruiinsurance.com` 并回填存量空邮箱，新增 `report_push_logs` 表）
> - 也可经 DBA 审批直接执行 `alembic upgrade head`（`0004`–`0011` 均已全幂等）。
> - `20261217_0009` 为 `verification_records` 新增 `ix_verification_records_created_at` 与 `ix_verification_records_deleted_created` 复合索引，配合应用层两阶段 ID-first 分页彻底根治 MySQL 8.0 验收台账 `errno 1038 (Out of sort memory)`。
> - **回滚提示**：`docs/mysql-migration-v3-rollback.sql` 仅安全移除 `20261217_0009` 新增索引；对于 `v2.1`/`v2.2`（`20261222_0010`/`20261222_0011`），如已写入生产数据，优先使用升级前 `mysqldump` 全量备份恢复，切勿直接执行破坏性 `alembic downgrade`（会删除 `report_push_logs` 表及 `users.email`/`org_name`/`is_active` 列）。

> **强制红线**：
> - IntelliDiff Alembic 迁移**仅作用于应用自身主库（MySQL）**，**严禁**对外部 Oracle 或外部 MySQL 业务数据源执行任何 DDL/DML 或 Alembic 命令。
> - 生产库执行 `alembic upgrade` 前，须由 DBA 先运行 `backend/.venv/bin/python scripts/doctor.py diagnose --env-file .env --check mysql` 及只读表结构核对，并按 `docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` 完成审批与 `mysqldump` 备份。
> - 其中 `20261213_0007` 创建 `ai_invocation_logs`（AI 基座调用持久化台账）等表，`20261214_0008` 创建 `compare_tasks`（多格式统一比对任务表）。

```bash
cd /idiff/backend
# 1) 只读查看当前迁移状态（不修改库）
.venv/bin/python -m alembic current
.venv/bin/python -m alembic heads
# 2) 离线导出待执行 DDL SQL 供 DBA 审核
.venv/bin/python -m alembic upgrade head --sql > /tmp/idiff_alembic_head.sql
# 3) 获 DBA 书面批准并完成 mysqldump 备份后执行升级
# .venv/bin/python -m alembic upgrade head
```

### 场景 C：无 MySQL 的纯离线单机验证（SQLite）

无需手工建库。在 `.env` 中配置（注意 Linux 绝对路径为四斜杠）：

```dotenv
DATABASE_URL="sqlite+pysqlite:////idiff/.data/print_platform.db"
```

应用启动时 `ensure_schema()` 会自动建表并开启 WAL 模式。后续若切换回 MySQL，可用自带工具幂等迁移历史数据：

```bash
cd /idiff
backend/.venv/bin/python scripts/migrate_sqlite_to_mysql.py \
  --sqlite .data/print_platform.db \
  --mysql "mysql+pymysql://print_user:CHANGE_STRONG_PASSWORD@127.0.0.1:3306/print_platform?charset=utf8mb4"
```

---

## 七、阶段 E：服务启动与 Nginx 反向代理（完全离线）

### 1. 启动前只检不启（推荐）

> **执行用户**：`root`

```bash
cd /idiff
./start.sh --check
```

确认输出 `诊断结论：可启动` 且 `检测完成，未启动服务。`。

### 2. 前台试启动验证

```bash
cd /idiff
./start.sh
```

若 `.env` 未设置监听地址/端口，也可通过命令行临时覆盖：

```bash
OFFLINE_MODE=1 SKIP_BUILD=1 HOST_ADDRESS=0.0.0.0 PORT=8011 ./start.sh
```

看到 `Uvicorn running on http://0.0.0.0:8011` 后，新开终端完成第八节健康检查，确认无误后 `Ctrl+C` 停止前台进程，再切换为 `systemd` 托管。

> **重要提示**：直接运行 `./start.sh` 属于**前台启动**，附属于当前 SSH 终端会话。一旦关闭 SSH 窗口，前台进程会被系统自动终止。生产环境务必按下方第 3 步切换为 `systemd` 后台常驻服务 `idiff`（或第 3.2 节 `offline-nohup.sh`）。

### 3. 注册为 systemd 后台常驻服务 `idiff`（生产推荐）

完成 `/idiff/.env` 配置和数据库准备后，以 root 执行：

```bash
cd /idiff
bash deploy/offline-service.sh start
```

首次运行会按当前部署路径注册 `idiff.service`。已有单元和 drop-in 会保留；若生效的 `WorkingDirectory` 或 `ExecStart` 指向其他安装目录，脚本会中止并提示核对。确认旧目录和旧服务后再按第九节切换。

重复执行 `start` 会复用健康的、已由 `idiff.service` 管理的实例。把已经解压并配置好的目录安装或升级到同一实例时，可执行 `./deploy/offline-install.sh --deploy`，将停止、释放端口、离线依赖安装、启动和健康检查串起来。该命令不会解压应用整包或执行数据库迁移。只改 `.env` 时使用 `bash deploy/offline-service.sh restart`。

所有命令都以监听进程归属明确且 `/api/v1/health` 返回 `data.ok=true` 为启动成功标准。`systemctl status` 显示 `active (running)` 时，应用可能仍在初始化。应用就绪后继续执行第八节的全量离线验收。

### 3.2 非 root / 无 systemd 环境后台常驻运行（`nohup` 模式）

若部署账号无 `root`/`sudo` 权限，或服务器不使用 `systemd`，可使用内置 `deploy/offline-nohup.sh` 管理后台进程（PID 与日志位于 `.data/diagnostics/`）：

```bash
cd /home/ruiapp/idiff   # 替换为实际部署目录
bash deploy/offline-nohup.sh start
bash deploy/offline-nohup.sh status
bash deploy/offline-nohup.sh logs
bash deploy/offline-nohup.sh restart
bash deploy/offline-nohup.sh stop
```

### 4. 前置 Nginx 反向代理（可选，宿主机配置）

> **注意**：`deploy/nginx.conf` 中的 `http://api:8011` 与 `/usr/share/nginx/html` 为 Docker Compose 内部路径。宿主机部署若使用本机 Nginx，请按以下配置写入 `/etc/nginx/conf.d/idiff.conf`（`client_max_body_size 100m` 与 `540s` 超时已与后端 `COMPARE_TASK_TIMEOUT_SECONDS=480` 及 `PDF_DOWNLOAD_MAX_SIZE_MB=100` 对齐）：

```nginx
server {
  listen 80;
  server_name _;
  client_max_body_size 100m;

  location /api/ {
    proxy_pass http://127.0.0.1:8011;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_connect_timeout 30s;
    proxy_send_timeout 540s;
    proxy_read_timeout 540s;
  }

  # 自托管 7 套 WebFont（woff2）与 CSS
  location /fonts/ {
    root /idiff/dist;
    types {
      text/css css;
      font/woff2 woff2;
      font/woff woff;
      font/ttf ttf;
      font/otf otf;
    }
    add_header Cache-Control "public, max-age=31536000, immutable";
  }

  # 离线 Tesseract OCR worker / wasm.js / gzip 语言包
  location /tesseract/ {
    root /idiff/dist;
    types {
      application/javascript js mjs;
      application/wasm wasm;
      application/gzip gz;
    }
    add_header Cache-Control "public, max-age=86400";
  }

  # pdf.js ES module worker（必须返回 application/javascript）
  location ~* \.mjs$ {
    root /idiff/dist;
    types {
      application/javascript mjs;
    }
    add_header Cache-Control "no-cache";
  }

  location / {
    root /idiff/dist;
    try_files $uri $uri/ /index.html;
  }
}
```

校验并重载 Nginx（`root` / `sudo`）：

```bash
sudo nginx -t && sudo systemctl reload nginx
```

> **提示**：如不使用 Nginx，FastAPI 进程本身已在 `http://<服务器IP>:8011` 直接托管全部前端、字体、PDF.js、Tesseract 与 `/api/v1/*` 接口，且已在 `app/main.py` 内置 `.mjs`/`.wasm`/`.woff2` MIME 注册。

---

## 八、阶段 F：健康检查与上线验收（完全离线）

> **执行用户**：应用运行账号或 `root`

### 1. 一键离线接口、零外链与静态资源自检

```bash
cd /idiff
./deploy/offline-verify.sh http://127.0.0.1:8011
# 若经前置 Nginx 访问，同时再测一次 Nginx 入口：
# ./deploy/offline-verify.sh http://127.0.0.1:80
```

如果健康检查遇到连接被拒绝，验收脚本最多等待 120 秒。持续被拒绝时，核对监听地址和端口，并查看 `journalctl -u idiff -b -n 80 --no-pager` 与 `/idiff/.data/diagnostics/server.log`。健康接口返回 HTTP 错误时，验收直接失败并显示状态码。

验收通过标准：末尾输出 `OFFLINE_VERIFY_ALL_PASSED`，确认：
- `/api/v1/health` 返回 `200`（数据库连接正常）；
- 首页 `/` 返回 `200` 且零 `http://` / `https://` 外网引用；
- `/fonts/fonts.css`、全部 7 套字体子表及样本 `.woff2` 返回 `200`；
- `/pdfjs/pdf.worker.min.mjs`、`/tesseract/worker.min.js`、`/tesseract/core/tesseract-core-simd-lstm.wasm.js`、`chi_sim`/`eng` 语言包均返回 `200`。

### 2. API 健康状态与 OCR 冒烟复核

```bash
# 1) 查看数据库与服务健康详情
curl -fsS http://127.0.0.1:8011/api/v1/health; echo

# 2) 查看批量通道配置健康状态（需登录或按需查看）
curl -fsS http://127.0.0.1:8011/api/v1/batch/health; echo

# 3) 独立复验 PaddleOCR 离线推理（屏蔽 HOME/网络；关闭会 SIGILL 的 IR 融合）
cd /idiff
OCR_ENGINE_PREFERENCE=paddleocr FLAGS_use_mkldnn=0 FLAGS_enable_mkldnn=0 FLAGS_enable_ir_optim=0 PADDLE_OCR_DISABLE_MKLDNN=1 \
  backend/.venv/bin/python scripts/ocr_smoke_test.py --root /idiff
```

### 3. 内网集成验收

交接、逐项通过标准、证据与回滚按 [1.0.0+5a0f05a5e338 内网验收清单](INTRANET_ACCEPTANCE_1.0.0.md) 执行。该清单随源码分支交接，既有离线包可继续按其 SHA-256 独立校验。

按已授权的内网配置执行。服务、青云、Oracle、MySQL 与 AI 分组均独立报告。选择实际使用的跑批数据源；Oracle 模式也需要主库 MySQL。

```bash
cd /idiff
backend/.venv/bin/python scripts/doctor.py diagnose --check service --api-url http://127.0.0.1:8011
backend/.venv/bin/python scripts/doctor.py diagnose --check qingcloud --check oracle --check mysql --env-file .env
backend/.venv/bin/python scripts/doctor.py diagnose --check ai --env-file .env
backend/.venv/bin/python scripts/doctor.py diagnose --check policy --policy-file /secure/policy-number.txt --env-file .env
```

发布和配置 `MODEL_DOMAIN_AUDIT` 与 `MODEL_VERSION`（或 `MODEL_VERSION_AUDIT`）对应的文本场景后再执行 AI 检查。`doctor.py diagnose --check ai --env-file .env` 会逐段输出 `ai.dns`、`ai.tcp`、`ai.token`、`ai.contract` 及 `ai.hint`（遇 HTTP 401 时自动做请求头 A/B 排查）；也可在 Web 控制台「系统设置 → 系统诊断」点击「实测 AI 基座连通性」（调用 `POST /api/v1/governance/ai-probe`）并直接查看持久化 `ai_invocation_logs` 调用台账。上线验收记录需包含授权样本的手动比对、手动跑批、定时执行和失败续跑记录，以及数据库、平台 Token 与配额验证。

### 4. 浏览器端抽检（内网终端浏览器）

1. 访问 `http://<服务器IP>:8011`（或 Nginx 入口），使用 `.env` 中的管理员账号登录；
2. 打开浏览器开发者工具 **Network** 面板刷新页面，确认无指向公网域名的请求，所有 `/fonts/*`、`/pdfjs/*`、`assets/*` 状态为 `200`；
3. 上传一对测试用旧/新保单 PDF 执行双版本比对，确认可正常完成并展示差异与页面渲染。

### 5. Phase 3 正式验收工具（V1 / V2 / V3）

按 `docs/audit/PHASE3_V1_V2_V3_ACCEPTANCE_RUNBOOK.md` 在目标内网环境执行三项正式验收（均支持 `--help` 查看参数）：

```bash
cd /idiff
# V2：内网全依赖联调与只读诊断（MySQL / Oracle / S3 / SMTP / AI）
backend/.venv/bin/python scripts/intranet_v2_drill.py --env-file .env --output .data/diagnostics/v2_drill_report.json
# V1：获批真实样本双盲 Pilot 精度评测
backend/.venv/bin/python scripts/pilot_v1_evaluator.py --help
# V3：目标机 4C/8GB 端到端 3 轮性能与资源验收
backend/.venv/bin/python scripts/target_v3_perf_acceptance.py --help
```

---

## 九、阶段 G：停止、重启、日志查看与版本升级（完全离线）

### 1. systemd 托管方式（推荐，服务名：`idiff`）

> **执行用户**：`root` 或 `sudo` 用户

```bash
# 查看运行状态
sudo systemctl status idiff --no-pager

# 停止服务
sudo systemctl stop idiff

# 启动服务
cd /idiff
bash deploy/offline-service.sh start

# 重启服务（修改 .env 或升级后执行）
cd /idiff
bash deploy/offline-service.sh restart

# 实时查看 systemd 日志
sudo journalctl -u idiff -f -n 100
```

### 2. 前台/手工启动方式

- 前台运行终端中按 `Ctrl+C` 停止；
- 若后台启动需查找并停止进程：

```bash
cd /idiff
# 仅用于明确要停当前安装目录的前台实例，生产服务使用 systemctl stop idiff
bash start.sh --release-port
```

### 3. 应用诊断与运行日志位置

- 启动前/后脱敏诊断报告：`/idiff/.data/diagnostics/latest.txt`（及同目录 `startup-YYYYMMDD-HHMMSS.txt`）
- 进程运行输出日志：`/idiff/.data/diagnostics/server.log`

```bash
tail -n 100 /idiff/.data/diagnostics/latest.txt
tail -f /idiff/.data/diagnostics/server.log
```

### 4. 现有实例增量升级、整包升级与回滚

#### 4.0 推荐：使用增量升级包（保留 `.env`、`.data/`、OCR 模型与 `.venv`）

当目标服务器已部署旧版 CIVS / IntelliDiff 且底层 Python 3.11.18 与 99 个离线 wheel 均已就绪时，优先上传增量升级包 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz` 及 `.sha256`：

```bash
cd /home/ruiapp
sha256sum --check --strict idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz.sha256
mkdir -p /tmp/idiff-upgrade
tar -xzf idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz -C /tmp/idiff-upgrade --strip-components=1

# 1) 停止旧服务（按实际运行方式二选一）
#    systemd: sudo systemctl stop idiff
#    nohup  : cd /idiff && bash deploy/offline-nohup.sh stop

# 2) 执行增量升级（自动校验 SHA256SUMS、自动备份旧运行文件至 /idiff/.upgrade_backups/<STAMP>，绝不触碰 .env / .data / OCR 模型）
cd /tmp/idiff-upgrade
bash deploy/offline-upgrade.sh /idiff

# 3) 如需 MySQL 迁移（v3 → v2.1 → v2.2，对应 Alembic 20261213_0004 → 20261222_0011，含 compare_tasks、台账排序索引、4 角色 RBAC/org_name、users.email 及 report_push_logs），先由 DBA 按第六节 B-2 备份并执行对应 SQL（或 alembic upgrade head）
#    注意：Oracle 业务源严格只读，绝不在 Oracle 上执行 IntelliDiff Alembic 迁移
# 4) 重启服务并验收
cd /idiff
bash deploy/offline-service.sh start    # 或非 root: bash deploy/offline-nohup.sh start
./deploy/offline-verify.sh http://127.0.0.1:8011
# 可选：手动跑批连续 3 次同窗口全量重跑专项验收（需替换实际业务日期、时间段与管理员账号）
# python3 scripts/verify_manual_batch_rerun.py --base-url http://127.0.0.1:8011 --username admin --password '<ADMIN_PASSWORD>' --business-date 2026-12-17 --start-time 00:00 --end-time 20:00 --runs 3

# 5) 若验收失败，一键回滚运行文件（保留 .env 与 .data；注意：运行文件回滚不会自动回退 DB 迁移，
#    且 alembic downgrade 会 DROP TABLE compare_tasks / report_push_logs 或删除 users.email/org_name 属于破坏性操作，如需回退须 DBA 先保全数据并优先使用升级前 mysqldump 备份恢复）
# cd /idiff && bash deploy/offline-rollback.sh <STAMP>
```

以下为整包目录切换与回滚流程（适用于需重建 Python 虚拟环境或全量替换依赖的场景）：

以下示例适用于由 systemd 托管、安装在普通目录 `/idiff`、监听 `8011` 的 Linux x86_64 实例。维护命令在目标机的同一个 root Bash 会话中执行，任何一步失败先处理故障或按下文回滚。若现场使用其他路径、端口或运行账号，以实际 unit 为准。若应用目录本身是挂载点或软链接，保留现有存储布局，并按现场的挂载或版本切换方式替换应用。容器部署走第三节的镜像构建、导出和加载流程，切换已核验的新镜像并保留现有卷，勿使用下面的宿主机目录切换命令。

#### 4.1 准备机锁定版本并构建整包

1. 确认本次要部署的完整提交 SHA，在干净的发布检出中构建。若目标改动仍在开发机工作区，先将拟发布改动整理成经审核的提交。拉取远程 `main` 只能得到已经推送的内容。用 `git log -1 --oneline` 和 `git status --short` 核对源码。
2. 按第三节补齐本次源码对应的 npm 依赖、Linux x86_64 Python 归档、wheel、OCR 模型和系统库。准备机运行 `npm run check` 和本次改动涉及的后端回归，再运行 `python3 scripts/build_idiff_offline_packages.py`。如果使用 `--skip-build`，应先确认 `dist/` 刚由同一提交构建。用于本流程的包必须有 `RELEASE.json` 和 `SHA256SUMS`。旧脚本产物缺少这两份文件时，改用包含新版打包流程的候选源码重新构建。
3. 核对输出的部署包版本和 SHA-256，记录源码提交 SHA、`bundleVersion` 和归档 SHA-256。将 `dist-offline/idiff-1.0.0-linux-x86_64-offline-full.tar.gz` 及同名 `.sha256` 一起传入目标机的 `/home/ruiapp/`。随变更单交接本手册和[内网验收清单](INTRANET_ACCEPTANCE_1.0.0.md)。目标机的 `.env`、数据库备份及真实保单留在受控环境。

#### 4.2 目标机预检和暂存

在停服前完成传输校验和解压。先用 `sudo -i` 进入 root Bash，再执行代码块。确认磁盘空间足以容纳旧目录、新包、新运行时和本地数据副本。核对 unit 路径及覆盖项，确认系统服务实际指向 `/idiff`。以下变量用于本次升级和回滚，将 `STAMP` 记入变更单。

```bash
set -euo pipefail
umask 077

APP=/idiff
SERVICE=idiff
API=http://127.0.0.1:8011
UPLOAD=/home/ruiapp
PACKAGE=idiff-1.0.0-linux-x86_64-offline-full.tar.gz
STAMP=$(date +%Y%m%d_%H%M%S)
STAGE="${APP}.incoming.${STAMP}"
PREVIOUS="${APP}.previous.${STAMP}"
BACKUP="/var/backups/idiff/${STAMP}"

systemctl show "$SERVICE" -p FragmentPath -p DropInPaths -p WorkingDirectory -p ExecStart
test -d "$APP"
test ! -L "$APP"
if mountpoint -q "$APP"; then
  echo "$APP 是挂载点，请使用现场的版本切换方式。" >&2
  exit 1
fi
df -h "$APP" "$(dirname "$APP")" /var
test ! -e "$STAGE"
test ! -e "$PREVIOUS"

cd "$UPLOAD"
sha256sum --check --strict "${PACKAGE}.sha256"
mkdir -m 0700 -- "$STAGE"
tar --no-same-owner -xzf "$PACKAGE" -C "$STAGE" --strip-components=1
cd "$STAGE"
sha256sum --check --strict --quiet SHA256SUMS
cat RELEASE.json
test ! -e .env
test ! -L .env
test ! -e .data
test ! -L .data
```

若现场应用以非 root 账号运行，在切换前核对目录和文件属主，确保运行账号可以读取应用、执行脚本并写入工作目录。保留现场 systemd unit 和 Nginx 配置。若本版确需修改它们，先把 unit、drop-in 和站点配置备份到受控目录，并在切换前检查改动。

#### 4.3 暂停业务、备份状态与切换

1. 在工作台系统设置中暂停跑批定时，等现有比较和跑批到达终态，并暂停外部提交。定时设置可保存在主库，仅修改 `.env` 中的计划默认值无法关闭已保存的计划。
2. 停服后保留旧应用树，含原 `.env`、旧 Python 环境、`.data` 及 SQLite 文件。若配置指向目录外的 SQLite、下载目录或其他可写数据，或 `.data` 内含软链接或挂载，另外备份这些真实目标。SQLite 需要在所有写入进程停止后备份数据库，并保留同目录存在的 WAL/SHM 文件。
3. 使用 MySQL 主库时，切换前在备份目录保存已验证可恢复的数据库快照或逻辑备份。数据库地址和库名以现场 `DATABASE_URL` 为准。下面的 `idiff-backup` 是 DBA 预先配置的登录路径，`ppf` 替换为现场确认的主库名。共享主库的其他写入者由 DBA 协调。Oracle 业务源只用于查询，主库备份和迁移命令不在 Oracle 上执行。

```bash
cd /
systemctl stop "$SERVICE"
test "$(systemctl show "$SERVICE" -p ActiveState --value)" = inactive
install -d -m 0700 -- "$BACKUP"
test -f "$APP/.env"

# MySQL 实例取消以下三行注释并填写已确认的登录路径和库名。SQLite 实例按上文备份本地数据库。
# mysqldump --login-path=idiff-backup --single-transaction --routines --triggers --events \
#   --databases ppf > "$BACKUP/mysql-before.sql"
# test -s "$BACKUP/mysql-before.sql"
```

执行完对应备份并确认可恢复后，切换应用目录。在最终路径重新安装会正确生成 venv 脚本和可编辑安装的绝对路径。

```bash
cd /
mv -T -- "$APP" "$PREVIOUS"
mv -T -- "$STAGE" "$APP"
cp -a -- "$PREVIOUS/.env" "$APP/.env"
if [ -d "$PREVIOUS/.data" ] && [ ! -L "$PREVIOUS/.data" ]; then
  cp -a -- "$PREVIOUS/.data" "$APP/.data"
fi
cd "$APP"
./deploy/offline-install.sh
```

对于配置在目录外或使用软链接的状态，按备份计划恢复原有映射后再启动。核对 `.env` 中的绝对路径、监听端口、`OFFLINE_MODE=1`、`SKIP_BUILD=1`，逐项合并新版需要的变量。既有实例保留管理员、主库、青云、Oracle 和 AI 凭据。同一实例的 `DATABASE_URL` 负责持久化，`ORACLE_*` 负责电子保单查询。安装脚本可能给已有 `.env` 补入 OCR 适配项，核对其值及目录权限。

#### 4.4 数据库升级、起服务和验收

- 使用目标发布的只读检查验证主库登录及版本兼容。若主库架构已经兼容，可直接启动。若目标版本要求迁移，由 DBA 核对当前架构、目标 SQL 和已验证备份，再按第六节存量库流程执行批准的增量迁移。对于本手册对应的新版本，`DATABASE_AUTO_MIGRATE=false` 时应用启动只校验 MySQL 架构。磁盘回滚无法撤销数据库迁移。
- 核对升级前后业务记录、历史任务和台账可访问。通过离线验收后，再验证本实例实际启用的业务依赖。Oracle 模式执行 MySQL 与 Oracle 的独立只读探测，按[内网验收清单](INTRANET_ACCEPTANCE_1.0.0.md)使用授权保单验证 `BUSINESS_NO → EDOR_URL → PDF`。报告需分别记录离线验收和内网验收状态。

```bash
cd "$APP"
# 使用 MySQL 时验证主库，迁移后重跑，成功后才继续启动。
# backend/.venv/bin/python scripts/doctor.py diagnose --env-file .env --check mysql
./start.sh --check
# 仅修改 systemd unit 或 drop-in 时执行 systemctl daemon-reload。
bash deploy/offline-service.sh start
systemctl status "$SERVICE" --no-pager
./deploy/offline-verify.sh "$API"
curl -fsS "$API/api/v1/health"
journalctl -u "$SERVICE" -b -n 80 --no-pager
```

从正式入口登录，确认「更新日志」及静态页面可用，抽检历史任务和台账，并按第八节执行受控 PDF 比对。若使用 Nginx，再从代理入口验证一次，只有修改代理配置时才执行 `nginx -t` 后重载。相关验证通过后，恢复此前启用的定时与外部提交，并在约定的观察期内保留旧目录和备份。

#### 4.5 验收不通过时回滚

继续暂停外部写入并停止新服务。从变更单找回同一次升级的 `STAMP`，记录日志和失败原因。若已执行数据库迁移，或新应用已产生业务写入，先由 DBA 与业务负责人确认旧代码兼容性与数据保全方案。确需恢复数据库时，使用已验证的升级前备份，先保全切换后的新增数据。旧目录包含升级前的本地状态，若切换后已经有新写入，也须核对 SQLite 和 PDF 文件是否需要保全。

确认数据兼容或已完成恢复后，执行目录回切。以下命令假设此前已生成 `$PREVIOUS`，并使用第 4.2 节中的变量。换会话时按变更单重新设置变量。

```bash
cd /
systemctl stop "$SERVICE"
test "$(systemctl show "$SERVICE" -p ActiveState --value)" = inactive
test -d "$PREVIOUS"
FAILED="${APP}.failed.${STAMP}"
test ! -e "$FAILED"
if [ -d "$APP" ]; then
  mv -T -- "$APP" "$FAILED"
fi
mv -T -- "$PREVIOUS" "$APP"
cd "$APP"
# 若本次曾修改 unit 或 Nginx，先恢复备份配置并重载对应服务。
systemctl start "$SERVICE"
./deploy/offline-verify.sh "$API"
curl -fsS "$API/api/v1/health"
```

回滚后复核旧版入口、主库和历史记录，确认可正常使用后再恢复定时及外部提交。保留失败目录、数据库备份和验收记录，供故障复盘。

---

## 十、常见离线故障排查

### 端口冲突与旧进程排查

启动脚本先尝试绑定配置的地址和端口，再根据 Linux `/proc` 的监听套接字识别进程。自动接管只处理本安装目录中可核实的 IntelliDiff（idiff）进程。已识别且配置匹配的历史 `idiff.service` / `civs.service` / `print-platform.service` 通过 systemd 停止。无托管的残留进程在严格校验归属（`cmdline`、`cwd`、`exe`、UID、cgroup 与端口监听归属）后发送 SIGTERM 并等待端口释放：Linux 5.3+ 优先使用内核 `pidfd` 原子发信号；麒麟 Kylin V10 等 `< 5.3` 旧内核（`pidfd_open` 返回 `ENOSYS`）会自动在复核归属后安全回退至 `SIGTERM`。新版前台启动器退出时会通知其 API 子进程退出。

端口由其他服务占用、监听 PID 不可见、工作目录或解释器身份不符、或者等待释放超时时，脚本会退出并显示地址、端口和可判定的归属信息。配置的端口保持原值。若属于非本目录服务或历史 systemd 单元，核实后手动停止对应进程或单元，再运行部署命令。

```bash
# 若自定义了 PORT，把 8011 替换为已配置的端口
ss -ltnp 'sport = :8011'
systemctl show idiff -p WorkingDirectory -p ExecStart -p EnvironmentFiles -p ActiveState
journalctl -u idiff -b -n 80 --no-pager
tail -n 60 /idiff/.data/diagnostics/server.log
```

`[Errno 98] address already in use` 说明 Uvicorn 绑端口时遇到竞争，即使启动前刚检查为空也可能发生。检查当前监听者，确认旧实例已停止后重试。`200/CHDIR` 则应核对工作目录是否存在以及服务账号能否进入目录。


| 现象 / 报错 | 原因 | 离线排查与处理 |
|---|---|---|
| 关闭 SSH 后服务停止 | 应用仍由前台会话启动 | 在部署目录运行 `bash deploy/offline-service.sh start`，脚本会注册或启动 systemd 单元并等待 API 健康检查。 |
| `tar` 解压提示 `ignoring unknown extended header keyword 'SCHILY.fflags'` | Windows `bsdtar` 打包带入了 BSD 文件标志扩展头，Linux `GNU tar` 不识别并自动跳过 | **无任何影响**，可安全忽略；若想消除提示，可在 Linux 解压时加 `--warning=no-unknown-keyword` |
| `offline-install.sh` 报 `PaddleOCR ...失败` 且出现 `Illegal instruction` / `SIGILL` / `SelfAttentionFusePass` | 部分麒麟或虚拟机 CPU 在 PaddleOCR 的 IR 融合阶段触发非法指令 | 使用第八节的 PaddleOCR 复验命令。安装脚本在独立进程内关闭 MKLDNN 和 IR 图优化，失败后验证 RapidOCR。 |
| `offline-install.sh` 报 `PaddleOCR 离线栈安装或冒烟测试失败`（无 SIGILL） | 常见原因：CPU 无 AVX、缺少/损坏 `backend/vendor/paddleocr` 模型、wheel 版本不匹配、或系统缺 `libgomp.so.1` 且未触发预加载 | 执行带安全环境变量的 `ocr_smoke_test.py` 查看 `[ocr-smoke] FAIL ...`；若确无 AVX，可在 `.env` 配置 `OCR_ENGINE_PREFERENCE=rapidocr` 回退至 RapidOCR |
| `offline-install.sh` 报 `当前系统 glibc 为 2.17，低于离线包最低要求 2.27` | 服务器为 CentOS 7 等旧发行版，`scipy-1.17.1` 需要 `manylinux_2_27` | 更换至 `glibc >= 2.27` 的 Linux（Rocky/RHEL 8+、Kylin V10 SP2+、openEuler 20.03+、Ubuntu 18.04+、Debian 10+） |
| PaddleOCR 冒烟失败或提示缺少 AVX | PaddlePaddle 2.6.2 要求 CPU 支持 AVX | 运行 `grep -c -w avx /proc/cpuinfo`。安装程序会对无 AVX 的环境验证 RapidOCR；目标机启用 AVX 后可用 PaddleOCR 检查命令单独复验。两套引擎均未通过时，安装退出并记录错误。 |
| 报错 `libgomp.so.1: cannot open shared object file` | 最小化系统未装 `libgomp` 且包内文件丢失或权限不可读 | 确认 `/idiff/backend/vendor/syslibs/x86_64/libgomp.so.1` 存在且可读；检查 `latest.txt` 中 `doctor.py` 对 `libgomp` 的输出 |
| 报错 `libGL.so.1` 或 `libglib-2.0.so.0` 缺失 | 个别极简镜像缺少基础 glib | 本包使用 `opencv-python-headless`，一般不需 OpenGL/X11；如提示缺 `glib2`，通过内网 yum/apt 源安装 `glib2` / `libglib2.0-0` |
| `/api/v1/health` 返回 `503 database_unavailable` | MySQL 未启动、网络不通、账号密码或库名错误 | 检查 `.env` 中 `DATABASE_URL`，执行 `mysql -h <host> -P 3306 -u <user> -p -e "SELECT 1"` 验证连通性；临时单机排障可切 SQLite |
| 启动报错 `数据库结构缺少运行所需对象，请联系 DBA: users.email, users.org_name, users.is_active, report_push_logs` | `DATABASE_AUTO_MIGRATE=false` 下目标 MySQL 库未执行 `v2.1`（`20261222_0010`）与 `v2.2`（`20261222_0011`）增量迁移（`./start.sh --check` 仅检依赖，不检表结构） | 先 `mysqldump` 备份，再按序执行 `docs/mysql-migration-v2.1-users-org-rbac.sql` → `docs/mysql-migration-v2.2-users-email-report-push.sql`（两脚本不含 `USE <db>;`，CLI 须显式传库名），或经 DBA 审批执行 `alembic upgrade head` 后用 `doctor.py diagnose --check mysql` 复核 |
| 启动正常，但查看「报告中心」提示 `数据库暂不可用`，日志报 `DataError(1406, "Data too long for column 'schedule_time' at row 1")`（`/api/v1/workbench-settings`、`/api/v1/batch/ledger-reports` 返回 503） | 存量库 `workbench_settings.schedule_time` 仍为旧版 `VARCHAR(5)`，漏跑新版 `docs/mysql-migration-v3.sql` 的 `6b` 扩列段；`ensure_settings()` 自动将旧默认 `08:00 / 60m` 升级写入 `11:30,16:30`（11 字符）触发 `1406`（启动校验只查列名不查长度） | **1. 定位**：`grep -E "database request failed" /idiff/.data/diagnostics/server.log \| tail -n 20`；**2. 根治（推荐）**：执行 `ALTER TABLE workbench_settings MODIFY COLUMN schedule_time VARCHAR(64) NOT NULL DEFAULT '11:30,16:30'` 与 `schedule_interval_minutes INT NOT NULL DEFAULT 1440`（或补跑新版 `mysql-migration-v3.sql`，不会覆盖已有的 `20261222_0010`/`0011` 版本号）；无 `mysql` CLI 但应用账号有 DDL 权限时，可直接用 `PYTHONPATH=/idiff/backend backend/.venv/bin/python` 读取 `.env` 执行 `ALTER TABLE`；**3. 零 DDL 应急**：无权限执行 SQL 时，在 `.env` 将 `BATCH_CRON` 临时改为非默认 `30 11,16 * * *` 值（如 `30 11 * * *`，不改 `BATCH_SCHEDULE_INTERVAL_MINUTES`）并重启即可跳过自动回写，待 DBA 扩列后改回 |
| 启动提示端口被占用 | 监听归属无法核实，或旧实例未退出 | 按上文检查监听 PID 和所属服务。确认属于旧 CIVS / IntelliDiff 实例后按其托管方式停止，再运行离线服务脚本。 |
| 页面字体未生效或 PDF 预览报错 `Failed to fetch dynamically imported module` | 前置 Nginx 未配置 `.woff2`/`.mjs` MIME 类型或 `root` 路径错误 | 核对第七节 Nginx 配置中的 `/fonts/`、`\.mjs$`、`/tesseract/` 块，并在浏览器 Network 面板确认 `Content-Type` |
| 大体积 PDF 上传报 `413` 或长合同比对报 `504 Gateway Time-out` | Nginx 上传上限或代理超时小于后端设置 | 确认 Nginx 中 `client_max_body_size 100m;`、`proxy_read_timeout 540s;`、`proxy_send_timeout 540s;` 与后端 `COMPARE_TASK_TIMEOUT_SECONDS=480` 对齐 |
| 打开 `/docs`（Swagger UI）白屏 | FastAPI 默认 Swagger UI 引用公网 CDN（`cdn.jsdelivr.net`） | 属于开发接口文档页，**完全不影响**业务前端与 `/api/v1/*` 接口离线运行；离线环境无需访问 `/docs` |
| 离线环境执行 `./start.sh` 时仍试图运行 `npm ci` | `.env` 未设置 `OFFLINE_MODE=1` 且机器恰巧装了 Node 22 | 在 `/idiff/.env` 显式写入 `OFFLINE_MODE=1` 和 `SKIP_BUILD=1` 后重启 |
| AI 基座调用报 `HTTP 401` / 超时，或「AI 调用情况」无历史记录 | 常见原因：`MODEL_APP_ID` 与 `MODEL_USER_INFO.appId` 不匹配、网关对 `appId` 请求头敏感、默认超时过短，或 MySQL 尚未执行 `20261213_0007` 迁移（缺 `ai_invocation_logs` 表） | 执行 `backend/.venv/bin/python scripts/doctor.py diagnose --check ai --env-file .env` 或在 Web「系统设置 → 系统诊断」点击「实测 AI 基座连通性」查看 `ai.token` / 401 请求头 A/B 诊断建议；按需调整 `MODEL_SEND_APP_ID_HEADER`、`MODEL_TIMEOUT_SECONDS` 并确认 Alembic 已升级至 `20261222_0011` |
| 对比报告推送报 `gaierror: [Errno -2] Name or service not known` 或 `SMTPNotSupportedError: STARTTLS extension not supported by server` | (1) `SMTP 主机` 误填协议/端口/空格，或离线服务器无法解析该域名；(2) `25` 端口内网中继不支持 `STARTTLS` | 1. 确认 `SMTP 主机` 仅填域名或内网 IP（新版后端已自动清洗误填协议/端口并提示具体失败的 `host:port`），在服务器执行 `getent hosts <SMTP_HOST>` 排查 DNS 或改填内网 IP；2. 若报 `STARTTLS extension not supported`，`25` 端口明文中继请在「系统设置 → 通知与告警」切换为 **`STARTTLS 关`**，加密端口改用 `465`（隐式 SSL）或 `587`（STARTTLS） |
| 需要把故障现场带回定位 | — | 导出 `/idiff/.data/diagnostics/latest.txt` 与 `/idiff/.data/diagnostics/server.log`（密钥已自动脱敏） |

---

## 十一、Phase 1 多格式统一平台底座升级离线影响说明（2026-12-14）

1. **零新增外部依赖**：Phase 1A（后端统一对比平台底座）与 Phase 1B（左侧可折叠导航与五区前端壳层）均**不新增任何 Python wheel、不新增任何 npm 包、不新增系统共享库或离线模型**，现有 `backend/vendor/wheels/`、`backend/vendor/paddleocr/` 与 `dist/fonts/` 离线清单无需扩增。
2. **数据库增量迁移（`20261214_0008_p1a_unified_compare_tasks`）**：新增轻量表 `compare_tasks`（`down_revision = 20261213_0007`），纯增量建表、不修改或删除任何既有 `pdf_compare_tasks` / `verification_records` / `batch_*` 表结构与历史数据。使用 MySQL 生产库（`DATABASE_AUTO_MIGRATE=false`）升级时，请由 DBA 审批执行 `alembic upgrade 20261214_0008` 或等价 DDL 建表；SQLite 调试环境由应用启动幂等自动创建。
3. **历史 M0 DBA 预检脚本缺失说明**：历史审计文档中曾引用 `docs/pilot/m0_intranet_readonly_checks.sql` 与 `docs/pilot/M0_DBA_EXECUTION_GUIDE.md`，但该两份文件当前不在仓库磁盘中，构建脚本 `AUDIT_DOCS` 已移除这两项失效引用。存量库升级前请改用本手册第六/九节标准只读检查与 `backend/.venv/bin/python scripts/doctor.py diagnose --env-file .env --check mysql`，并与现场 DBA 确认 `alembic_version` 后再执行迁移。

### 2026-12-22 离线升级影响说明（4 角色 RBAC、邮箱绑定、对比报告推送与 4K 登录页）

1. **零新增离线依赖**：4 角色 RBAC（`admin` / `reviewer` / `auditor` / `viewer`）、用户所属单位（`org_name`）、强制唯一邮箱绑定（`email`）、对比报告可选择推送（含管理员专属 `@ruiinsurance.com` 临时企业邮箱推送，复用既有 SMTP 与 `notification_outbox`）、导航精简及登录页 4K WebGL2 升级均**不新增任何 Python wheel 或 npm 包**。
2. **数据库增量迁移（`20261222_0010`、`20261222_0011`）与列宽/单管理员核对**：生产 MySQL（`DATABASE_AUTO_MIGRATE=false`）须在升级后重启前，由 DBA 备份并按序执行 `docs/mysql-migration-v2.1-users-org-rbac.sql` 与 `docs/mysql-migration-v2.2-users-email-report-push.sql`（若此前未执行新版 `docs/mysql-migration-v3.sql`，请先执行，尤其确保 `6b` 段已将 `workbench_settings.schedule_time` 扩为 `VARCHAR(64)`），或审批执行 `alembic upgrade head` 至 `20261222_0011`。同时确认系统仅存在一名启用管理员账号（`linbowen`，`SELECT username, role, is_active FROM users WHERE role = 'admin';`），并核对「系统设置 → 通知与告警」中 SMTP 主机（无协议/端口前缀、可被服务器解析）与加密方式（`25` 端口明文中继关闭 `STARTTLS`，`465` SSL，`587` STARTTLS）。
3. **4K 登录页资源回退说明**：`LandscapeLiquidGlassRenderer.ts` 支持按优先级渐进加载 `RUI_wallpaper_4k.webp`、`RUI_wallpaper_masks_4k.webp`、`RUI_wallpaper_brand_mask_4k.webp`；若离线包或目标机未附带 4K 素材，会自动无缝回退至仓库自带的 `RUI_wallpaper_clean.jpg`、`RUI_wallpaper_masks.png`、`RUI_wallpaper_brand_mask.png`，不影响登录与渲染。
4. **默认配置对齐**：默认批处理调度为每日两次 `11:30` / `16:30`（`BATCH_CRON="30 11,16 * * *"`、`BATCH_SCHEDULE_INTERVAL_MINUTES="1440"`）；默认管理员邮箱 `BOOTSTRAP_ADMIN_EMAIL="linbowen@ruiinsurance.com"`、单位 `BOOTSTRAP_ADMIN_ORG_NAME="总公司"`。

### 2026-12-31 `v1.1.0-rc.1` 发布候选离线升级影响与双服务器部署边界说明

1. **零新增离线依赖与零新增 MySQL DDL**：`v1.1.0-rc.1` 完整整合 Document AI V3.1、Strict PDF 严格核验双模式、独立文档规范（ISO B5 等）、P0 双轨页面映射、600 DPI 1-bit `ImageMask` 解耦主链与全格式跨进程主动取消（Worker Fencing），**零新增 Python wheel（仍为 99 个离线 wheel）、零新增 npm 包、零新增系统 RPM、零新增数据库表或 DDL**；支持从 `1.0.0` / `1.0.0-docai-off-rc1` 通过增量升级包 `idiff-1.1.0-rc.1-linux-x86_64-offline-upgrade.tar.gz` 无损升级。
2. **默认安全关闭门禁保持不变**：升级后 Document AI 继续默认全量关闭（`DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`、`DOCUMENT_AI_MAX_CONCURRENCY=1`），零外部模型调用；严格核验模式、双轨页面映射、600 DPI `ImageMask` 精确比较与全格式取消**均不依赖远端模型服务即可独立离线运行**。
3. **两台服务器操作边界明确分离（严禁混用命令）**：
   - **A. IntelliDiff 应用服务器（默认 `/idiff`、`idiff.service`，端口 `8011`）**：
     1. 升级前检查磁盘、端口、`alembic_version` 与运行进程，执行 `mysqldump` 逻辑备份与 `.env` / `.data` 备份；
     2. 停止旧服务（`systemctl stop idiff.service` 或 `bash deploy/offline-nohup.sh stop`）；
     3. 上传 `idiff-1.1.0-rc.1-linux-x86_64-offline-full.tar.gz`（首装）或 `idiff-1.1.0-rc.1-linux-x86_64-offline-upgrade.tar.gz`（增量）及 `.sha256` 并执行 `sha256sum --check --strict`；
     4. 首装执行 `bash deploy/offline-install.sh`，增量升级在独立临时目录解压后执行 `bash deploy/offline-upgrade.sh /idiff`；
     5. 核对 `.env`（保持 `DOCUMENT_AI_ENABLED=false` 及安全默认值），启动服务（`bash deploy/offline-service.sh deploy` 或 `bash deploy/offline-nohup.sh start`）；
     6. 执行 `curl -fsS http://127.0.0.1:8011/api/v1/health`（确认 `version == "1.1.0-rc.1"` 与 `database == "up"`）、`bash deploy/offline-verify.sh` 及 `backend/.venv/bin/python scripts/verify_intranet_linux_mysql.py`，并在浏览器核对登录、首页、PDF 严格/容错比对、全格式「停止对比」与「更新日志」展示；
     7. 异常时立即执行 `bash /idiff/deploy/offline-rollback.sh /idiff <STAMP>` 恢复。
   - **B. PaddleOCR 模型服务器（银河麒麟 V10、海光 x86_64、4C8G、纯 CPU、完全离线）**：
     1. **无需重复安装本离线包**，继续复用既有离线 PaddleOCR-VL-1.8 与 PP-OCRv5 Mobile 服务、运行 Profile、权重目录、cgroup 内存上限与 Swap 保护机制；
     2. 在模型机仅执行只读资源基线检查（`bash profile_paddle_cpu_bottleneck.sh`、确认内存/Swap/cgroup 保护及模型权重完整）；
     3. 在应用机先执行只读契约取证（`backend/.venv/bin/python scripts/collect_paddle_contract_evidence.py --base-url http://<MODEL_HOST>:<PORT>`，仅访问 `/health` 与 `/openapi.json`，默认**零推理调用**），核实 `/ocr` 与 `/layout-parsing` 真实 Schema；
     4. 仅在契约核实且模型机负载安全后，按 `docs/PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md` 串行、单并发执行 `scripts/verify_document_ai_intranet.py --dry-run` → `--stage health` → `--stage ocr-smoke` → `--stage vl-single`，实时监控模型机 CPU/RAM/Swap，严禁并发压测或超时盲目重试。

### 2026-12-26 离线升级影响说明（Document AI 性能优化 V2，默认保持 OFF）

1. **零新增离线依赖与零数据库 DDL**：性能优化 V2 新增模块（`roi_renderer.py`、`router_v2.py`、`persistent_cache.py`、`single_flight.py`、`api_capabilities.py`、`budget_telemetry.py`、`strategy/insurance_domain.py`、`evaluation/perf_v2_benchmark.py`）全部基于 Python 3.11 标准库（含内置 `sqlite3` WAL）与现有 `PyMuPDF` 实现，**无需新增任何 Python wheel（仍为 99 个离线 wheel）、npm 包、Redis 或 Kafka**；MySQL/SQLite 应用库**零新增表与零 DDL 变更**。
2. **默认强制关闭、全来源关闭态门禁与一键策略回退**：保持 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false` 默认关闭零外调；`deploy/offline-upgrade.sh`（支持 `--enforce-docai-off`）与 `deploy/offline-verify.sh` 均已内置全配置源（`.env`、systemd unit/drop-in `Environment` 及运行进程 `/proc/<pid>/environ`）实际关闭态校验（仅在经内网验收签字授权后导出 `ALLOW_DOCAI_ENABLED=1` 放行）；如需在开启联调后回退至上一版整页双侧策略，设置 `DOCUMENT_AI_PERF_OPT_ENABLED=false` 即可秒级回退，所有安全与并发治理继续生效。
3. **持久化缓存、敏感目录权限与 SQLite 一致性备份**：L2 持久化内容寻址缓存默认落盘于 `DOCUMENT_AI_CACHE_DB_PATH`（默认 `/idiff/.data/document_ai/evidence_cache.sqlite3`，与状态文件同处 `0700` 服务用户独享目录，文件含 `-wal`/`-shm` 均为 `0600`，严禁指向 `/tmp`）；备份 SQLite 主库或缓存库前必须先停服或使用 `sqlite3.connect(...).backup(...)` 在线一致性备份，严禁对运行中的 WAL SQLite 直接 `cp -a`。
4. **分阶段内网实机验收工具与只读诊断**：`scripts/verify_document_ai_intranet.py` 支持独立分阶段执行（`--stage health|ocr-smoke|vl-single|roi-compare|cache-lifecycle|resilience-sim|soak`）、`--dry-run` 计划调用数预览、跨进程 `CrossProcessStateStore` 并发=1 与超时/忙碌立即 Fail-Closed 熔断、全子项统一判定聚合，以及 `REAL_INTRANET_MODEL` / `SIMULATED_FAULT_INJECTION` / `NEW_SERVICE_INSTANCE_RELOAD` 证据口径隔离；`scripts/profile_paddle_cpu_bottleneck.sh` 优先识别 `/app/paddleocr-vl/current/.venv/bin/python` 与进程真实子 cgroup，提供 Layer 1+2 瞬时/累计 CPU% 采样。详见 `docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md` 与 `docs/PADDLE_CPU_BOTTLENECK_RESEARCH.md`。

### 2026-12-25 离线升级影响说明（Document AI 可选适配层，默认安全关闭）

1. **零新增离线依赖**：新增的 `backend/app/services/document_ai/` 适配层、`backend/app/api/v1/document_ai.py` 路由、`scripts/verify_document_ai_intranet.py` 内网验收脚本与前端诊断/证据抽屉组件全部基于 Python 3.11 标准库及现有依赖实现，**无需新增任何 Python wheel（仍为 99 个离线 wheel）、npm 包或本地 OCR 模型**。
2. **默认强制关闭与核心引擎零侵入**：主干封存版本 `v1.0.0-docai-off-rc1` 默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`，升级后零外部模型调用、零后台调度线程；`backend/app/services/pdf_compare/*` 保持 0 字节修改；Phase 4 评估研究工具包（`idiff-phase4-intranet-acceptance-kit.tar.gz`，Tag `phase4-final-eval-20261225`）独立封存，不进入 `/idiff/backend/app`；`IV-01 ~ IV-07` 内网真机验收仍为 **`DEFERRED`**，未经内网实测签字严禁开启生产模型调用。
3. **接口与数据库影响**：新增 8 条 `/api/v1/document-ai/*` 治理与按需复核路由（OpenAPI 路由 `110 → 118`，全部纳入 4 角色 RBAC 与双提交 CSRF）；**零新增数据库表、零 DDL 变更**（辅助证据持久化于现有 `pdf_compare_tasks.result_json["documentAi"]` 并硬断言主裁决/差异/核心字段零修改）。
4. **内网联调与目录权限**：仅在经授权开启内网联调时，按 `docs/PADDLEOCR_VL_INTEGRATION.md` 创建 `0700` 权限的 `/idiff/.data/document_ai`（非 root 为 `/home/ruiapp/idiff/.data/document_ai`；严禁指向 `/tmp`）并执行 `scripts/verify_document_ai_intranet.py` 生成契约指纹。
5. **秒级配置回滚与版本回滚**：将 `.env` 中 `DOCUMENT_AI_ENABLED=false` 并重启服务即可秒级切回纯确定性引擎；版本级回滚继续沿用 `deploy/offline-rollback.sh`。

### 2026-12-24 离线升级影响说明（SVG 品牌资产、统一工作门户「首页」、历史 PDF 任务恢复与 `6d` 索引补齐）

1. **零新增离线依赖**：无需新增任何 Python wheel（仍为 99 个离线 wheel）、npm 包或离线 OCR 模型。
2. **新增纯矢量离线 SVG 品牌资产**：`dist/assets/` 新增 `rui-insurance-logo.svg`（`44,980 B`）与 `rui-insurance-mark.svg`（`9,847 B`），同时保留无损 PNG 兼容资产（`rui-insurance-logo.png` / `rui-insurance-mark.png`）。Nginx 使用默认 `mime.types` 时自动返回 `image/svg+xml`；升级验收时建议在服务器执行 `curl -sI http://127.0.0.1/assets/rui-insurance-logo.svg | grep -i content-type` 确认返回 `image/svg+xml`。
3. **默认路由与聚合接口变化**：默认入口 `/` 已迁移为统一工作门户「首页」（PDF 对比工作台迁至 `/compare/pdf`，兼容 `/home` 与 `/overview` 重定向及 `/compare/pdf?taskId=PC-...` 只读历史恢复），后端新增 `GET /api/v1/home/summary`（OpenAPI 路由 `109 → 110`），零新增数据库表、零新增端口、零新增后台进程。
4. **数据库增量索引补齐（`docs/mysql-migration-v3.sql` 第 `6d` 节）**：全幂等 `Expand-Only` 补齐 2 项首页聚合最新列表排序索引（`ix_batch_jobs_updated_at`、`ix_compare_tasks_source_created`），消除 `batch_jobs` 与 `compare_tasks` 排序 filesort；`alembic_version` 不变，无破坏性变更。
5. **全量部署、增量升级与回滚**：继续使用 `offline-install.sh`（首装）、`offline-upgrade.sh`（增量保留 `.env`/`.data`/`backend/.venv`/`vendor`）与 `offline-rollback.sh`（按需一键回滚），新增索引兼容旧版代码回滚。

### 2026-12-23 离线升级影响说明（数据库索引补齐、连接池回收、报告推送富文本与 `RiskName` 括号逗号修复）

1. **零新增离线依赖**：无需新增任何 Python wheel（仍为 99 个离线 wheel）、npm 包或离线 OCR 模型。
2. **数据库增量索引补齐（`docs/mysql-migration-v3.sql` 第 `6c` 节）**：全幂等 `Expand-Only` 补齐 8 项高频排序/清理/过滤索引（`ix_sessions_expires_at`、`ix_pdf_compare_tasks_created_at`、`ix_qingcloud_pdf_downloads_created_at`、`ix_notification_outbox_event_type`、`ix_notification_outbox_created_at`、`ix_ai_invocation_logs_stage`、`ix_ai_invocation_logs_status`、`ix_legal_holds_created_at`），并同步 `docs/mysql-schema.sql` 与 `v2.2` 中 `report_push_logs.created_at` 为 `DATETIME(6)`；`alembic_version` 仍为 `20261222_0011`，无破坏性变更。
3. **环境变量默认值更新**：`DATABASE_POOL_RECYCLE_SECONDS` 默认值由 `1800` 下调至 `300`（缩短 MySQL 空闲连接断开风险），已同步更新 `.env.example`、`deploy/env.example` 与 `UPGRADE_MANIFEST.json`。
4. **应用行为升级**：新增 Layout A 富文本 HTML 推送邮件（`multipart/alternative`，北京时间展示，按核心矩阵与缺页判定一致性）、`alerts_json.scheduleTimeOverride` 零 DDL 多时刻调度兜底、排队/待处理态停止动态跳秒，以及 `RiskName` 括号内逗号提取与全角归一化修复。

---

## 十二、现有内网实例从 `/civs` 安全迁移至 `/idiff` 操作方案

> **适用场景**：目标内网服务器此前已部署旧版 `/civs`（含 `civs.service` 或 `nohup` 模式），现需统一升级为 `/idiff` 部署目录与 `idiff.service` 服务名称，同时 **100% 保留** 现有 MySQL/SQLite 主库数据、`.env` 密钥配置、`.data/` 历史比对缓存与证据截图、离线 Python 3.11.18 运行时、`backend/.venv` 与 PP-OCRv4 模型资产。
> **状态说明**：本方案提供完整可执行步骤，实际内网服务器迁移需由现场运维在目标机执行并验收，切勿跳过备份步骤。

### 1. 迁移前确认与资产清点（不触碰数据库与业务源）

- 业务主库（MySQL `ppf` 或 SQLite `.data/print_platform.db`）、外部只读 Oracle 数据源与青云 S3 桶 **均无需重建或修改库名**，现有 Cookie（`civs_session` / `civs_csrf`）、加密上下文（`civs-aead-v1`）与环境变量保持 100% 向后兼容。
- 预先将新版增量升级包上传至目标机（如 `/tmp/`）并校验 SHA-256：

```bash
cd /tmp
sha256sum --check --strict idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz.sha256
rm -rf /tmp/idiff-upgrade && mkdir -p /tmp/idiff-upgrade
tar -xzf idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz -C /tmp/idiff-upgrade --strip-components=1
```

### 2. 停服与完整备份（以 root 或原运行用户执行）

```bash
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="/var/backups/idiff-migration-${STAMP}"
mkdir -p "${BACKUP_DIR}"

# 1) 停止旧实例（按实际托管方式二选一）
# 方式 A：systemd 托管
if systemctl list-unit-files | grep -q '^civs\.service'; then
  systemctl stop civs.service
fi
# 方式 B：非 root nohup 托管
if [ -x /civs/deploy/offline-nohup.sh ]; then
  bash /civs/deploy/offline-nohup.sh stop || true
fi

# 确认 8011 端口已释放（如改过端口，替换 8011）
ss -ltnp | grep ':8011' || echo "端口 8011 已空闲"

# 2) 备份配置与本地业务数据（.env 与 .data）
cp -a /civs/.env "${BACKUP_DIR}/.env.bak"
tar -czf "${BACKUP_DIR}/civs-data-${STAMP}.tar.gz" -C /civs .data

# 3) 如使用 MySQL 主库，迁移前务必留存可恢复的逻辑备份（库名按实际 DATABASE_URL 调整）
# mysqldump --login-path=idiff-backup --single-transaction --routines --triggers --events \
#   ppf > "${BACKUP_DIR}/ppf-${STAMP}.sql"
```

### 3. 目录原子迁移（`/civs` → `/idiff`）与 `.env` 路径修正

```bash
# 确保目标路径尚不存在，执行同分区原子移动（秒级完成，完整保留 .env / .data / .venv / vendor）
test ! -e /idiff
mv /civs /idiff

# 检查并修正 /idiff/.env 中指向旧路径 /civs 的绝对路径（如 STATIC_DIR、PDF 缓存目录、SQLite 路径等）
cp -a /idiff/.env "/idiff/.env.pre-idiff-${STAMP}"
sed -i 's|/civs/|/idiff/|g; s|="/civs"|="/idiff"|g' /idiff/.env
chmod 600 /idiff/.env

# 复核替换后的路径配置（脱敏仅查看路径行）
grep -E '^(STATIC_DIR|PDF_COMPARE_DIR|EVIDENCE_DIR|DOWNLOADED_|DATABASE_URL=sqlite)' /idiff/.env || true

# 如此前使用前置 Nginx，检查并同步 Nginx 中的 /civs 路径（若仅反向代理 http://127.0.0.1:8011 则无需修改）
grep -rn '/civs' /etc/nginx/ 2>/dev/null || echo "Nginx 未硬编码 /civs 路径"
```

> **关于 `backend/.venv` 虚拟环境路径**：由于 Python venv 的 `bin/python` 与脚本 shebang 中可能硬编码原 `/civs/backend/.venv/bin/python` 路径，迁移至 `/idiff` 后建议执行一次纯离线重建 venv（耗时约 30 秒，完全不联网，直接复用 `/idiff/vendor/python` 与 `/idiff/backend/vendor/wheels`）：
>
> ```bash
> cd /idiff
> rm -rf /idiff/backend/.venv
> bash /idiff/deploy/offline-install.sh --prepare-runtime
> bash /idiff/deploy/offline-install.sh
> ```

### 4. 执行新版增量升级并切换为 `idiff.service`

```bash
# 1) 对 /idiff 执行增量升级（自动备份旧运行文件至 /idiff/.upgrade_backups/<STAMP>，保留 .env / .data / OCR 模型）
cd /tmp/idiff-upgrade
bash deploy/offline-upgrade.sh /idiff

# 2) 按需执行 Alembic 增量迁移（生产 MySQL 须先经 DBA 审批执行，绝不对外部 Oracle 执行）
cd /idiff/backend
# .venv/bin/python -m alembic upgrade head
cd /idiff

# 3) 停用并移除旧 civs.service（systemd 模式），启用新 idiff.service
if [ -f /etc/systemd/system/civs.service ]; then
  systemctl disable civs.service || true
  mv /etc/systemd/system/civs.service "${BACKUP_DIR}/civs.service.bak"
  systemctl daemon-reload
fi
bash /idiff/deploy/offline-service.sh deploy

# 若为非 root nohup 模式，则执行：
# cd /idiff && bash deploy/offline-nohup.sh start
```

### 5. 迁移后验收与应急回滚

```bash
# 1) 服务状态与健康检查
systemctl status idiff.service --no-pager   # 或 bash /idiff/deploy/offline-nohup.sh status
curl -fsS http://127.0.0.1:8011/api/v1/health
bash /idiff/deploy/offline-verify.sh

# 2) 应急回滚（如迁移验收未通过，可快速还原至 /civs）
# systemctl stop idiff.service && systemctl disable idiff.service
# mv /idiff /idiff.failed-${STAMP}
# mv /idiff.failed-${STAMP} /civs   # 并还原 ${BACKUP_DIR}/.env.bak 与 civs.service.bak
```
