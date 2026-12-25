# Document AI A/B/C/D/E 对照实验执行手册（Phase 4A）

## 一、五组对照实验设计

在**完全相同的测试样本、人工真值标注、评分标准与确定性引擎版本**下执行以下 5 组消融实验：

| 组别 | 配置名称 | 本地确定性 | 本地 OCR | 远端辅助模型 | 研究目的 |
|---|---|---|---|---|---|
| **A** | 确定性引擎基线 | 启用 | 关闭 | 无 | 量化纯原生矢量解析在扫描/乱码/复杂表场景下的能力边界 |
| **B** | 确定性 + 现有本地 OCR | 启用 | 启用 | 无 | 建立 IntelliDiff 现有离线生产基线（衡量所有外部模型的真实增量起点） |
| **C** | 现有完整引擎 + 全量页 PP-OCRv5 | 启用 | 启用 | 全页 `lightweight` | 评估无智能路由时全量调用 PP-OCRv5 的上限与资源浪费 |
| **D** | 现有完整引擎 + 全量页 PaddleOCR-VL-1.8 | 启用 | 启用 | 全页 `vl` | 评估无智能路由时全量调用 VL-1.8 的表格/版面收益与 4C8G 耗时代价 |
| **E** | 智能困难页筛选 + 成本约束按需路由 | 启用 | 启用 | 按 `plan_document_routing` 择页调用 | 评估智能路由能否在保持难页增量收益的同时大幅削减无效调用与耗时 |

---

## 二、独立验收工具包解压、校验与运行依赖说明（`idiff-phase4-intranet-acceptance-kit.tar.gz`）

本手册配套的离线验收工具包（`schemaVersion: idiff-intranet-acceptance-kit-v1.1`，共 49 个归档文件）已在脱离源码仓库的隔离环境中完成端到端实测验证：

1. **零侵入代码自包含**：归档内已完整封装 5 个验收 CLI、12 个 Document AI 核心适配模块、策略与无泄漏评估模块、合成基准元数据、解耦后的命名空间包标记（不依赖 `pdf_compare` 冻结引擎）及全部文档，**无需也不应将研究分支代码覆盖部署至 `/idiff/backend/app`**。
2. **运行环境与离线依赖边界**：仅复用已部署测试机上的 Python 虚拟环境 `/idiff/backend/.venv/bin/python`（Python ≥ 3.11），所需的 5 个第三方库（`pymupdf`、`Pillow`、`rapidocr-onnxruntime`、`sqlalchemy`、`pymysql`）**已全部包含在 IntelliDiff 标准离线全量包 `backend/vendor/wheels/` 中，零新增 wheel 依赖**。
3. **解压与 SHA-256 完整性核验**：
```bash
sha256sum -c idiff-phase4-intranet-acceptance-kit.tar.gz.sha256
mkdir -p /data/phase4_kit && tar -xzf idiff-phase4-intranet-acceptance-kit.tar.gz -C /data/phase4_kit
cd /data/phase4_kit/idiff-phase4-intranet-acceptance-kit
sha256sum -c SHA256SUMS
```

---

## 三、三类执行模式与可复现 CLI 命令（`scripts/run_document_ai_benchmark.py`）

> **无泄漏评估架构（Phase 4-Final v2.0）**：所有模式强制执行「PDF 盲特征提取 → 冻结路由决策 → 实际引擎执行 → 独立盲差异候选生成 → 计算 `predictionSha256` 冻结 → 独立读取真值评分」，**彻底消除任何 Ground Truth 信号注入**；4 层指标（识别准确率、证据/路由覆盖率、盲差异候选 P/R/F1、确定性权威不可变检查）严格分列，业务净收益以现有完整本地引擎（组 B）为主要对照基准。

### 1. 离线模拟机制演练（`--mode simulated`，`isRealModelEvidence=false`）
```bash
/idiff/backend/.venv/bin/python scripts/run_document_ai_benchmark.py \
  --mode simulated \
  --profile lightweight \
  --out ./tmp_eval_runs/sim_v2_lightweight
```

### 2. 历史授权响应回放模式（`--mode recorded`，严格校验 SHA-256 与身份一致性）
```bash
# 严禁缺失时退回 Mock；严禁将回放耗时充当真实推理耗时；任意 SHA-256 或元数据篡改立即 Fail-Closed（退出码 2）
/idiff/backend/.venv/bin/python scripts/run_document_ai_benchmark.py \
  --mode recorded \
  --profile lightweight \
  --recordings-dir /path/to/authorized_recordings \
  --strict-recordings \
  --out ./tmp_eval_runs/recorded_lightweight
```

### 3. 内网真实模型对照实验（`--mode real`，支持外部样本目录、断点续跑与跨档位合并）
```bash
# 步骤 1：在解压后的工具包根目录导入仓库外授权脱敏样本并生成 SHA-256 注册表与真值标注模板
/idiff/backend/.venv/bin/python scripts/import_benchmark_samples.py \
  --samples-dir /data/authorized_eval_pdfs \
  --out-dir /data/eval_workspace \
  --doc-type policy_contract

# 步骤 2：在模型机 ACTIVE_PROFILE=lightweight 下执行组 A,B,C,E（支持 --resume 断点续跑）
/idiff/backend/.venv/bin/python scripts/run_document_ai_benchmark.py \
  --mode real --profile lightweight --groups A,B,C,E --resume \
  --samples-dir /data/authorized_eval_pdfs \
  --gt-dir /data/eval_workspace/ground_truth \
  --registry /data/eval_workspace/registry.json \
  --base-url http://APPROVED_MODEL_IP:8080 \
  --allowed-hosts APPROVED_MODEL_IP \
  --intranet-host-verified --contract-verified \
  --contract-record-id INTRANET-ACCEPT-01 \
  --contract-sample-sha256 <SAMPLE_SHA256> \
  --contract-fingerprint <FINGERPRINT> \
  --timeout 30 --out /data/eval_runs/real_lightweight

# 步骤 3：在模型机切换 ACTIVE_PROFILE=vl 后独立执行组 D,E（严禁自动切换档位）
/idiff/backend/.venv/bin/python scripts/run_document_ai_benchmark.py \
  --mode real --profile vl --groups D,E --resume \
  --samples-dir /data/authorized_eval_pdfs \
  --gt-dir /data/eval_workspace/ground_truth \
  --registry /data/eval_workspace/registry.json \
  --base-url http://APPROVED_MODEL_IP:8080 \
  --allowed-hosts APPROVED_MODEL_IP \
  --intranet-host-verified --contract-verified \
  --contract-record-id INTRANET-ACCEPT-VL-01 \
  --contract-sample-sha256 <SAMPLE_SHA256> \
  --contract-fingerprint <VL_FINGERPRINT> \
  --timeout 1800 --out /data/eval_runs/real_vl

# 步骤 4：跨档位汇总生成统一对照报告
/idiff/backend/.venv/bin/python scripts/run_document_ai_benchmark.py \
  --merge-runs /data/eval_runs/real_lightweight/experiment_report.json \
               /data/eval_runs/real_vl/experiment_report.json \
  --out /data/eval_runs/merged
```

---

## 三、本轮模拟演练实测摘要（`executionMode=SIMULATED_MOCK`, `isRealModelEvidence=false`）

> **强制声明**：以下数据来自 8 份合成样本 + 模拟响应（`SIMULATED_MOCK`），**仅用于验证评估管线、指标计算、交叉验证逻辑与智能路由消融机制本身是否正确生效，严禁作为真实内网模型的准确率、耗时或业务 ROI 依据。**

### 1. 远端激活 `lightweight` 模拟消融对比（8 样本 / 12 页）

| 组别 | Avg CER | 字段准确率 | 数字准确率 | 表格格准 | 差异 Recall | 漏检率 | 路由 F1 | AI 调用数 | 无效调用率 | 模拟额外耗时(ms) | 单次调用有效增量 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A（纯原生）** | 0.4741 | 56.25% | 48.75% | 83.33% | 33.33% | 66.67% | 0.00% | 0 | 0.00% | 0.0 | 0.0000 |
| **B（原生+本地OCR）** | 0.2982 | 66.67% | 52.92% | 83.33% | 44.44% | 55.56% | 0.00% | 0 | 0.00% | 0.0 | 0.0000 |
| **C（全量 PP-OCRv5·模拟）** | 0.0462 | 100.00% | 100.00% | 83.33% | 100.00% | 0.00% | 66.67% | 24 | **50.00%** | 100,800.0 | 0.2083 |
| **D（全量 VL-1.8·模拟）** | 0.0922 | 100.00% | 100.00% | 100.00% | 100.00% | 0.00% | 66.67% | 24 | **50.00%** | 912,000.0 | 0.2083 |
| **E（智能路由·lightweight·模拟）** | 0.0462 | 100.00% | 100.00% | 83.33% | 100.00% | 0.00% | **100.00%** | **12** | **0.00%** | **50,400.0** | **0.4167** |

### 2. 远端激活 `vl` 模拟消融对比（组 E 变化）

| 组别 | 表格格准 | 差异 Recall | 路由 F1 | AI 调用数 | 无效调用率 | 模拟额外耗时(ms) | 单次调用有效增量 |
|---|---:|---:|---:|---:|---:|---:|---:|
| **D（全量 VL-1.8·模拟）** | 100.00% | 100.00% | 66.67% | 24 | 50.00% | 912,000.0 | 0.2083 |
| **E（智能路由·vl·模拟）** | **100.00%** | **100.00%** | **90.91%** | **10** | **0.00%** | **380,000.0** | **0.5000** |

### 3. 策略机制验证结论（仅代表路由与评估框架行为）
1. **消除健康页无效调用**：对照组 `DAI-BM-001` 与 `DAI-BM-007` 均为健康原生矢量页，组 E 实现 **0% 无效调用率**（相较全量组 C/D 的 50% 无效调用直接砍半以上调用量与排队耗时）。
2. **单位调用收益显著提升**：在同等模拟增益下，智能路由使 `evidenceGainPerCall` 提升 **2.0×（lightweight）～2.4×（VL）**，证明困难页筛选与预算约束机制在工程上完全生效。
3. **跨引擎告警可观测**：组 C/D/E 分别产出 23～35 条结构化多引擎交叉验证告警，且全程 `authoritativeVerdictMutated=false`。

---

## 四、内网真实模型对照实验执行步骤（待内网联调阶段）

1. 先按 `docs/PADDLEOCR_VL_INTEGRATION.md` 完成内网 `scripts/verify_document_ai_intranet.py` 契约指纹核验，分别在 `ACTIVE_PROFILE=lightweight` 与 `ACTIVE_PROFILE=vl` 下采集真实响应与耗时（严禁跨档位混跑）。
2. 准备授权脱敏真实保单/产品说明书样本集（存放在仓库外部受控目录，包含干净保单、扫描回单、现金价值表、利益演示表、CMap 异常样本）并完成双人人工真值复核。
3. 接入真实内网 `PaddleDocumentAIProvider` 执行组 A–E 实测（标记 `executionMode=REAL_INTRANET_MODEL`, `isRealModelEvidence=true`），按 `AI_BUSINESS_VALUE_REPORT_TEMPLATE.md` 归档真实数据并评审生产准入门禁。
