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

### 1.3 资源竞争与批量隔离审计核实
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

### 3.1 部署前检查与备份
```bash
APP_DIR="/idiff"                 # [待实机确认] 如非 root 部署可为 /home/ruiapp/idiff
SVC_NAME="idiff.service"         # [待实机确认] 存量实例可能为 civs.service
BACKUP_STAMP="$(date +%Y%m%d_%H%M%S)"

# 1. 核查服务状态、磁盘空间与核心进程
systemctl status "${SVC_NAME}" --no-pager || true
df -h "${APP_DIR}" /tmp
free -h

# 2. 备份现有配置与关键数据（升级脚本也会自动备份代码快照）
mkdir -p "${APP_DIR}/backups/pre_v2_${BACKUP_STAMP}"
cp -a "${APP_DIR}/.env" "${APP_DIR}/backups/pre_v2_${BACKUP_STAMP}/.env.bak"
if [ -d "${APP_DIR}/.data/document_ai" ]; then
  cp -a "${APP_DIR}/.data/document_ai" "${APP_DIR}/backups/pre_v2_${BACKUP_STAMP}/document_ai.bak"
fi
```

### 3.2 上传离线包、核验 SHA-256 并执行增量升级（或首次全量安装）
```bash
PKG_DIR="/tmp/idiff_upload"      # [待实机确认] 压缩包上传目录
UPGRADE_TGZ="${PKG_DIR}/idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz"

# 1. 校验压缩包 SHA-256（与交付清单逐字符比对）
cd "${PKG_DIR}"
sha256sum -c idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz.sha256

# 2. 解压并执行离线增量升级（零新增 wheel、零 DB DDL、保留 .env 与 .data）
mkdir -p "${PKG_DIR}/stage"
tar -xzf "${UPGRADE_TGZ}" -C "${PKG_DIR}/stage"
cd "${PKG_DIR}/stage"
bash deploy/offline-upgrade.sh --target "${APP_DIR}"
```

### 3.3 幂等合并 V2 配置项（默认安全关闭）并校验状态目录权限
```bash
APP_USER="root"                  # [待实机确认] 非 root 部署改为实际服务账号（如 ruiapp）
mkdir -p "${APP_DIR}/.data/document_ai"
chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}/.data/document_ai"
chmod 700 "${APP_DIR}/.data/document_ai"

# 幂等补齐新增 DOCUMENT_AI_* 默认键（严禁重复 cat >>；已存在键保持原值不变）
"${APP_DIR}/backend/.venv/bin/python" - <<'PY'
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
print(f"Merged {len(add)} new keys into {env_path}")
PY

# 重启并确认默认 OFF 态服务健康
systemctl restart "${SVC_NAME}"
curl -sS http://127.0.0.1:8011/api/v1/health | head -c 300; echo ""
```

### 3.4 Paddle API 连通性检查与只读瓶颈诊断（在模型机或授权测试机执行）
```bash
PADDLE_URL="http://10.154.0.54:8080"   # [待实机确认] 若仅监听 127.0.0.1:8080 则在 10.154.0.54 本机执行并加 --allow-loopback-real
PADDLE_HOST="10.154.0.54"              # [待实机确认]

# 1. 只读探测 /health
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --base-url "${PADDLE_URL}" \
  --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight

# 2. 在 10.154.0.54 模型机执行只读 CPU/线程/cgroup 瓶颈采集
bash "${APP_DIR}/scripts/profile_paddle_cpu_bottleneck.sh" /tmp/paddle_diag_10_154_0_54.txt
```

### 3.5 真实授权脱敏保单核验与性能归因实测（整页 vs ROI / DPI / 缓存 / 单双侧）
```bash
SAMPLE_OLD="/data/idiff-acceptance-gt/sample_old.pdf"  # [待实机确认] 授权脱敏基准 PDF
SAMPLE_NEW="/data/idiff-acceptance-gt/sample_new.pdf"  # [待实机确认] 授权脱敏目标 PDF
OUT_DIR="/tmp/idiff_v2_acceptance_$(date +%Y%m%d)"
mkdir -p "${OUT_DIR}"

# 1. PP-OCRv5 轻量档位全量对照（整页 vs 2 档 ROI 面积 vs 150/180/200 DPI + L1/L2 重启缓存闭环）
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --base-url "${PADDLE_URL}" \
  --allowed-hosts "${PADDLE_HOST}" \
  --profile lightweight \
  --pdf "${SAMPLE_OLD}" --dual-pdf "${SAMPLE_NEW}" --page 1 \
  --roi-bbox 60,110,360,180 \
  --roi-bbox 40,80,520,340 \
  --dpi-sweep 150,180,200 \
  --verify-cache-lifecycle \
  --verify-resilience --soak-runs 5 \
  --repeat 2 --timeout 60 \
  --record-id "INTRANET-V2-LW-$(date +%Y%m%d)" \
  --out "${OUT_DIR}/lightweight_report.json"

# 2. PaddleOCR-VL-1.8 档位对照（须人工确认 10.154.0.54 ACTIVE_PROFILE=vl，单并发错峰执行！）
"${APP_DIR}/backend/.venv/bin/python" "${APP_DIR}/scripts/verify_document_ai_intranet.py" \
  --base-url "${PADDLE_URL}" \
  --allowed-hosts "${PADDLE_HOST}" \
  --profile vl \
  --pdf "${SAMPLE_OLD}" --page 1 \
  --roi-bbox 60,110,360,180 \
  --verify-cache-lifecycle \
  --repeat 1 --timeout 1800 \
  --record-id "INTRANET-V2-VL-$(date +%Y%m%d)" \
  --out "${OUT_DIR}/vl_report.json"

# 3. 麒麟 Linux 实机 POSIX fcntl.flock、L2 SQLite WAL 权限与跨进程 Single-Flight 验收
"${APP_DIR}/backend/.venv/bin/python" -m pytest \
  "${APP_DIR}/backend/tests/test_document_ai_phase2.py" \
  "${APP_DIR}/backend/tests/test_document_ai_phase2_final.py" \
  "${APP_DIR}/backend/tests/test_document_ai_perf_v2.py" -v
```

### 3.6 缓存核验、运行监控、异常排查与三级回滚
```bash
# 1. 检查持久化状态与 L2 缓存文件权限（必须均为 0600，目录 0700）
ls -la "${APP_DIR}/.data/document_ai/"

# 2. 实时观测模型机线程、内存与 cgroup failcnt（在 10.154.0.54 执行）
watch -n 5 'free -h; cat /sys/fs/cgroup/memory/memory.max_usage_in_bytes /sys/fs/cgroup/memory/memory.failcnt 2>/dev/null; ps -L -C python3 -o pid,tid,psr,pcpu,pmem,comm --sort=-pcpu | head -n 10'

# 3. 异常排查：若因超时进入 remoteBusyUncertain 保护
#    必须先在 10.154.0.54 执行 bash /app/paddleocr-vl/scripts/status.sh 确认无残留推理，
#    再由管理员在「系统设置 → 系统诊断」提交审计确认（POST /api/v1/document-ai/remote-busy/ack-idle）。

# 4. 三级回滚方案
#   [级 1 · 秒级关闭外部模型] 在 ${APP_DIR}/.env 置 DOCUMENT_AI_ENABLED=false、DOCUMENT_AI_MODE=off，重启服务
#   [级 2 · 策略级回退至 V1]   在 ${APP_DIR}/.env 置 DOCUMENT_AI_PERF_OPT_ENABLED=false，重启服务（安全锁继续生效）
#   [级 3 · 版本级回滚]        bash "${APP_DIR}/deploy/offline-rollback.sh" <STAMP>
```

---

## 四、内网实机验收结果采集模板与停止门禁（`DEFERRED`）

> 请现场验收人员在完成上述实机执行后如实填写下表并归档脱敏 JSON 报告（**严禁将真实保单原件与敏感值入库 Git**）。

| 验收项 | 验证范围 | 实测观测值（待实机填写） | 门禁标准 | 状态 |
|---|---|---|---|---|
| `IV-V2-01` | 10.154.0.54 真实 `PP-OCRv5` 整页 vs ROI vs DPI 耗时与字段完整性 | `[待填写]` | 金额/小数点/保单号/否定词 0 漏检，无畸形截断 | **`DEFERRED`** |
| `IV-V2-02` | 10.154.0.54 真实 `PaddleOCR-VL-1.8` 整页 vs ROI 耗时与复杂表格完整性 | `[待填写]` | cgroup 峰值 `< 11 GiB`、`failcnt=0`、`Swap=0`，表格行列准确 | **`DEFERRED`** |
| `IV-V2-03` | 银河麒麟 V10 `0700`/`0600` 目录/WAL 权限、POSIX `fcntl.flock` 与跨进程 Single-Flight | `[待填写]` | 并发同源请求实际远端调用=1，重启动 L2 缓存命中 | **`DEFERRED`** |
| `IV-V2-04` | MySQL 8.0 真实并发事务下渐进式区域落盘、断点续跑与 `FOR UPDATE` 无锁死 | `[待填写]` | 崩溃续跑跳过已完成区域，主裁决 100% 不变 | **`DEFERRED`** |
| `IV-V2-05` | 18 场景真实脱敏保单/说明书人工 GT 双盲对照（OFF vs V1 vs V2） | `[待填写]` | 确定性主裁决 0 退化，人工复核准确率与耗时收益经业务签字认可 | **`DEFERRED`** |
