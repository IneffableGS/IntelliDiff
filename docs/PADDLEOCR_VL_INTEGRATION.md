# IntelliDiff × PaddleOCR-VL-1.8 / PP-OCRv5 离线集成与运维手册（最终集成收口版）

> **适用环境**：银河麒麟 V10（4C8G 纯 CPU 离线部署）+ IntelliDiff（`/civs` 离线压缩包部署）  
> **安全与核心红线**：`backend/app/services/pdf_compare/*` 保持 **0 字节修改**；默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`；确定性 PDF 引擎为唯一权威裁决源。

---

## 一、全链路系统集成与挂载状态（全部 7 处已实际完成代码挂载）

| 序号 | 挂载点 | 文件路径 | 状态 | 实际集成内容 |
|---|---|---|---|---|
| 1 | 后端主路由 | `backend/app/api/v1/router.py` | **已挂载** | 注册 `document_ai_router`（8 条 `/api/v1/document-ai/*` 路由） |
| 2 | 4 角色 RBAC 与 CSRF | `backend/app/services/rbac_policy.py` | **已挂载** | 全部 8 条路由纳入默认拒绝 RBAC 与双提交 CSRF 治理 |
| 3 | OpenAPI 契约快照 | `backend/tests/snapshots/openapi_v1_contract.json` | **已同步** | `routeCount` 更新至 `118` |
| 4 | FastAPI 生命周期 | `backend/app/main.py` | **已挂载** | 启动时隔离执行 `recover_interrupted_document_ai_jobs` 与 `get_document_ai_dispatcher().start(...)`（OFF 模式零启动）；停机时优雅调用 `.stop(timeout=5.0)` |
| 5 | PDF 自动触发钩子 | `backend/app/services/pdf_compare_store.py` | **已挂载** | `run_task()` 与 `_execute_queued_task()` 成功落盘后调用 `_maybe_auto_trigger_document_ai()`，透传真实 `is_batch` 防止绕过批量隔离，异常完全隔离不影响主裁决 |
| 6 | 系统诊断页 | `src/components/SystemDiagnosticsSection.tsx` | **已挂载** | 挂载 `<DocumentAiStatusPanel canAdmin={resolvedCanAdmin} />`（含实时探活、契约门禁、熔断重置及管理员远端忙碌审计确认表单） |
| 7 | PDF 对比工作台 | `src/components/RealPdfDualViewer.tsx` | **已挂载** | 挂载 `<DocumentAiEvidenceDrawer />`（支持人工按需复核当前页/困难页、任务取消、3s 状态轮询、页面刷新与切换任务自动恢复持久化证据） |

---

## 二、业务调用闭环路径

1. **自动按需调用路径**：`POST /api/v1/pdf-compare/tasks` → `pdf_compare_store.enqueue_task` / `_execute_queued_task` 确定性比对成功落盘 → `_maybe_auto_trigger_document_ai`（检查 `effective_mode != OFF`、`auto_trigger_on_pdf_complete == True` 与 `is_batch`） → `trigger_task_document_ai`（Outbox 原子占位 `PENDING_DB` → 锁保护 DB 提交 `QUEUED` → 提升 `QUEUED`） → `PersistentDocumentAIDispatcher` 原子领取 + 后台心跳续租 → `PaddleDocumentAIProvider` → DB 原子合并写入 `result_json["documentAi"]`（硬断言 `verdict`/`diffs`/`coreChecks` 零变更） → 前端展示。
2. **人工按需调用路径**：`RealPdfDualViewer` 点击「复核第 N 页」或「智能筛选困难页复核」 → `POST /api/v1/document-ai/tasks/{task_id}/run`（强制 `REVIEWER_PLUS` RBAC + CSRF + 操作审计） → 持久化队列调度与 Paddle 调用 → 前端 3s 轮询 `GET /api/v1/document-ai/tasks/{task_id}` 展示文本/表格证据与降级告警。

---

## 三、离线部署、幂等配置合并与回滚（严禁 `cat >>` 重复追加）

### 1. 创建持久化状态目录（严禁使用 `/tmp`）并幂等合并 `.env`
```bash
sudo mkdir -p /civs/.data/document_ai
sudo chown -R civs:civs /civs/.data/document_ai
sudo chmod 700 /civs/.data/document_ai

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
to_append = [
    line for line in tpl_path.read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.strip().startswith("#") and "=" in line
    and line.split("=", 1)[0].strip() not in existing_keys
]
if to_append:
    with env_path.open("a", encoding="utf-8") as f:
        f.write("\n# --- Document AI (idempotent merge) ---\n" + "\n".join(to_append) + "\n")
print(f"Merged {len(to_append)} new DOCUMENT_AI_* keys into /civs/.env")
PY
```

### 2. 本地全量回归与前端构建验证命令
```bash
git fetch origin && git checkout feat/paddleocr-vl-document-ai
pytest backend/tests/test_document_ai_integration.py \
       backend/tests/test_document_ai_phase2.py \
       backend/tests/test_document_ai_phase2_final.py \
       backend/tests/test_track_s1_rbac_and_sessions.py \
       backend/tests/test_track_t1_openapi_and_e2e_contract.py \
       backend/tests/test_pdf_compare.py \
       backend/tests/test_batch_api.py
npm run check
```

### 3. 内网真机契约与性能验收命令
```bash
# 使用非敏感合成样本完成 PP-OCRv5 轻量化验收并生成契约指纹
/civs/backend/.venv/bin/python /civs/scripts/verify_document_ai_intranet.py \
  --base-url http://APPROVED_MODEL_IP:8080 \
  --allowed-hosts APPROVED_MODEL_IP \
  --profile lightweight \
  --image /path/to/synthetic_sample.png \
  --timeout 30 --repeat 2 \
  --record-id INTRANET-ACCEPT-20261225-01 \
  --out /tmp/document_ai_acceptance.json
```

### 4. 配置级与版本级回滚
- **配置级即时回滚（秒级）**：在 `/civs/.env` 中设置 `DOCUMENT_AI_ENABLED=false` 与 `DOCUMENT_AI_MODE=off`，重启 `civs` 服务，外部调用立即归零。
- **版本级回滚**：执行原有 `/civs/deploy/offline-rollback.sh` 回退至升级前压缩包版本，`.data/document_ai/` 目录保留且不影响旧版运行。
