# IntelliDiff × PaddleOCR-VL-1.8 公司内网现场取证与分步联调操作手册

> **适用角色**：公司内网现场运维工程师、安全审批人员、IntelliDiff 应用负责人、业务质检负责人  
> **安全与门禁总纲**：
> 1. 阶段 1–6（只读事实取证）**不升级 IntelliDiff、不修改 Paddle 服务配置、不触发任何模型推理**。
> 2. 真实 `10.154.0.54` 接口契约未完成逐项核对签字前，必须维持 **`API_CONTRACT_VERIFIED=BLOCKED`** 与 **`INTRANET_INTEGRATION_READINESS=BLOCKED`**。
> 3. 生产配置默认保持 **`DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_MAX_CONCURRENCY=1`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`**；未完成 14 天受控 `SHADOW` 灰度观察与三方签字前，**严禁开启生产 `ASSIST` 模式或宣布 `PRODUCTION_READY=YES`**。
> 4. 标有 `<待现场确认>` 的参数严禁盲抄，必须按现场实测结果填写并记录于 [`docs/audit/PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md`](audit/PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md)。

---

## 〇、独立取证工具包准备与零依赖运行说明（无需升级现有系统）

独立取证包产物：`idiff-paddle-contract-evidence-kit.tar.gz`（及 `.sha256`）。

- **运行依赖**：`collect_paddle_contract_evidence.py` **仅使用 Python ≥ 3.8 标准库**，**零第三方 pip 依赖**（不依赖 `httpx`、`requests`、`fastapi` 或 IntelliDiff 后端代码）；`profile_paddle_cpu_bottleneck.sh` 仅依赖 Linux 基础命令（`bash`、`ps`、`ss`、`free`、`lscpu`）。
- **独立执行方式**：无需升级现有 IntelliDiff，无需修改任何服务配置，直接将压缩包上传至独立临时目录（如 `/tmp/idiff_contract_kit`）校验解压即可运行：
  ```bash
  sha256sum --check --strict idiff-paddle-contract-evidence-kit.tar.gz.sha256
  mkdir -p -m 0700 /tmp/idiff_contract_kit
  tar -xzf idiff-paddle-contract-evidence-kit.tar.gz -C /tmp/idiff_contract_kit --strip-components=1
  cd /tmp/idiff_contract_kit
  sha256sum --check --strict --quiet SHA256SUMS
  ```
- **Python 解释器选择优先级**：
  - 在 Paddle 服务器（`10.154.0.54`）：优先使用 `python3`（确认 `python3 --version` ≥ 3.8），或 Paddle 服务虚拟环境的 Python（如 `/app/paddleocr-vl/current/.venv/bin/python`，使用其 venv 可同时采集已安装的 `paddlepaddle`/`paddlex`/`paddleocr` 版本号）。
  - 在 IntelliDiff 服务器（`10.154.0.73`）：优先使用既有 `/idiff/backend/.venv/bin/python`（或 `/home/ruiapp/idiff/backend/.venv/bin/python` / `/civs/backend/.venv/bin/python`），也可使用系统 `python3`（≥ 3.8）。

---

## 一、Paddle 服务器（`10.154.0.54`）本机只读事实采集（零推理、零改配置）

> 本节全部命令在 **`10.154.0.54`** 执行，用于消除硬件口径冲突（4C8G vs 8C16G）、未知端口（预期 8080 尚未证实）及未知接口契约。

### 步骤 1：确认 Paddle 服务监听地址与实际端口
```bash
# 查看全部监听 TCP 端口及对应进程（严禁盲目假设为 8080 或 0.0.0.0）
ss -ltnp
# 如无 root 权限看不到进程名，可配合只读进程查看：
ps -eo pid,user,pcpu,pmem,rss,etime,args | grep -iE 'paddle|paddlex|uvicorn|gunicorn|fastapi' | grep -v grep
```
- **现场记录要点**：确认实际监听地址是 `0.0.0.0:<PORT>`、`10.154.0.54:<PORT>` 还是仅 `127.0.0.1:<PORT>`（若仅监听 `127.0.0.1`，跨机联调前须由模型服务负责人按内网安全规范评审后再变更监听绑定）。

### 步骤 2：核查 CPU、内存、Swap 与 cgroup 实际资源规格（解决 4C8G vs 8C16G 冲突）
```bash
lscpu | grep -E 'Model name|CPU\(s\)|Flags' | head -n 10
free -h
swapon --show
cat /etc/os-release
# 一键运行 Layer 1/2 只读诊断脚本（空载基线）
bash /tmp/idiff_contract_kit/profile_paddle_cpu_bottleneck.sh --out /tmp/paddle_054_idle_diag.txt
```
- **现场记录要点**：明确填写实测物理/逻辑 CPU 核数、可用内存、Swap 开关状态、cgroup 内存上限（`memory.limit_in_bytes` / `memory.max`）与 CPU 配额，终结 4C8G vs 8C16G 历史冲突。

### 步骤 3：确认模型服务版本与当前运行档位（`ACTIVE_PROFILE`）
```bash
# 使用模型服务实际 Python 解释器执行 --host-only 只读采集（自动采集 Python/Paddle/PaddleX/PaddleOCR 版本、安全白名单环境变量、cgroup 与监听端口）
PADDLE_PY="$(command -v python3)"   # 如模型服务运行在独立 venv，请替换为该 venv 的 python 路径
"${PADDLE_PY}" /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py \
  --host-only \
  --port <实测端口或填0> \
  --out /tmp/paddle_054_host_facts.json
```
- **检查输出**：核对 `/tmp/paddle_054_host_facts.json` 中的 `installedPaddleVersions`、`safeEnvVars.ACTIVE_PROFILE`、`linuxDetails.ssListenAll` 与 `linuxDetails.paddleProcesses`。

### 步骤 4：Paddle 服务器本机只读 API 契约取证（零推理）
```bash
# 在 10.154.0.54 本机通过回环或实测监听 IP 采集 /health、/openapi.json、/docs（默认零推理；如开启鉴权请加 --auth-token "$TOKEN" 且勿留痕至命令历史）
PADDLE_LOCAL_HOST="127.0.0.1"    # 如仅绑定 10.154.0.54 则改为 10.154.0.54
PADDLE_PORT="<步骤1实测端口>"

"${PADDLE_PY}" /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py \
  --base-url "http://${PADDLE_LOCAL_HOST}:${PADDLE_PORT}" \
  --allowed-hosts "${PADDLE_LOCAL_HOST}" \
  --out /tmp/paddle_054_local_contract.json
```
- **验收要点**：确认 `/health` HTTP 状态码与完整 JSON 键名（是否返回 `activeProfile` / `active_profile` / `modelVersion`）、`/openapi.json` 暴露的全部路径（是否确为 `/ocr` 与 `/layout-parsing`）及各接口 `requestContentTypes`（`application/json` vs `multipart/form-data`）。

---

## 二、网络权限申请与跨机只读契约取证（`10.154.0.73 → 10.154.0.54`）

### 步骤 5：网络权限申请与单向访问验证（`IV-01`）
1. **防火墙 / 安全组策略申请边界**：
   - **源地址**：`10.154.0.73`（IntelliDiff 主机）
   - **目的地址**：`10.154.0.54`（Paddle 模型主机）
   - **目的端口**：`TCP <步骤1实测端口>`（**仅单向放通**，禁止放通反向或公网路由）
2. **在 `10.154.0.73` 验证单向 TCP 连通性**：
   ```bash
   # 使用独立取证工具或 python3 单行只读 TCP 测试（严禁扫描无关端口）
   python3 -c 'import socket; s=socket.create_connection(("10.154.0.54", <实测端口>), timeout=5); s.close(); print("TCP_OK")'
   ```

### 步骤 6：IntelliDiff 服务器（`10.154.0.73`）远程只读 API 契约取证（`IV-02` / `IV-03`，零推理）
```bash
# 在 10.154.0.73 无需升级 IntelliDiff，直接运行独立取证包（自动绕过系统代理、禁重定向、零推理）
python3 /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py \
  --base-url "http://10.154.0.54:<实测端口>" \
  --allowed-hosts "10.154.0.54" \
  --out /tmp/idiff_073_remote_contract.json
```
- 同时在 `10.154.0.73` 核实宿主环境参数并填表：实际部署目录（`/idiff` / `/home/ruiapp/idiff` / `/civs`）、服务托管方式（`systemd` 单元名 vs `nohup`）、运行账号、Nginx `proxy_read_timeout` 与 `client_max_body_size`、测试 MySQL 地址及目录权限。

### 步骤 7：受控获取脱敏真实请求与响应样例（须人工显式授权，仅 1 次轻量小图）
> **严禁使用真实客户保单！** 仅使用不含任何 PII 的合成/脱敏小尺寸 PNG 样本（例如 `300×120` 合成测试图），且仅在确认 `10.154.0.54` 当前空闲且已明确 `ACTIVE_PROFILE` 后执行：
```bash
# 示例（若当前运行 lightweight 档位，--inference-route /ocr；若为 vl 档位，--inference-route /layout-parsing --inference-timeout 1800）
python3 /tmp/idiff_contract_kit/collect_paddle_contract_evidence.py \
  --base-url "http://10.154.0.54:<实测端口>" \
  --allowed-hosts "10.154.0.54" \
  --with-sample-inference \
  --sample-image /path/to/synthetic_non_pii_sample.png \
  --inference-route /ocr \
  --inference-timeout 60 \
  --out /tmp/idiff_073_sample_contract.json
```
- 输出 JSON 仅记录脱敏后的结构骨架（`redactedSchemaShape`、`errorCode` 及类型、耗时与字节数），不会保存原始敏感文本。

### 步骤 8：IntelliDiff 客户端契约逐项对照（解除 `API_CONTRACT_VERIFIED=BLOCKED` 唯一门禁）
将步骤 4、6、7 采集的 JSON 与下表逐项核对并填写至验收记录表：
1. **端点路径**：轻量化是否确为 `POST /ocr`、VL 是否确为 `POST /layout-parsing`、探活是否确为 `GET /health`；
2. **请求格式**：`Content-Type` 是否确为 `application/json`，入参是否为 `file`（Base64）+ `fileType`（`0=PDF, 1=Image`），可选开关名是否与服务端一致；
3. **响应封装**：顶层 `errorCode` 是否为整数 `0` 表示成功；OCR 是否位于 `result.ocrResults[].prunedResult.{rec_texts, rec_scores, rec_boxes}`；VL 是否位于 `result.layoutParsingResults[].{markdown.text, prunedResult.parsing_res_list, prunedResult.table_res_list}`；
4. **坐标系与表格**：坐标是否为像素 `[x0, y0, x1, y1]`（左上原点）或四点多边形；表格是否仅含 HTML/Markdown 或额外包含结构化单元格；
5. **鉴权与错误态**：是否需要鉴权头、400/401/403/429/503 返回格式。

> **门禁裁决**：
> - 若 **全部一致**：记录真实契约比对结论，方可解除 `API_CONTRACT_VERIFIED=BLOCKED` 进入后续步骤 9–14；
> - 若 **存在任何不匹配**（例如服务端使用 `multipart/form-data`、路由前缀不同或字段名不同）：**立即停靠！** 回传脱敏 JSON 骨架，先修正 IntelliDiff 客户端并重新打包回归，严禁带契约不匹配进入联调。

---

## 三、IntelliDiff 离线升级、默认关闭验证与实机基础验收（`10.154.0.73`）

### 步骤 9：离线增量升级、全源默认 OFF 门禁与回滚演练（`IV-12` / `IV-14`）
详细停服、SQLite 一致性备份与回滚命令见 [`docs/DEPLOY_OFFLINE_LINUX.md`](DEPLOY_OFFLINE_LINUX.md) 与 [`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`](DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md) 第三节，核心步骤：
1. 上传 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（首装用 `full` 包）及 `.sha256` 并执行 `sha256sum --check --strict`；
2. 停服并执行 `0700`/`0600` 备份（`.env`、`.data` 与 SQLite `backup()`）；
3. 独立临时目录解压后执行：`bash deploy/offline-upgrade.sh <APP_DIR> --enforce-docai-off`（自动整目录替换 `backend/app` 清除旧研究目录、零触碰 `.env`/`.data`/`.venv`/`.vendor`，并强制核验 `.env` / `systemd` / shell 全来源 Document AI 均为 OFF）；
4. 启动服务后执行 `./deploy/offline-verify.sh http://127.0.0.1:<APP_PORT>` 验证全源 OFF 与既有核心接口健康，抽检既有 PDF、多格式与批量核验 0 退化；
5. **紧急关闭与三级回滚预案**：
   - 秒级关闭：`.env` 设 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off` → 重启服务 → 复验 `./deploy/offline-verify.sh`；
   - 策略回退至 V1：`.env` 设 `DOCUMENT_AI_PERF_OPT_ENABLED=false` → 重启服务；
   - 版本级回滚：`bash deploy/offline-rollback.sh <STAMP>` → 重启并核验 `RELEASE.json` 与 `/api/v1/health`。

### 步骤 10：银河麒麟 Linux POSIX 锁与真实 MySQL 8.0 并发验收（`IV-13`）
```bash
# 使用隔离测试 MySQL 库执行（严禁指向生产业务库！）
<APP_DIR>/backend/.venv/bin/python <APP_DIR>/scripts/verify_intranet_linux_mysql.py \
  --test-mysql-url "mysql+pymysql://<TEST_USER>:<TEST_PASS>@<TEST_MYSQL_HOST>:3306/<TEST_DB>?charset=utf8mb4"
```
- 验证项：麒麟真机 `fcntl.flock` 多进程互斥、`0700`/`0600`（含 SQLite `-wal`/`-shm`）文件权限、MySQL `FOR UPDATE` 并发事务与断点续跑零锁死。

---

## 四、分阶段受控模型联调、SHADOW 业务验证与 14 天观察门禁

### 步骤 11：单页真实模型推理（`IV-04` / `IV-05` / `IV-06`）
严格遵循**先 `--dry-run` 预览调用数、绑定共享 `--state-file`、遇超时/忙碌立即停止**原则：
```bash
PADDLE_URL="http://10.154.0.54:<实测端口>"
STATE_FILE="<APP_DIR>/.data/document_ai/runtime_state.json"

# S0 健康探活（0 推理）
<APP_DIR>/backend/.venv/bin/python <APP_DIR>/scripts/verify_document_ai_intranet.py \
  --stage health --base-url "${PADDLE_URL}" --allowed-hosts "10.154.0.54" --profile lightweight

# S1 轻量 PP-OCRv5 单页冒烟（先加 --dry-run 核对 plannedRemoteModelCalls，确认后去掉 --dry-run）
<APP_DIR>/backend/.venv/bin/python <APP_DIR>/scripts/verify_document_ai_intranet.py \
  --stage ocr-smoke --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "10.154.0.54" \
  --profile lightweight --pdf /path/to/sanitized_sample.pdf --page 1 --repeat 2 --timeout 60 \
  --record-id "INTRANET-S1-$(date +%Y%m%d)" --out /tmp/s1_ocr_smoke.json --dry-run

# S2 PaddleOCR-VL-1.8 维护窗口单页推理（仅当 10.154.0.54 确认为 ACTIVE_PROFILE=vl 且空闲；严格 1 次调用）
# 同步在 10.154.0.54 运行 profile_paddle_cpu_bottleneck.sh --samples 12 --interval 5 采集资源峰值
<APP_DIR>/backend/.venv/bin/python <APP_DIR>/scripts/verify_document_ai_intranet.py \
  --stage vl-single --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "10.154.0.54" \
  --profile vl --pdf /path/to/sanitized_sample.pdf --page 1 --timeout 1800 \
  --record-id "INTRANET-S2-$(date +%Y%m%d)" --out /tmp/s2_vl_single.json --dry-run
```

### 步骤 12：`SHADOW` 模式受控端到端业务验证与故障演练（`IV-07` / `IV-08` / `IV-09` / `IV-10`）
1. 仅在隔离测试实例 `.env` 临时启用受控 `SHADOW` 配置（严禁开启 `ASSIST`、批量与同步 VL）：
   ```dotenv
   DOCUMENT_AI_ENABLED=true
   DOCUMENT_AI_MODE=shadow
   DOCUMENT_AI_BASE_URL=http://10.154.0.54:<实测端口>
   DOCUMENT_AI_ALLOWED_HOSTS=10.154.0.54
   DOCUMENT_AI_BYPASS_PROXY=true
   DOCUMENT_AI_MAX_CONCURRENCY=1
   DOCUMENT_AI_CONNECT_TIMEOUT_SEC=5
   DOCUMENT_AI_WRITE_TIMEOUT_SEC=30
   DOCUMENT_AI_POOL_TIMEOUT_SEC=10
   DOCUMENT_AI_SYNC_TOTAL_BUDGET_SEC=45
   DOCUMENT_AI_LIGHTWEIGHT_TIMEOUT_SEC=30
   DOCUMENT_AI_VL_TIMEOUT_SEC=180
   DOCUMENT_AI_VL_DIAGNOSTIC_TIMEOUT_SEC=1800
   DOCUMENT_AI_BATCH_ALLOWED=false
   DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false
   DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false
   ```
2. **业务全链路核验**：
   - 登录管理员账号查看「系统设置 → 系统诊断」，确认 11 态就绪诊断如实展示档位匹配/不匹配与契约校验态；确认非管理员（`auditor`/`reviewer`/`viewer`）不可触发 `GET /status?probe=true`（返回 `403`）；
   - 在 PDF 对比工作台手动触发单页 `SHADOW` 复核，核对结果持久化、刷新历史恢复（`/compare/pdf?taskId=PC-...`）与确定性主裁决/核心字段 0 变更；
   - 执行真实服务重启（`systemctl restart idiff.service`）后复测相同文档确认跨重启 L2 缓存命中（远端推理调用=0）；
   - 演练超时触发 `remoteBusyUncertain` Fail-Closed → 核实 `/health` 与熔断重置均不绕过保护 → 在 `10.154.0.54` 确认无残留推理进程后，由管理员提交 `ack-idle` 审计解除并核对操作审计日志。

### 步骤 13：真实业务精度与性能验收（`IV-11` / `IV-V2-01` ~ `IV-V2-05`）
- 按 [`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`](DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md) 第二节，使用内网授权脱敏样本（覆盖 18 类业务场景，严禁上传公网或入库 Git）及双人盲标人工 Ground Truth，完成 **Arm 0（OFF）vs Arm 1（V1）vs Arm 2（V2 冷启动）vs Arm 3（V2 热启动/重启）** 四臂独立对照：
  - 记录真实冷/热 P50/P95/P99 耗时、模型机 CPU/RSS/Swap/cgroup `failcnt`；
  - 核实相对本地 OCR 基线（Arm 0）确有可复现的正向证据增量，且确定性主裁决零退化。

### 步骤 14：延续 14 天 `SHADOW` 灰度观察门禁与后续审批红线
延续 [`docs/phase4a/INTRANET_MODEL_VALIDATION_CHECKLIST.md`](phase4a/INTRANET_MODEL_VALIDATION_CHECKLIST.md) 确立的四级渐进门禁，严禁跳级：
1. **门禁 0（默认关闭）**：离线升级上线初始态，`DOCUMENT_AI_ENABLED=false`、`MODE=off`；
2. **门禁 1（人工按需 `SHADOW`）**：须步骤 1–12 全部 `PASS`，模型机无 OOM / 无 Swap 抖动，保持批量关闭、自动触发关闭、同步 VL 关闭、单并发=1；
3. **门禁 2（非批量困难页自动 `SHADOW`）**：须门禁 1 + 步骤 13 真实样本对照达标（`routingPrecision >= 0.85`、`wastedCallRate <= 0.15`、正向有效证据增量）；
4. **门禁 3（评估 `ASSIST` 受控辅助复核）**：
   - 真实契约指纹 6 项绑定全部校验通过（`contractVerification.verified=true`）；
   - **连续 14 天受控 `SHADOW` 灰度观察期内**：零确定性权威裁决漂移、零敏感信息泄漏、零 OOM/资源失控、零未收敛任务堆积；
   - **永久不可突破红线**：即便获批进入 `ASSIST` 模式，Document AI 仍仅作为只读辅助证据，**严禁自动消除确定性差异、覆写最终裁决或修改 `coreChecks` 核心字段护栏**。
