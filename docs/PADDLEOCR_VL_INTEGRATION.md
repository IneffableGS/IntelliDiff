# IntelliDiff × PaddleOCR-VL-1.8 / PP-OCRv5 离线集成与运维手册（主干 `v1.0.0-docai-off-rc1` · 默认关闭）

> **适用环境**：银河麒麟 V10（纯 CPU 离线部署；`10.154.0.54` 历史记录存在 4C8G 与 8C16G 口径冲突，**实际硬件规格须在现场以只读命令核实**）+ IntelliDiff 原生离线压缩包部署（`10.154.0.73`；标准目录 `/idiff` / 服务 `idiff.service`；非 root 业务账号目录 `/home/ruiapp/idiff`；兼容存量未迁移 `/civs` / `civs.service`）  
> **安全与核心红线**：`backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py` 与 `backend/tests/ground_truth/baseline/*` 保持 **0 字节修改**；生产默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_MAX_CONCURRENCY=1`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`；确定性 PDF 引擎为唯一权威裁决源。  
> **版本、打包边界与契约门禁**：Document AI 适配层与 V2 策略模块（含在线依赖 `strategy/`）已合入 `main`（`eb2adea`），并在独立修复分支完成 `DEF-01 ~ DEF-12` 缺陷收敛；**离线正式运行包默认排除 `backend/app/services/document_ai/evaluation/` 纯研究评估目录**（仅保留于 Git 源码仓与独立评估包，不混入 `/idiff/backend/app`），同时完整保留在线依赖的 `strategy/`、`router_v2.py` 与内网实机验收/取证脚本。真实 `10.154.0.54` Paddle 服务端接口契约当前仍为 **`API_CONTRACT_SOURCE_INCOMPLETE`（`API_CONTRACT_VERIFIED=BLOCKED`）**，真实网络、模型推理耗时/精度、MySQL 并发与 Linux POSIX 锁（`IV-01 ~ IV-14`）均为 **`DEFERRED`**，未通过内网真机签字验收前严禁开启生产模型调用或 `ASSIST` 模式。

---

## 一、全链路系统集成与宿主挂载清单

| 序号 | 挂载点 | 文件路径 | 状态 | 实际集成内容 |
|---|---|---|---|---|
| 1 | 后端主路由 | `backend/app/api/v1/router.py` | **已挂载并验证** | 注册 `document_ai_router`（9 条 `/api/v1/document-ai/*` 路由，含 V2 管理员缓存清理 `POST /cache/clear`） |
| 2 | 4 角色 RBAC 与 CSRF | `backend/app/services/rbac_policy.py` | **已挂载并验证** | 全部 9 条路由纳入默认拒绝 RBAC 与双提交 CSRF 治理（`diagnosticLongRun` 仅限 `admin`） |
| 3 | OpenAPI 契约快照 | `backend/tests/snapshots/openapi_v1_contract.json` | **已同步并验证** | `routeCount` 更新至 `119`，与实时 OpenAPI 1:1 匹配 |
| 4 | FastAPI 生命周期 | `backend/app/main.py` | **已挂载并验证** | 启动时隔离执行 `recover_interrupted_document_ai_jobs`（同时覆盖活跃索引与 DB 孤儿 `RUNNING` 行）与 `get_document_ai_dispatcher().start(...)`（OFF 模式零启动）；停机优雅调用 `.stop(timeout=5.0)` |
| 5 | PDF 自动触发钩子 | `backend/app/services/pdf_compare_store.py` | **已挂载并验证** | `run_task()` 与 `_execute_queued_task()` 成功落盘后调用 `_maybe_auto_trigger_document_ai()`，服务端结合 `BatchJobItemRow` 二次溯源防止人工接口绕过批量隔离，异常完全隔离不影响主裁决 |
| 6 | 系统诊断页 | `src/components/SystemDiagnosticsSection.tsx` | **已挂载并验证** | 挂载 `<DocumentAiStatusPanel canAdmin={resolvedCanAdmin} />`（含实时探活、契约门禁、熔断重置及管理员远端忙碌审计确认表单） |
| 7 | PDF 对比工作台与历史恢复 | `src/components/RealPdfDualViewer.tsx`、`src/App.tsx`、`src/components/DocumentAiEvidenceDrawer.tsx` | **已挂载并验证** | 同时覆盖会话内双屏对比与 `/compare/pdf?taskId=PC-...` 页面刷新/历史任务只读恢复；按用户角色门控 `canTriggerDocumentAi`（仅 `reviewer`/`admin` 显示触发按钮，默认 `false`）；任务切换竞态保护、取消、3s 轮询与 `DESIGN.md` 直角视觉对齐 |

---

## 二、业务调用闭环与安全隔离说明

1. **自动按需调用路径**：`POST /api/v1/pdf-compare/tasks` → `pdf_compare_store.run_task` / `_execute_queued_task` 确定性比对成功落盘 → `_maybe_auto_trigger_document_ai`（检查 `effective_mode != OFF`、`auto_trigger_on_pdf_complete == True` 与 `is_batch`） → `trigger_task_document_ai`（服务端二次核查 `BatchJobItemRow.compare_task_id` 防绕过 → Outbox 原子占位 `PENDING_DB` → 跨进程锁保护 DB 提交 `QUEUED` → 提升 `QUEUED`） → `PersistentDocumentAIDispatcher` 原子领取 + 后台心跳续租 → `PaddleDocumentAIProvider` → DB 原子合并写入 `result_json["documentAi"]`（硬断言 `verdict`/`diffs`/`coreChecks` 零变更；观测日志提交完全异常隔离，杜绝 `PendingRollbackError`） → 前端展示。
2. **人工按需调用路径**：`RealPdfDualViewer` 或历史恢复面板点击「复核第 N 页」或「智能筛选困难页复核」 → `POST /api/v1/document-ai/tasks/{task_id}/run`（强制 `REVIEWER_PLUS` RBAC + 双提交 CSRF + 服务端批量归属校验 + 操作审计） → 持久化队列调度与 Paddle 调用 → 前端 3s 轮询 `GET /api/v1/document-ai/tasks/{task_id}` 展示只读证据与降级提示。
3. **跨平台兼容性说明（Windows 开发 / Linux 生产）**：
   - **进程探活 (`_pid_alive`)**：Linux/POSIX 保持 `os.kill(pid, 0)`；Windows 采用 Win32 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION) + GetExitCodeProcess`，杜绝 Windows `os.kill(pid, 0)` 误发 `CTRL_C_EVENT`。
   - **跨进程互斥锁**：Linux/POSIX 严格保持 `fcntl.flock(..., LOCK_EX)` 与 `0700`/`0600` 权限；Windows 采用 `msvcrt.locking` 补齐多进程测试互斥，零削弱 Linux Fail-Closed 保护。
   - **环境变量加载**：`DocumentAIConfig.from_env()` 在非 `pytest` 环境下优先读取进程环境变量，并以仓库 `.env` / `backend/.env` 作为低优先级回退，确保 `start.sh`、`systemd`、`offline-nohup.sh` 与直接 `uvicorn` 启动行为一致。

---

## 三、离线部署、幂等配置合并与回滚（严禁 `cat >>` 重复追加）

> 默认根目录为 `/idiff`（如为非 root 业务账号部署，替换为 `/home/ruiapp/idiff`；存量未迁移实例替换为 `/civs`）。

### 1. 创建持久化状态目录（严禁使用 `/tmp`）并幂等合并 `.env`
```bash
APP_DIR="/idiff"          # 非 root 部署可改为 /home/ruiapp/idiff；存量实例可改为 /civs
APP_USER="root"           # 非 root 业务账号可改为 ruiapp（与服务运行账号一致）

mkdir -p "${APP_DIR}/.data/document_ai"
chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}/.data/document_ai"
chmod 700 "${APP_DIR}/.data/document_ai"

"${APP_DIR}/backend/.venv/bin/python" - <<'PY'
import os
from pathlib import Path

app_dir = Path(os.environ.get("APP_DIR", "/idiff"))
env_path = app_dir / ".env"
tpl_path = app_dir / "deploy" / "document-ai.env.example"
existing_text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
existing_keys = {
    line.split("=", 1)[0].strip()
    for line in existing_text.splitlines()
    if line.strip() and not line.strip().startswith("#") and "=" in line
}
to_append = []
for raw in tpl_path.read_text(encoding="utf-8").splitlines():
    stripped = raw.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    k, v = stripped.split("=", 1)
    k = k.strip()
    if k in existing_keys:
        continue
    if k == "DOCUMENT_AI_STATE_FILE":
        to_append.append(f"{k}={app_dir / '.data' / 'document_ai' / 'runtime_state.json'}")
    else:
        to_append.append(f"{k}={v.strip()}")
if to_append:
    with env_path.open("a", encoding="utf-8") as f:
        f.write("\n# --- Document AI (idempotent merge, default OFF) ---\n" + "\n".join(to_append) + "\n")
print(f"Merged {len(to_append)} new DOCUMENT_AI_* keys into {env_path}")
PY
```

### 2. 离线升级打包与校验（开发/准备机执行）
```bash
# 生成全量离线包与增量升级包（自动纳入 Document AI 源码、模板与内网验证 CLI，零新增 wheel）
python3 scripts/build_idiff_offline_packages.py
```

### 3. 内网真机契约取证、Linux 锁与 MySQL 并发验收（内网测试环境执行）
```bash
# 3.0 【前置必须】真实 Paddle 服务端只读契约与宿主机规格取证（零推理，先在模型机/测试机执行）
/idiff/backend/.venv/bin/python /idiff/scripts/collect_paddle_contract_evidence.py \
  --base-url "http://10.154.0.54:<待确认端口>" \
  --allowed-hosts "10.154.0.54" \
  --out /tmp/paddle_contract_evidence.json

# 3.1 使用非敏感合成样本完成 PP-OCRv5 轻量化验收并生成契约指纹
/idiff/backend/.venv/bin/python /idiff/scripts/verify_document_ai_intranet.py \
  --base-url "http://10.154.0.54:<待确认端口>" \
  --allowed-hosts 10.154.0.54 \
  --profile lightweight \
  --image /path/to/synthetic_sample.png \
  --timeout 30 --repeat 2 \
  --record-id INTRANET-ACCEPT-20261229-01 \
  --out /tmp/document_ai_acceptance.json

# 3.2 Linux POSIX fcntl.flock、0700 目录权限与真实 MySQL 并发事务验收（已纳入离线包 scripts/）
/idiff/backend/.venv/bin/python /idiff/scripts/verify_intranet_linux_mysql.py \
  --test-mysql-url "<TEST_MYSQL_URL>"
```
> 若需验收 PaddleOCR-VL-1.8 档位，请将 `--profile vl --timeout 1800` 与模型机 `ACTIVE_PROFILE=vl` 对齐后单独记录冷/热耗时与内存峰值；未完成真实样本精度与耗时验收前，禁止开启 `DOCUMENT_AI_MODE=assist` 或 `DOCUMENT_AI_VL_ALLOWED_IN_SYNC=true`。

### 4. 内网受控测试配置模板（严禁作为生产默认值）
生产 `.env` 必须保持 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_MAX_CONCURRENCY=1`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`。  
仅在完成 `3.0` 契约取证并经授权进入内网测试窗口时，可在隔离测试实例临时配置如下参数（`<待确认端口>` 与鉴权头须以实机取证结果为准，严禁盲抄 `8080`）：
```dotenv
DOCUMENT_AI_ENABLED=true
DOCUMENT_AI_MODE=shadow
DOCUMENT_AI_BASE_URL=http://10.154.0.54:<待确认端口>
DOCUMENT_AI_ALLOWED_HOSTS=10.154.0.54
DOCUMENT_AI_BYPASS_PROXY=true
DOCUMENT_AI_MAX_CONCURRENCY=1
DOCUMENT_AI_CONNECT_TIMEOUT_SEC=5
DOCUMENT_AI_WRITE_TIMEOUT_SEC=30
DOCUMENT_AI_POOL_TIMEOUT_SEC=10
DOCUMENT_AI_SYNC_TOTAL_BUDGET_SEC=45
DOCUMENT_AI_BATCH_ALLOWED=false
DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false
DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false
```
> **安全红线与能力边界**：
> - `DOCUMENT_AI_ALLOWED_HOSTS` 为空时强制 **Fail-Closed** 拒绝一切出站探活与推理（`DEF-04` P0），并执行 DNS 解析校验与解析 IP 绑定以防 DNS Rebinding。
> - `DOCUMENT_AI_MAX_CONCURRENCY > 1` 在当前版本会显式降级为 `1` 并记录告警（`DEF-07`）；未来如需在 8C16G+ 环境开放多并发，须先完成真实单/多并发容量基准测试并引入多槽位租约池与独立单槽 `remoteBusyUncertain` 隔离后再经审批实施。
> - 表格解析结果当前透出 `Markdown 原文` 与 `HTML 原文`，`TableBlock.rows` 结构化单元格矩阵在真实 Paddle 表格契约核实前保持为空并已在前端如实声明（`DEF-12`）。

### 5. 配置级与版本级回滚
- **配置级即时回滚（秒级）**：在 `/idiff/.env`（或 `/home/ruiapp/idiff/.env` / `/civs/.env`）中设置 `DOCUMENT_AI_ENABLED=false` 与 `DOCUMENT_AI_MODE=off`，重启 `idiff.service`（或执行 `bash deploy/offline-nohup.sh restart`），外部调用立即归零。
- **V2 性能优化策略回退（保留 V1 安全治理）**：设置 `DOCUMENT_AI_PERF_OPT_ENABLED=false` 并重启服务即可回退至上一版整页双侧策略，同时保持单并发、跨进程状态锁、远端忙碌保护与 RBAC 有效。详见 [`docs/DOCUMENT_AI_PERF_V2_REPORT.md`](DOCUMENT_AI_PERF_V2_REPORT.md)。
- **版本级回滚**：执行 `bash deploy/offline-rollback.sh <STAMP>` 恢复升级前运行文件，`.data/document_ai/` 状态目录与数据库现有记录均不受破坏性影响。
