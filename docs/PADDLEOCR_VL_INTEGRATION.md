# IntelliDiff × PaddleOCR-VL-1.8 / PP-OCRv5 离线集成与运维手册（Phase 2 收口版）

> **适用环境**：银河麒麟 V10（4C8G 纯 CPU 离线部署）+ IntelliDiff（`/civs` 离线压缩包部署）  
> **安全与核心红线**：`backend/app/services/pdf_compare/*` 保持 **0 字节修改**；默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`；确定性 PDF 引擎为唯一权威裁决源。

---

## 一、Phase 2 架构与安全治理清单（已完成并推送）

1. **P0-1 跨进程共享状态 Fail-Closed（`state_store.py`）**：
   - 通过 `.initialized` 标记严格区分「首次初始化」与「初始化后状态文件丢失 / JSON 损坏 / Schema 损坏 / 权限或 I/O 异常」。
   - 任何异常均进入 `STATE_STORE_ERROR` + `remoteBusyUncertain=True` 阻断新推理，绝不静默重置为空闲。
2. **P0-2 持久化任务账本与单 Worker 调度（`orchestrator.py`）**：
   - 任务落盘于 `PdfCompareTaskRow.result_json["documentAi"]` 与跨进程 `persistentJobs` 账本，具备全局队列上限、原子领取、`workerInstanceId`、`fencingToken`、`leaseExpiresAt` 心跳续租与任务取消（`POST /api/v1/document-ai/tasks/{task_id}/cancel`）。
3. **P0-3 数据库并发一致性（`orchestrator.py`）**：
   - SQLite 使用跨进程 POSIX `fcntl.flock`（`.dbmerge.lock`）+ 线程锁；MySQL 使用 `SELECT ... FOR UPDATE` + `populate_existing=True` 绕过 ORM 缓存；查重与入队在同一原子事务完成；写入校验 `expected_job_id` / `expected_fencing_token` 并硬断言 `verdict` / `verdictCode` / `diffs` / `coreChecks` 零变更。
4. **P0-4 租约感知有界恢复（`orchestrator.py`）**：
   - `recover_interrupted_document_ai_jobs()` 仅按 `updated_at DESC` 有界扫描（默认 `max_scan_rows=100`），严格保护未过期活跃兄弟 Worker，仅标记租约过期任务为 `INTERRUPTED`，且不自动重跑以防远端叠加推理。
5. **P1-1 真实模型契约指纹门禁（`config.py`）**：
   - `compute_contract_fingerprint()` 绑定 `provider`、`profile`、`modelVersion`、请求/响应 Schema 哈希、字段映射版本、坐标规范、真实样本 `sampleSha256` 与验收记录号 `verificationRecordId`。未通过真机验收前，`ASSIST` 自动强制降级 `SHADOW`。
6. **P1-2 持久化状态目录治理（`config.py` / `state_store.py`）**：
   - 默认路径 `/civs/.data/document_ai/runtime_state.json`（权限 `0700`/`0600`），目录不可写时直接 Fail-Closed 阻断外部推理，**绝不静默退回 `/tmp`**，同时不影响确定性 PDF 对比。

---

## 二、入口挂载状态矩阵

| 挂载点 | 文件路径 | 状态 | 说明 |
|---|---|---|---|
| 1. 后端 API 主路由 | `backend/app/api/v1/router.py` | **已挂载并推送** | 已注册 `document_ai_router`（8 个端点） |
| 2. 4 角色 RBAC 与 CSRF 策略 | `backend/app/services/rbac_policy.py` | **已挂载并推送** | 全部 8 个 `/api/v1/document-ai/*` 路由纳入默认拒绝与 CSRF 治理 |
| 3. OpenAPI 契约快照 | `backend/tests/snapshots/openapi_v1_contract.json` | **已更新并推送** | `routeCount` 已更新至 `118` |
| 4. 前端诊断与证据组件 | `src/components/DocumentAiStatusPanel.tsx` / `DocumentAiEvidenceDrawer.tsx` | **组件已升级推送；宿主页挂载见下文第 3 节** | 因宿主页大文件未通过 MCP 全文读取，严禁猜测覆盖 |
| 5. 启动恢复与自动触发钩子 | `backend/app/main.py` / `backend/app/services/pdf_compare_store.py` | **待本地 3 行挂载（见下文第 3 节）** | 同上，保持最小精确补丁，不覆盖未读全文的现有文件 |

---

## 三、本地精确挂载步骤（仅需 4 处最小插入，零覆盖风险）

在本地检出 `feat/paddleocr-vl-document-ai` 后，按以下 4 处精确挂载：

1. **`src/components/SystemDiagnosticsSection.tsx`**（底部 `</section>` 前插入 2 行）：
   ```tsx
   import { DocumentAiStatusPanel } from './DocumentAiStatusPanel';
   // 在 </section> 结束标签前挂载：
   <DocumentAiStatusPanel canAdmin={true} />
   ```
2. **`src/components/RealPdfDualViewer.tsx`**（PDF 对比结果工具栏下方插入 2 行）：
   ```tsx
   import { DocumentAiEvidenceDrawer } from './DocumentAiEvidenceDrawer';
   // 在对比结果区挂载：
   <DocumentAiEvidenceDrawer
     taskId={compareTaskId}
     currentPage={currentPage}
     initialOverlay={compareResult?.documentAi ?? null}
     canTrigger={true}
   />
   ```
3. **`backend/app/main.py`**（`lifespan` 启动恢复段插入 4 行）：
   ```python
   from app.services.document_ai import recover_interrupted_document_ai_jobs
   with OrmSession(engine) as session:
       recover_interrupted_document_ai_jobs(session)
       session.commit()
   ```
4. **`backend/app/services/pdf_compare_store.py`**（单份 PDF 任务写入 `SUCCEEDED` 并 `commit()` 后插入 5 行自动触发钩子，默认由 `DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false` 控制关闭）：
   ```python
   from app.services.document_ai import get_document_ai_service, trigger_task_document_ai
   if get_document_ai_service().config.auto_trigger_on_pdf_complete:
       trigger_task_document_ai(
           session, session_factory, task_id=task_id,
           pdf_compare_dir=Path(settings.pdf_compare_dir),
           operator="auto_hook", trigger="auto", is_batch=False, async_mode=True,
       )
   ```

---

## 四、离线部署、幂等配置合并与回滚（严禁使用 `cat >>` 重复追加）

### 1. 幂等合并环境变量（升级前备份，重复执行安全）
```bash
sudo mkdir -p /civs/.data/document_ai
sudo chown -R civs:civs /civs/.data/document_ai
sudo chmod 700 /civs/.data/document_ai

# 幂等写入：仅补充 /civs/.env 中尚不存在的 DOCUMENT_AI_* 键，避免重复追加
python3 - <<'PY'
from pathlib import Path
env_path = Path("/civs/.env")
tpl_path = Path("/civs/deploy/document-ai.env.example")
existing_text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
existing_keys = {
    line.split("=", 1)[0].strip()
    for line in existing_text.splitlines()
    if line.strip() and not line.strip().startswith("#") and "=" in line
}
to_append = []
for line in tpl_path.read_text(encoding="utf-8").splitlines():
    if line.strip() and not line.strip().startswith("#") and "=" in line:
        key = line.split("=", 1)[0].strip()
        if key not in existing_keys:
            to_append.append(line)
if to_append:
    with env_path.open("a", encoding="utf-8") as f:
        f.write("\n# --- Document AI (idempotent merge) ---\n" + "\n".join(to_append) + "\n")
print(f"Merged {len(to_append)} new DOCUMENT_AI_* keys into /civs/.env")
PY
```

### 2. 内网真机验收与契约指纹生成
```bash
# 在 IntelliDiff 服务器执行（零新增 wheel 依赖）
/civs/backend/.venv/bin/python /civs/scripts/verify_document_ai_intranet.py \
  --base-url http://APPROVED_MODEL_IP:8080 \
  --allowed-hosts APPROVED_MODEL_IP \
  --profile lightweight \
  --image /path/to/synthetic_sample.png \
  --timeout 30 \
  --repeat 2 \
  --record-id INTRANET-ACCEPT-20261225-01 \
  --out /tmp/document_ai_acceptance.json
```

### 3. 配置级与版本级回滚
- **配置级即时回滚（秒级）**：在 `/civs/.env` 中设置 `DOCUMENT_AI_ENABLED=false` 与 `DOCUMENT_AI_MODE=off`，执行 `sudo systemctl restart civs`，外部调用立即归零。
- **版本级回滚**：执行原有 `/civs/deploy/offline-rollback.sh` 回退至升级前压缩包版本，`.data/document_ai/` 状态目录保留且不影响旧版运行。
