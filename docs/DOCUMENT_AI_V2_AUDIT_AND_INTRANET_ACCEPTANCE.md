# IntelliDiff × Paddle Document AI V2 独立事实审计、真实业务验收矩阵与麒麟 V10 实机操作手册

> **文档定位**：本手册整合 V2 独立事实审计结论、6+1 项残余缺陷收敛记录、18 场景真实业务测试矩阵、人工真值（Ground Truth）标注规范、银河麒麟 V10 x86_64 无网离线实机部署/验收/排障/回滚逐条命令及内网验收结果采集模板。  
> **安全与门禁红线**：默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`；禁止将任何真实客户保单 PDF、敏感数据或模型凭据提交至 Git；内网实机验收签字前严禁在生产开启外部模型调用。

---

## 一、独立事实审计报告与残余缺陷收敛

### 1.1 Git 基线、PR 继承关系与受保护核心指纹核验
- **权威主干 `main`**：`42b4e7ae8e014d92586d12b8f130dad5de7bb8cd`（含已合入 PR #7 `bed59f4` 及封存标签 `v1.0.0-docai-off-rc1`）。
- **V2 专项分支**：`feat/document-ai-performance-optimization`（Draft PR #8，严格基于 `main` `42b4e7a` 衍生，`merge-base == main`）。
- **受保护核心零侵入核验**：
  - `backend/app/services/pdf_compare/*`：**0 字节修改**
  - `backend/app/services/execution_governance.py`：**0 字节修改**
  - `backend/tests/ground_truth/baseline/*`：**0 字节修改**
  - 应用主库 ORM/DDL：**0 新增表、0 DDL 变更**；离线依赖：**0 新增 Python wheel / npm 包**。

### 1.2 独立代码审计检出并收敛的 7 项残余缺陷（`AUD-V2-01` ~ `AUD-V2-06`）

| 缺陷编号 | 严重度 | 定位模块 | 审计检出事实与潜在风险 | 修复方案 | 专项回归测试 |
|---|---|---|---|---|---|
| **`AUD-V2-01`** | **P0** | `strategy/insurance_domain.py` | `has_sensitive_numeric_or_clause_signal()` 仅覆盖金额/日期/核心词，遗漏否定词与极性反转词（`不承担`/`免除`/`除外`/`不含`/`不适用`/`不得`等），导致纯文字责任翻转条款仅按普通文本紧缩裁剪 | 新增 `_NEGATION_POLARITY_RE` 纳入敏感信号判定，确保否定/极性变更强制获得 KV 上下文扩展与 200 DPI 高清保护 | `test_aud_v2_01_negation_polarity_clause_gets_kv_context_and_high_dpi` |
| **`AUD-V2-02`** | **P0** | `router_v2.py` | 当 `result_json` 缺少 `oldPages`/`newPages` 明细（真实确定性对比输出常见形态）时，`assess_side_evidence()` 将 `native_quality` 默认置 `1.0`，导致另一侧在**无正面干净原生证据**下被误判 `is_clean_native=True` 并错误跳过（单侧误信任隐患） | 新增 `has_explicit_native_evidence` 强门控；仅当明确观测到该侧 `textExtractable=True` 且有正向文本元数据（`charCount > 0` 或 `nativeVerified=True`）才允许判定干净原生；缺失元数据时 Fail-Closed 保留双侧 | `test_aud_v2_02_missing_side_page_meta_never_falsely_trusted_for_single_side_skip` |
| **`AUD-V2-02b`** | **P1** | `router_v2.py` | `extract_page_alignments()` 遍历单侧 `uninspectedRegions`（如 `side="new", newPage=1`）时，未检查 `newPage=1` 是否已被 `pageMatches` 对齐，错误额外追加一条 `(None, 1)` 伪插页记录 | 维护 `covered_old` / `covered_new` 已对齐页集合，仅对尚未在 `pageMatches` 出现的页面补充兜底对齐对 | `test_aud_v2_02_missing_side_page_meta_never_falsely_trusted_for_single_side_skip` |
| **`AUD-V2-03`** | **P0** | `roi_renderer.py`, `orchestrator.py` | ① `extract_roi_candidates_from_result()` 在打开 PDF 前默认按竖版 A4（`595.28×841.89`）截断坐标，导致横版/90°旋转页 `x > 595.28` 的 ROI 被提前裁断；② 编排器仅对局部 ROI 做像素→PDF 逆映射，整页模式保留像素坐标，造成同一接口返回两套不兼容坐标系 | ① 规划阶段传 `page_rect=None` 不做竖版预截断，在 `render_pdf_region_png()` 中按真实 `page.rect` 精确裁剪；② 编排器对 ROI 与整页统一执行逆映射到 `pdf_points_top_left_v1` 并显式标注 `coordinateSpace` | `test_aud_v2_03_landscape_roi_not_clamped_prematurely_and_full_page_coords_mapped` |
| **`AUD-V2-04`** | **P0** | `state_store.py` | 长耗时 VL 推理期间后台心跳续租了 `persistentJobs` 与 `inFlight`，但未同步续租 `singleFlight[cache_key].expiresAtEpoch`，可能导致跨进程观察者误判存活领导者超时并误触发 `remoteBusyUncertain` | 在 `renew_in_flight_lease()` 同一跨进程原子锁内同步续租匹配 `leaderRequestId` + `leaderPid` 的活跃 `singleFlight` 租约 | `test_aud_v2_04_heartbeat_renews_single_flight_leader_lease_atomically` |
| **`AUD-V2-05`** | **P1** | `service.py`, `paddle_client.py`, `orchestrator.py`, `persistent_cache.py` | ① 遥测按 `status.value` 推断 `actualRemoteCalls`，本地未发网请求（如取消/阻断）会被误计入远端调用；② `requestBuildMs` 未独立实测；③ SQLite WAL `-wal`/`-shm` 伴生文件未加固 `0600` 权限，且 `clear()` 未执行 `PRAGMA wal_checkpoint(TRUNCATE)` 物理清空 WAL 残留 | ① `metadata["remoteInvoked"]` 仅在真实进入 `provider.parse_page()` 置 `True`；② 实测 `last_request_build_ms` 并与 `networkApiMs` 准确分离；③ 加固 `-wal`/`-shm` 为 `0600` 并在清理/过期淘汰时执行 `PRAGMA wal_checkpoint(TRUNCATE)` | `test_aud_v2_05_telemetry_does_not_overcount_blocked_requests_and_measures_build_ms` |
| **`AUD-V2-06`** | **P1** | `evaluation/perf_v2_benchmark.py` | 原消融脚本调用 `async_mode=False`，导致 `--profile vl` 全部命中同步保护门禁输出 0 调用，未能验证 VL 异步消融 | 改为走真实异步持久化队列（`async_mode=True` → `claim_next_queued_job` → `execute_claimed_document_ai_job`），完整验证 `lightweight` 与 `vl` 双档位 A–F 消融 | `test_aud_v2_06_vl_async_ablation_runs_complex_tables_and_blocks_ordinary_ocr_escalation` |
| **`AUD-V2-07`** | **P1** | `persistent_cache.py`, `orchestrator.py`, `api/v1/document_ai.py` | ① L2 过期条目仅在下次写入时淘汰，服务重启后过期保单文本可能滞留磁盘；② 缓存命名空间未纳入登录主体的单位隔离维度（`org_name`） | ① `_init_l2_safe()` 启动时立即清除 `expires_at <= now` 条目并执行 `PRAGMA wal_checkpoint(TRUNCATE)`；② 命名空间绑定 `org_scope:doc_type` 实现跨机构/跨权限隔离 | `test_aud_v2_07_startup_expired_cache_purge_and_org_scoped_isolation` |

### 1.3 2026-12-29 独立全链路审计与 12 项缺陷收敛（`DEF-01` ~ `DEF-12`）

独立全链路源码审计与 38 项本地独立 HTTP Mock 实测进一步检出并收敛 12 项缺陷（含 1 项升格 P0 安全阻断项、5 项 P1、5 项 P2、1 项 P3），全量不触碰 42 个受保护核心文件与既有数据库 DDL：

| 缺陷编号 | 严重度 | 定位模块 | 根因与修复要点 | 验证状态 |
|---|---|---|---|---|
| `DEF-01` | P1 | `normalizer.py`, `persistent_cache.py`, `service.py` | 严格校验 OCR/VL 必需与嵌套字段类型、数值范围与几何坐标；升级 `NORMALIZER_PROTOCOL_VERSION="norm-v3"` 并在启动期清理历史旧版本缓存与 WAL 残留；合法空结果不入长期缓存 | 已收敛（本地验证 PASS） |
| `DEF-02` | P1 | `normalizer.py`, `service.py` | `_parse_error_code()` 严格拒绝布尔值/浮点/非法字符串并安全降级；`service.py` 将 Single-Flight 领导者释放纳入 `try/finally` 杜绝异常租约泄漏 | 已收敛（本地验证 PASS） |
| `DEF-03` | P1 | `paddle_client.py` | 移除英文报错字符串匹配，新增跨语言 `classify_network_exception()`（基于异常类、`errno`/`winerror` 与请求发送阶段），严格区分建连前失败（不置 `remoteBusyUncertain`）与发送后超时/断连（保守保持 `remoteBusyUncertain=True`） | 已收敛（本地验证 PASS） |
| `DEF-04` | **P0** | `security.py`, `paddle_client.py` | `DOCUMENT_AI_ALLOWED_HOSTS` 为空强制 Fail-Closed；拦截八进制/十六进制/整数 IPv4、内嵌凭据、非法 Scheme/公网地址，并执行 DNS 解析校验 + 解析 IP 连接绑定防 DNS Rebinding | 已收敛（本地验证 PASS） |
| `DEF-05` | P1 | `orchestrator.py`, `api/v1/document_ai.py` | 同步调用增加预算守卫（`<45s` 低于 Nginx 60s）与执行前释放请求 DB Session；新增 `claim_specific_queued_job()` 按指定 `job_id` 定向领取，消除并发同步孤儿 `QUEUED` 占位并补齐启动期孤儿清理 | 已收敛（本地验证 PASS） |
| `DEF-06` | P1 | `scripts/build_civs_offline_packages.py` | 离线运行包纳入 `verify_intranet_linux_mysql.py` 与 `collect_paddle_contract_evidence.py`，排除纯研究目录 `services/document_ai/evaluation/`（保留在线必需 `strategy/`），并由干净分支构建 `dirty=false` 全量/升级包 | 已收敛（本地验证 PASS） |
| `DEF-07` | P2 | `config.py` | `DOCUMENT_AI_MAX_CONCURRENCY > 1` 显式降级为 `1` 并输出/上报结构化告警，消除配置宣称与单槽运行语义割裂（多并发架构须待真实容量验收后再实施） | 已收敛（本地验证 PASS） |
| `DEF-08` | P2 | `DocumentAiStatusPanel.tsx`, `documentAiReadiness.ts`, `paddle_client.py` | 11 态就绪解析清晰区分未启用/未配置/不可达/HTTP 可达但档位未知或不匹配/熔断/远端状态不确定/契约未验证；兼容 `activeProfile` 与 `active_profile` | 已收敛（本地验证 PASS） |
| `DEF-09` | P2 | `paddle_client.py`, `config.py` | 迁移至既有离线 wheel `httpx.Client` 实现独立 Connect/Read/Write/Pool 超时、连接复用与有界流式响应读取；显式废弃死配置 `DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC`（不自动解锁远端不确定态） | 已收敛（本地验证 PASS） |
| `DEF-10` | P2 | `service.py`, `normalizer.py`, `paddle_client.py` | Schema 失败正确计入 `remote_invoked=True`；HTTP 400/422 归类 `INPUT_REJECTED` 不触发全局熔断；HTTP 429 归类 `SERVER_BUSY` 并解析建议性 `Retry-After`；保留 `0.0` 置信度不误转 `None` | 已收敛（本地验证 PASS） |
| `DEF-11` | P2 | `api/deps.py`, `api/v1/{document_ai,pdf_compare}.py`, `pdf_compare_store.py`, `orchestrator.py` | 统一 `GET /status?probe=true` 与 `POST /health-check` 为 `ADMIN_ONLY`；修复 `request.state.principal` 真实取值，贯通手工/自动触发 `org_scope` 并在缺机构时回退 `task:<id>` 防止共享全局缓存污染 | 已收敛（本地验证 PASS） |
| `DEF-12` | P3 | `DocumentAiStatusPanel.tsx`, `DocumentAiEvidenceDrawer.tsx`, `docs/*` | 清除前端硬编码服务器绝对路径与冲突 `4C8G` 口径（标记 4C8G vs 8C16G 待现场核实），如实声明 `TableBlock.rows` 能力边界与中文术语统一 | 已收敛（本地验证 PASS） |

### 1.4 资源竞争与批量隔离审计核实
- **批量核验 vs 人工复核**：服务端 `_is_batch_compare_task()` 强制核查 `BatchJobItemRow.compare_task_id` 与任务元数据，默认 `DOCUMENT_AI_BATCH_ALLOWED=false` 下批量任务**完全不占用**外部 Paddle 并发槽位与持久化队列；交互式 PDF 确定性比对运行于独立 `spawn` 子进程，外部 Document AI 仅在异步旁路后台线程执行，**绝不阻塞同步对比主链路**。

---

## 二、内网真实业务测试矩阵与人工真值（Ground Truth）标注规范

### 2.1 18 场景真实文档测试矩阵（内网授权脱敏样本集）

| 用例编号 | 文档类型 / 载体 | 测试场景与变异重点 | 预期路由与策略 | 核心验收指标 |
|---|---|---|---|---|
| `M01` | 原生矢量电子保单 | 完全健康一致（基准 vs 目标） | L1 确定性引擎，**0 次远端模型调用** | 裁决 `一致`、外部调用=0、耗时无回归 |
| `M02` | 原生矢量电子保单 | 纯文字单处金额变更（`100,000.00` → `100,000.50`） | L1 确定性已覆盖（或单侧按需） | 金额小数点 100% 检出，裁决不可覆写 |
| `M03` | 混合型 PDF（原生+扫描） | 基准原生清晰、目标为扫描页，保费差 `0.01` 元 | **单侧调用**（仅目标侧）+ **数值 ROI (200 DPI)** | 单侧触发、KV 标签+金额+单位完整、坐标映射偏差 `< 3pt` |
| `M04` | 纯扫描电子保单 | 低置信度 OCR（模糊/低对比度）保单号/日期差 | 双侧 PP-OCRv5（或授权档位）+ ROI/整页 | 保单号、生效日、保险期间 0 漏检 |
| `M05` | 异常编码 PDF | CMap / ToUnicode 乱码或 PUA 字符替换页 | 触发远端视觉交叉证据，Fail-Closed 禁发一致 | 乱码页显式标注，不误判一致 |
| `M06` | 保险合同条款 | **否定词/极性翻转**（`承担` ↔ `不承担`、`含` ↔ `不含`） | 触发 `expanded_context` + 200 DPI 保护 | 极性反转 100% 保留上下文不截断 |
| `M07` | 保险合同 / 批单 | **正负号、百分比、单位、短整数**（`-5.2%` vs `+5.2%`、`90天` vs `180天`、`万元` vs `元`） | 数值敏感 ROI + 200 DPI 无损 PNG | 符号/小数点/短整数/单位 0 漏检 |
| `M08` | 电子保单 / 说明书 | 复杂**现金价值表 / 利益演示表**（单页完整表） | `table_region` ROI 或 VL 异步（表头+行列标签完整） | 表格行列错位与数值单元格 0 漏检 |
| `M09` | 产品说明书 | **跨页续表 + 合并单元格** | **安全回退整页**（`cannot_safely_crop=True`） | 绝不截断续表，显式标注跨页覆盖范围 |
| `M10` | 产品说明书 | 多栏保险条款 + 小字号脚注 | 复杂版面触发 VL 异步（或轻量降级+人工复核） | 跨栏串行与脚注不丢字 |
| `M11` | 电子保单 | **插页、删页、页码错位与重排**（如 `old P3 ↔ new P5`） | `pageMatches` 真实对齐，不按同页码错配 | 准确提取 `old P3` 与 `new P5`，`alignmentType` 准确 |
| `M12` | 扫描保单 / 批单 | **90°/180°/270° 旋转页面与非零 CropBox** | 旋转自适应裁剪 + 逆坐标映射 | 逆映射回 PDF 坐标与真实文字框 IoU `≥ 0.70` |
| `M13` | 重复电子保单 | 相同文档二次核验（同进程 L1 + 重启后 L2） | **L0 缓存命中**，0 次新增远端调用 | 冷→热 L1→重启 L2 均命中，`pageNo` 正确重绑定 |
| `M14` | 相似保单对抗集 | **视觉高度相似但单数字不同**（`100,000.00` vs `100,000.01`） | 不同 SHA-256，**禁止错误缓存复用** | 严格独立推理，0 误命中 |
| `M15` | 高并发相同请求 | 两个任务并发触发完全相同区域 | **Single-Flight 合并**为 1 次远端调用 | 合并成功，取消等待者不中断领导者 |
| `M16` | 多区域异常恢复 | 区域 1 完成后强杀进程并重启恢复 | 断点续跑跳过区域 1，仅跑区域 2 | 已完成区域 0 重复推理，状态一致 |
| `M17` | 故障与超时保护 | 远端超时 / 503 / 畸形 JSON / 404 档位不匹配 | 触发 `remoteBusyUncertain` Fail-Closed | 不重提、不叠加、`/health` 与熔断重置不绕过、仅管理员 `ack-idle` 可解除 |
| `M18` | 批量隔离与 RBAC | 批量任务人工触发尝试 + 4 角色权限越权 | `batch_blocked` / `403` / CSRF 阻断 | 批量零外调，`viewer` 不可触发，`admin` 专享清理缓存与 `diagnosticLongRun` |

### 2.2 人工真值（Ground Truth）标注规范（严禁模型自标）
1. **禁止模型输出直接作为 GT**：所有真值必须由业务质检人员直接对照原始授权 PDF 视觉核验后人工录入，严禁复制 PaddleOCR / RapidOCR / LLM 输出作为标准答案。
2. **双人盲标与仲裁**：每份验收样本由 2 名标注员独立标注关键字段值、表格关键单元格、差异位置（页码 + PDF 坐标框）与最终业务一致性结论；存在分歧的条目由第 3 名资深核保/质检复核员仲裁定稿。
3. **脱敏与零入库红线**：真实保单原件与 GT JSON 仅存放于公司内网受控目录（如 `/data/idiff-acceptance-gt/`，`chmod 700`），**严禁上传公网或提交至 Git 仓库**。
4. **四臂独立对照口径**：

| 对照臂 | 配置方式 | 度量目标 |
|---|---|---|
| **Arm 0（安全基线）** | `DOCUMENT_AI_ENABLED=false`（OFF） | 确定性引擎权威准确性、吞吐、零外调基线 |
| **Arm 1（V1 策略）** | `DOCUMENT_AI_ENABLED=true` + `DOCUMENT_AI_PERF_OPT_ENABLED=false` | 改造前整页双侧真实调用数、像素量、真实耗时 |
| **Arm 2（V2 冷启动）** | `DOCUMENT_AI_ENABLED=true` + `DOCUMENT_AI_PERF_OPT_ENABLED=true`（清空 L1/L2 缓存） | 真实机制收益（调用降幅/像素降幅）+ 真实推理耗时收益 + 业务准确性对比 |
| **Arm 3（V2 热启动/重启）** | 同 Arm 2 二次运行 & 重启服务后复测 | L1/L2 持久化缓存跨重启复用收益、Single-Flight 去重与断点续跑收益 |

---

## 三、银河麒麟 V10 Linux x86_64 无网离线实机操作手册

> **约定**：默认标准部署目录 `/idiff`（非 root 业务账号按实机替换为 `/home/ruiapp/idiff`，存量未迁移实例替换为 `/civs`）；标有 **`[待实机确认]`** 的参数必须按现场环境核实填写，严禁盲抄。

### 3.1 部署前检查、安全权限备份与 SQLite 一致性备份
```bash
set -euo pipefail
umask 077

APP_DIR="/idiff"                 # [待实机确认] 如非 root 部署可为 /home/ruiapp/idiff
SVC_NAME="idiff.service"         # [待实机确认] 存量实例可能为 civs.service
BACKUP_STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="${APP_DIR}/backups/pre_v2_${BACKUP_STAMP}"

# 1. 核查服务状态、磁盘空间、内存与现有 systemd 覆盖环境变量
systemctl status "${SVC_NAME}" --no-pager || true
systemctl show "${SVC_NAME}" -p FragmentPath -p DropInPaths -p Environment -p EnvironmentFiles --no-pager || true
df -h "${APP_DIR}" /tmp
free -h

# 2. 创建仅属主可访问（0700）的敏感备份目录并备份 .env（0600）
install -d -m 0700 "${APP_DIR}/backups" "${BACKUP_DIR}"
cp -a "${APP_DIR}/.env" "${BACKUP_DIR}/.env.bak"
chmod 600 "${BACKUP_DIR}/.env.bak"

# 3. 停服后再做 SQLite 一致性备份（严禁对运行中的 WAL SQLite 直接 cp -a！）
systemctl stop "${SVC_NAME}"
"${APP_DIR}/backend/.venv/bin/python" - "${APP_DIR}" "${BACKUP_DIR}" <<'PY'
import sqlite3, sys
from pathlib import Path
app_dir, bdir = Path(sys.argv[1]), Path(sys.argv[2])
for rel in (".data/print_platform.db", ".data/document_ai/evidence_cache.sqlite3"):
    src = app_dir / rel
    if src.is_file():
        dst = bdir / src.name
        with sqlite3.connect(str(src)) as s_conn, sqlite3.connect(str(dst)) as d_conn:
            s_conn.backup(d_conn)
        dst.chmod(0o600)
        print(f"[OK] SQLite consistent backup -> {dst} (mode 0600)")
PY
if [ -f "${APP_DIR}/.data/document_ai/runtime_state.json" ]; then
  cp -a "${APP_DIR}/.data/document_ai/runtime_state.json" "${BACKUP_DIR}/runtime_state.json.bak"
  chmod 600 "${BACKUP_DIR}/runtime_state.json.bak"
fi
```

### 3.2 上传离线包、核验 SHA-256 并执行增量升级（含 Document AI 全源关闭门禁）
```bash
PKG_DIR="/tmp/idiff_upload"      # [待实机确认] 压缩包上传目录
UPGRADE_TGZ="${PKG_DIR}/idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz"

# 1. 校验压缩包 SHA-256（与交付清单逐字符比对）
cd "${PKG_DIR}"
sha256sum --check --strict idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz.sha256

# 2. 解压至独立临时目录并执行离线增量升级（--enforce-docai-off 强制校验全源均为 OFF，零新增 wheel、零 DB DDL）
rm -rf "${PKG_DIR}/stage" && mkdir -m 0700 -p "${PKG_DIR}/stage"
tar -xzf "${UPGRADE_TGZ}" -C "${PKG_DIR}/stage" --strip-components=1
cd "${PKG_DIR}/stage"
bash deploy/offline-upgrade.sh "${APP_DIR}" --enforce-docai-off
```

### 3.3 幂等合并 V2 配置项、全来源关闭态核验与重启验证
```bash
APP_USER="root"                  # [待实机确认] 非 root 部署改为实际服务账号（如 ruiapp）
mkdir -p -m 0700 "${APP_DIR}/.data/document_ai"
chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}/.data/document_ai"
chmod 700 "${APP_DIR}/.data/document_ai"

# 幂等补齐新增 DOCUMENT_AI_* 默认键（已存在键保持原值不变；并强制复核未意外开启）
APP_DIR="${APP_DIR}" "${APP_DIR}/backend/.venv/bin/python" - <<'PY'
import os
from pathlib import Path
app_dir = Path(os.environ.get("APP_DIR", "/idiff"))
env_path = app_dir / ".env"
tpl_path = app_dir / "deploy" / "document-ai.env.example"
existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
keys = {l.split("=", 1)[0].strip() for l in existing.splitlines() if l.strip() and not l.strip().startswith("#") and "=" in l}
add = []
for raw in tpl_path.read_text(encoding="utf-8").splitlines():
    s = raw.strip()
    if not s or s.startswith("#") or "=" not in s:
        continue
    k, v = s.split("=", 1)
    k = k.strip()
    if k in keys:
        continue
    if k == "DOCUMENT_AI_STATE_FILE":
        add.append(f"{k}={app_dir / '.data' / 'document_ai' / 'runtime_state.json'}")
    elif k == "DOCUMENT_AI_CACHE_DB_PATH":
        add.append(f"{k}={app_dir / '.data' / 'document_ai' / 'evidence_cache.sqlite3'}")
    else:
        add.append(f"{k}={v.strip()}")
if add:
    with env_path.open("a", encoding="utf-8") as f:
        f.write("\n# --- Document AI V2 (idempotent merge, default OFF) ---\n" + "\n".join(add) + "\n")
os.chmod(env_path, 0o600)
print(f"Merged {len(add)} new keys into {env_path} (mode 0600)")
PY

# 全来源排查是否存在非关闭态 DOCUMENT_AI 配置（.env + systemd drop-in）
grep -E '^DOCUMENT_AI_(ENABLED|MODE|BATCH_ALLOWED|VL_ALLOWED_IN_SYNC|AUTO_TRIGGER_ON_PDF_COMPLETE)=' "${APP_DIR}/.env" || true
systemctl show "${SVC_NAME}" -p Environment -p EnvironmentFiles --no-pager || true

# 启动服务并执行部署验证（offline-verify.sh 已内置检查 .env / systemd / 运行进程 /proc/<pid>/environ 全源 OFF 门禁）
cd "${APP_DIR}"
bash deploy/offline-service.sh start
./deploy/offline-verify.sh http://127.0.0.1:8011

# 若需通过 API 二次核验（需管理员会话 Cookie），确认 data.enabled=false 且 data.effectiveMode="off"
# curl -fsS -b /tmp/admin.cookie http://127.0.0.1:8011/api/v1/document-ai/status | grep -E '"enabled"|"effectiveMode"'
```

### 3.4 Paddle API 连通性检查与只读 Layer 1/2 诊断（在模型机或授权测试机执行）
> **严格分层声明**：`profile_paddle_cpu_bottleneck.sh` 仅采集 **Layer 1（系统资源/实际 cgroup/动态库）** 与 **Layer 2（进程累计 vs 瞬时线程 CPU% 采样）**，**不得直接表述为 Layer 3 算子级瓶颈归因**；如需算子级 Profiling，见 [PADDLE_CPU_BOTTLENECK_RESEARCH.md](PADDLE_CPU_BOTTLENECK_RESEARCH.md) 第三节离线操作方案。
```bash
PADDLE_URL="http://10.154.0.54:<待确认端口>"   # [待实机确认] 端口以现场 ss -ltnp 实测为准（预期 8080 尚未核实）；若仅监听 127.0.0.1 则在模型机本机执行并加 --allow-loopback-real
PADDLE_HOST="10.154.0.54"                     # [待实机确认]
STATE_FILE="${APP_DIR}/.data/document_ai/runtime_state.json"

# 阶段 S-1（前置必须）：只读采集 10.154.0.54 真实服务端接口契约、宿主机规格与 cgroup（0 次模型推理）
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/collect_paddle_contract_evidence.py" \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" --out /tmp/paddle_contract_evidence.json

# 阶段 S0：健康探活（0 次模型推理，先 --dry-run 预览调用数再执行）
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage health --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" --profile lightweight

# 在 10.154.0.54 模型机执行只读 Layer 1+2 诊断（优先识别 /app/paddleocr-vl/current/.venv/bin/python 与真实子 cgroup）
# 空闲基线快照：
bash "${APP_DIR}/scripts/profile_paddle_cpu_bottleneck.sh" --out /tmp/paddle_diag_idle.txt
# 推理期间连续采样 60 秒（12 次 × 5 秒，区分瞬时线程 CPU% 与累计 CPU%）：
bash "${APP_DIR}/scripts/profile_paddle_cpu_bottleneck.sh" --samples 12 --interval 5 --out /tmp/paddle_diag_active.txt
```

### 3.5 分阶段实机验收执行清单（先 `--dry-run` 预览调用数，任一阶段遇超时/忙碌立即停止）
> **严禁单条命令串联大量 VL 长耗时请求！** 每一阶段均绑定共享 `--state-file "${STATE_FILE}"` 以启用跨进程并发=1 与 `remoteBusyUncertain` Fail-Closed 保护；CLI 已内置门禁：VL 档位计划调用 `> 2` 次时默认阻断，除非维护窗口显式传入 `--confirm-long-vl-batch`。

```bash
SAMPLE_OLD="/data/idiff-acceptance-gt/sample_old.pdf"  # [待实机确认] 授权脱敏基准 PDF
SAMPLE_NEW="/data/idiff-acceptance-gt/sample_new.pdf"  # [待实机确认] 授权脱敏目标 PDF
OUT_DIR="/tmp/idiff_v2_acceptance_$(date +%Y%m%d)"
mkdir -m 0700 -p "${OUT_DIR}"

# 【阶段 S1 · 轻量 PP-OCRv5 小样本】（先 --dry-run 确认 plannedRemoteModelCalls=2，再去掉 --dry-run 执行）
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage ocr-smoke --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight --pdf "${SAMPLE_OLD}" --page 1 --repeat 2 --timeout 60 \
  --record-id "INTRANET-V2-S1-$(date +%Y%m%d)" --out "${OUT_DIR}/s1_ocr_smoke.json" --dry-run

# 【阶段 S2 · VL 单次推理】（仅当 10.154.0.54 确认 ACTIVE_PROFILE=vl 且处于单并发维护窗口；严格限定 1 次调用）
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage vl-single --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" \
  --profile vl --pdf "${SAMPLE_OLD}" --page 1 --timeout 1800 \
  --record-id "INTRANET-V2-S2-$(date +%Y%m%d)" --out "${OUT_DIR}/s2_vl_single.json" --dry-run

# 【阶段 S3 · ROI 局部对照（可选加 --dpi-sweep 150,180,200 与 --dual-pdf）】
# 如整页基线已在 S1/S2 测过，可加 --skip-full-page-baseline 减少 1 次重复整页调用
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage roi-compare --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight --pdf "${SAMPLE_OLD}" --dual-pdf "${SAMPLE_NEW}" --page 1 \
  --roi-bbox 60,110,360,180 --roi-bbox 40,80,520,340 \
  --dpi-sweep 150,180,200 --timeout 60 \
  --out "${OUT_DIR}/s3_roi_compare.json" --dry-run

# 【阶段 S4 · 缓存生命周期（1 次冷调用 + 2 次本地 L1/新实例 L2 命中；注意：属 NEW_SERVICE_INSTANCE_RELOAD，非真实 OS 重启）】
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage cache-lifecycle --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight --pdf "${SAMPLE_OLD}" --page 1 --timeout 60 \
  --out "${OUT_DIR}/s4_cache_lifecycle.json" --dry-run

# 【阶段 S5 · 隔离模拟韧性自检（0 次真实远端推理，属 SIMULATED_FAULT_INJECTION，不可替代真实超时/真实进程重启）】
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage resilience-sim --skip-health \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight --pdf "${SAMPLE_OLD}" --page 1 \
  --out "${OUT_DIR}/s5_resilience_sim.json"

# 【阶段 S6 · 轻量连续长稳观测（独立按需执行，遇首个超时/忙碌立即 Fail-Closed 终止）】
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --stage soak --state-file "${STATE_FILE}" \
  --base-url "${PADDLE_URL}" --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight --pdf "${SAMPLE_OLD}" --page 1 --soak-runs 5 --timeout 60 \
  --out "${OUT_DIR}/s6_soak.json" --dry-run

# 【阶段 S7 · 完整业务与真实操作系统/MySQL 验收（不可由上述 CLI 局部自检替代）】
# 1) 麒麟 Linux POSIX fcntl.flock、0600 WAL 权限与跨进程 Single-Flight 回归：
"${APP_DIR}/backend/.venv/bin/python" -m pytest \
  "${APP_DIR}/backend/tests/test_document_ai_phase2.py" \
  "${APP_DIR}/backend/tests/test_document_ai_phase2_final.py" \
  "${APP_DIR}/backend/tests/test_document_ai_perf_v2.py" -v
# 2) 真实进程重启 L2 复用验证：通过 IntelliDiff Web/API 完成一次受控复核 -> 执行 `systemctl restart idiff.service` -> 复测同一文档确认命中 L2 缓存；
# 3) 真实 MySQL 8.0 并发事务断点续跑 + 18 场景脱敏保单人工双盲 GT（OFF vs V1 vs V2）验收。
```

### 3.6 缓存核验、运行监控、异常排查与三级回滚验证
```bash
# 1. 检查持久化状态与 L2 缓存文件权限（目录 0700，文件含 -wal/-shm 均须为 0600）
ls -la "${APP_DIR}/.data/document_ai/"

# 2. 实时观测模型机线程、内存与 cgroup failcnt（在 10.154.0.54 执行）
bash "${APP_DIR}/scripts/profile_paddle_cpu_bottleneck.sh" --samples 6 --interval 5 --out /tmp/paddle_watch.txt

# 3. 异常排查：若因超时进入 remoteBusyUncertain 保护
#    必须先在 10.154.0.54 执行 bash /app/paddleocr-vl/scripts/status.sh 确认无残留推理，
#    再由管理员在「系统设置 → 系统诊断」提交审计确认（POST /api/v1/document-ai/remote-busy/ack-idle）。

# 4. 三级回滚与回滚后强制复验
#   [级 1 · 秒级关闭外部模型] 在 ${APP_DIR}/.env 及任何 systemd drop-in 置 DOCUMENT_AI_ENABLED=false、DOCUMENT_AI_MODE=off，
#                             重启服务并执行 ./deploy/offline-verify.sh 确认全源 OFF 门禁通过。
#   [级 2 · 策略级回退至 V1]   在 ${APP_DIR}/.env 置 DOCUMENT_AI_PERF_OPT_ENABLED=false，重启服务（安全锁继续生效）。
#   [级 3 · 版本级回滚与验证]
#     cd "${APP_DIR}"
#     bash deploy/offline-rollback.sh "<STAMP>"
#     # 如需恢复升级前 SQLite 状态（先停服）：
#     # systemctl stop "${SVC_NAME}" && cp -a "${BACKUP_DIR}/print_platform.db" "${APP_DIR}/.data/print_platform.db"
#     bash deploy/offline-service.sh restart
#     cat "${APP_DIR}/RELEASE.json"
#     ./deploy/offline-verify.sh http://127.0.0.1:8011
#     curl -fsS http://127.0.0.1:8011/api/v1/health
```

---

## 四、证据分级声明与内网实机验收结果采集模板（`DEFERRED`）

> **严格证据口径红线**：
> - `SIMULATED_FAULT_INJECTION`（`--stage resilience-sim`）、`NEW_SERVICE_INSTANCE_RELOAD`（`--stage cache-lifecycle` 同进程新建 `DocumentAIService` 实例）与 `LOCAL_LOOPBACK_TEST` 仅属于机制与工具自检，**严禁替代 `IV-V2-01` ~ `IV-V2-05` 真实模型、真实进程重启、真实 MySQL 并发及 18 场景人工双盲 GT 业务验收**。
> - 请现场验收人员在完成实机执行后如实填写下表并归档脱敏 JSON 报告（**严禁将真实保单原件与敏感值入库 Git**）。

| 验收项 | 验证范围 | 实测观测值（待实机填写） | 门禁标准 | 状态 |
|---|---|---|---|---|
| `IV-V2-01` | 10.154.0.54 真实 `PP-OCRv5` 整页 vs ROI vs DPI 耗时与字段完整性 | `[待填写]` | 金额/小数点/保单号/否定词 0 漏检，无畸形截断 | **`DEFERRED`** |
| `IV-V2-02` | 10.154.0.54 真实 `PaddleOCR-VL-1.8` 整页 vs ROI 耗时与复杂表格完整性 | `[待填写]` | cgroup 峰值 `< 11 GiB`、`failcnt=0`、`Swap=0`，表格行列准确 | **`DEFERRED`** |
| `IV-V2-03` | 银河麒麟 V10 `0700`/`0600` 目录/WAL 权限、POSIX `fcntl.flock` 与跨进程 Single-Flight | `[待填写]` | 并发同源请求实际远端调用=1，重启动 L2 缓存命中 | **`DEFERRED`** |
| `IV-V2-04` | MySQL 8.0 真实并发事务下渐进式区域落盘、断点续跑与 `FOR UPDATE` 无锁死 | `[待填写]` | 崩溃续跑跳过已完成区域，主裁决 100% 不变 | **`DEFERRED`** |
| `IV-V2-05` | 18 场景真实脱敏保单/说明书人工 GT 双盲对照（OFF vs V1 vs V2） | `[待填写]` | 确定性主裁决 0 退化，人工复核准确率与耗时收益经业务签字认可 | **`DEFERRED`** |
