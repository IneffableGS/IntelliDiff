# IntelliDiff × PaddleOCR-VL-1.8 / PP-OCRv5 集成与离线部署手册

> **状态**：独立适配层、API 路由模块、前端展示组件与单元测试已落地于分支 `feat/paddleocr-vl-document-ai`；现有主路由挂载、RBAC/OpenAPI 快照同步、前端宿主页挂载与公司内网真机联调标记为 **`DEFERRED`（待本地/内网闭环）**。  
> **安全红线**：默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`；确定性 PDF 对比引擎（`backend/app/services/pdf_compare/*`）保持 0 字节变更，始终为唯一权威差异与裁决来源。

---

## 1. 架构设计与模块清单

新增独立、零第三方依赖的 Document AI 适配层，遵循最小侵入式与 `AGENTS.md` 受保护核心引擎不变量：

```text
backend/app/services/document_ai/
├── __init__.py         # 统一导出
├── protocol.py         # DocumentAIProvider 协议、模式/档位/Fail-Closed 状态码、TextBlock/TableBlock/PageParseEvidence
├── config.py           # DocumentAIConfig 环境变量加载、安全默认值、config_hash 缓存隔离指纹与脱敏序列化
├── security.py         # SSRF/远程 URL 拦截、PNG/JPEG/BMP 零依赖像素上限检查、密钥/Base64/身份证脱敏
├── circuit_breaker.py  # 线程安全三态熔断器（closed -> open -> half_open）
├── limiter.py          # 跨线程 + 可选 POSIX fcntl.flock 跨进程单并发锁、有界排队、客户端超时后冷却窗口
├── cache.py            # 有界 LRU + TTL 去重缓存（Key: content_sha256 + profile + model_version + config_hash）
├── normalizer.py       # /ocr 与 /layout-parsing 响应 Schema 校验、结构化转换与缺页 Fail-Closed 检测
├── paddle_client.py    # 零依赖 urllib HTTP 客户端（GET /health、POST /ocr、POST /layout-parsing，强制 Base64 与 returnMarkdownImages=false）
└── service.py          # DocumentAIService 门面、困难页筛选（select_difficult_pages）、观测指标环缓冲与只读 Overlay
```

配套交付物：
- **后端路由**：`backend/app/api/v1/document_ai.py`（`/api/v1/document-ai/status`、`/observability`、`/health-check`、`/circuit-breaker/reset`）
- **前端组件与类型**：`src/types/documentAi.ts`、`src/components/DocumentAiStatusPanel.tsx`、`src/components/DocumentAiEvidenceDrawer.tsx`（100% 遵循 `DESIGN.md` 直角切割玻璃 Token）
- **测试与内网验证工具**：`backend/tests/test_document_ai_integration.py`、`scripts/verify_document_ai_intranet.py`
- **离线环境变量模板**：`deploy/document-ai.env.example`

---

## 2. 运行模式与安全边界

| 模式 | 行为 | 是否允许修改确定性结论 |
|---|---|---|
| `off`（默认） | 完全关闭，0 次外部网络请求，零性能开销 | 否 |
| `shadow` | 按需调用并落盘辅助证据与观测指标，用于内网试点评估 | 否（`verdictMutated=false`） |
| `assist` | 经精度、性能与安全验收授权后，对困难页提供补充识别与复核证据 | 否（严禁消除真实差异或将 FAIL 降级为 PASS） |

**强制 Fail-Closed 规则**：
1. 远端主机（`VM-0-54-kylin`，4C8G 纯 CPU）同一时刻仅运行 `lightweight`（`PP-OCRv5`）或 `vl`（`PaddleOCR-VL-1.8`）之一；请求档位与配置档位不一致或远端返回 `404` 时映射为 `profile_mismatch` 并安全降级，**禁止 IntelliDiff 自动切换或重启远端服务**。
2. 发生超时（`ai_timeout`）、网络不可达（`ai_unavailable`）、返回页数少于预期（`ai_partial`）、熔断（`circuit_open`）、队列满（`queue_full`）或前次超时冷却中（`server_busy`）时，自动回退至原有确定性引擎与本地 RapidOCR/PaddleOCR 链路，**绝不判定保单一致**。
3. 批量核验默认受 `DOCUMENT_AI_BATCH_ALLOWED=false` 保护；VL 主模型默认受 `DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false` 保护，禁止进入常规同步比对与批量主链路。

---

## 3. 本地仓库挂载清单（合并前在本地开发环境完成）

因远端 MCP 通道在本轮无法透传已有单文件正文，为遵守「严禁基于猜测覆盖现有文件」原则，以下 5 处极简挂载请在本地检出分支 `feat/paddleocr-vl-document-ai` 后执行：

1. **挂载 API 路由**（`backend/app/api/v1/router.py`）：
   ```python
   from app.api.v1.document_ai import router as document_ai_router
   router.include_router(document_ai_router)
   ```
2. **注册 RBAC 权限策略**（`backend/app/services/rbac_policy.py`）：
   - `GET /api/v1/document-ai/status` → `roles={"auditor", "admin"}`、`scopes={"health:read"}`
   - `GET /api/v1/document-ai/observability` → `roles={"auditor", "admin"}`、`scopes={"health:read"}`
   - `POST /api/v1/document-ai/health-check` → `roles={"admin"}`
   - `POST /api/v1/document-ai/circuit-breaker/reset` → `roles={"admin"}`
3. **同步 OpenAPI 契约快照**（`backend/tests/snapshots/openapi_v1_contract.json`）：按新增 4 条路由更新快照并运行 `pytest backend/tests/test_track_t1_openapi_and_e2e_contract.py`。
4. **挂载前端组件**：
   - 在 `src/components/SystemDiagnosticsSection.tsx` 中挂载 `<DocumentAiStatusPanel canAdminReset={userRole === 'admin'} />`；
   - 在 `src/components/RealPdfDualViewer.tsx` 覆盖率条区域挂载 `<DocumentAiEvidenceDrawer overlay={engineTask.documentAi} />`。
5. **同步环境变量模板**：将 `deploy/document-ai.env.example` 段落追加至 `.env.example` 与 `deploy/env.example`。

---

## 4. 离线依赖、内网升级、联调与回滚操作

### 4.1 离线依赖说明
- **零新增 Python 第三方依赖**（`document_ai` 全部基于 Python 3.11 标准库 `urllib.request` / `ssl` / `struct` / `fcntl` / `threading`），沿用既有 99 个离线 wheelhouse，无需重新下载或打包新 wheel。
- **零新增 npm 依赖**，复用既有 `lucide-react` 与 `src/utils/api.ts`。

### 4.2 公司内网升级与联调步骤（无 Docker、无公网）

```bash
# 1) 在 IntelliDiff 服务器执行常规离线增量升级（保留 .env 与 .data）
sudo systemctl stop civs
cd /civs && ./deploy/offline-upgrade.sh

# 2) 追加默认关闭配置并确认原有功能零回归
cat /civs/deploy/document-ai.env.example >> /civs/.env
sudo systemctl start civs
./deploy/offline-verify.sh http://127.0.0.1:8001

# 3) 在模型机 VM-0-54-kylin 复核真实 CPU/IP 及前次超时请求状态（不可叠加提交）
hostname && hostname -I && nproc && free -h && swapon --show --bytes
bash /app/paddleocr-vl/scripts/status.sh
tail -n 100 /app/paddleocr-vl/logs/service.log

# 4) 在模型机受保护 scope 内完成 VL 长超时单页计时（前次请求结束后执行）
TIMEFORMAT=$'\nAPI elapsed time: %3R seconds'
time /app/paddleocr-vl/current/.venv/bin/python \
  /app/paddleocr-vl/tests/test_api.py \
  /app/paddleocr-vl/tests/samples/paddleocr_vl_demo.png \
  --profile vl --url http://127.0.0.1:8080 --expected-pages 1 --timeout 1800 \
  --out /app/paddleocr-vl/logs/smoke-api-vl-1800.json

# 5) 内网网络策略与鉴权网关审批通过后，在 IntelliDiff 服务器运行跨机联调脚本
/civs/backend/.venv/bin/python /civs/scripts/verify_document_ai_intranet.py \
  --base-url http://APPROVED_MODEL_IP:8080 \
  --profile lightweight \
  --image /path/to/synthetic_sample.png \
  --timeout 30
```

### 4.3 秒级止血与版本回滚
- **配置级即时止血**：将 `/civs/.env` 中 `DOCUMENT_AI_ENABLED=false` 后执行 `sudo systemctl restart civs`，立即 100% 恢复纯确定性引擎链路。
- **版本级回滚**：执行 `./deploy/offline-rollback.sh` 回退至上一 release 目录。
