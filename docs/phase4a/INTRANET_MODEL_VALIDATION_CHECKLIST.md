# 真实内网模型待验证清单与生产策略启用门禁（Phase 4A / Phase 4-Final）

> **当前结论**：本地全量回归（`623 passed, 4 skipped, 0 failed`、`npm run check` `117/117 PASS`）、独立验收工具包隔离自检及防泄漏机制验收均已通过，但**所有内网真实模型/真机指标均未获取**，当前处于 **`DEFERRED / 未具备生产启用条件`** 状态，本地研发阶段正式封存停靠。

---

## 零、稳定候选版本与 Phase 4 研究评估资产边界（2026-12-29 事实对账）

| 版本线 / 资产 | Git 分支 / 标识 | 对应交付产物 | 内网部署与使用边界 | 禁止事项 |
|---|---|---|---|---|
| **主干基线** | `main` (`eb2adea`) | 已合入 Document AI 适配层、V2 优化与历史研究目录 | Git 源码权威历史基线 | 禁止在未完成内网真实契约核验前开启生产外部模型调用 |
| **独立审计收敛候选版（RC）** | `fix/docai-audit-remediation`（基于 `eb2adea`） | `idiff-1.0.0-linux-x86_64-offline-{full,upgrade}.tar.gz`（`dirty=false`） | **内网测试机 `/idiff` 推荐候选部署包**；完成 `DEF-01 ~ DEF-12` 收敛，**运行包自动排除 `services/document_ai/evaluation/` 纯研究目录**（保留在线依赖的 `strategy/` 与验收/取证脚本），默认全量关闭 | 禁止在 `API_CONTRACT_VERIFIED=BLOCKED` 解除前宣称具备内网联调或生产可用条件 |
| **研究评估资产** | Git 源码 `services/document_ai/evaluation/` 与独立评估包（Tag：`phase4-final-eval-20261225`） | `idiff-phase4-intranet-acceptance-kit.tar.gz`（按需独立交付） | 仅用于在隔离测试目录执行无泄漏 A/B/C/D/E 评估与真值评分，不混入正式运行包 `/idiff/backend/app` | 严禁将真实客户保单与人工 GT 提交至 Git 仓库 |

---

## 一、真实内网模型待验证清单（逐项实测签字）

| 编号 | 验证项 | 验收方式与目标环境 | 当前状态 |
|---|---|---|---|
| `IV-01` | PP-OCRv5 (`/ocr`) 真实接口契约与字段映射 | 在目标内网运行 `scripts/verify_document_ai_intranet.py --profile lightweight` 生成真实契约指纹 | `DEFERRED` |
| `IV-02` | PaddleOCR-VL-1.8 (`/layout-parsing`) 真实接口契约与 HTML/Markdown 表格格式 | 在模型机切换 `ACTIVE_PROFILE=vl` 后使用 `--profile vl --timeout 1800` 验证响应结构与 `returnMarkdownImages=false` | `DEFERRED` |
| `IV-03` | 4C8G 纯 CPU 冷启动与热推理真实耗时（P50 / P95 / P99） | 使用 `scripts/collect_host_telemetry.py` 与 `run_document_ai_benchmark.py --mode real` 分别采集 PP-OCRv5 与 VL-1.8 在 150 DPI 典型保单页/现金价值表页的单页耗时、CPU 占用、RSS 与 Swap 增量 | `DEFERRED` |
| `IV-04` | 授权脱敏真实保险文档 A/B/C/D/E 对照实验 | 使用 `scripts/import_benchmark_samples.py` 导入至少 20 份授权脱敏保单/产品说明书并执行 `run_document_ai_benchmark.py --mode real`，产出无泄漏 4 层指标与 `isRealModelEvidence=true` 报告 | `DEFERRED` |
| `IV-05` | 相对现有本地 OCR（组 B）的净有效证据增量 | 核实 C/D/E 相对主生产基线 B 组是否确实检出本地 OCR 漏检或错识的高风险金额/表格/条款差异，且无高误报噪音 | `DEFERRED` |
| `IV-06` | Linux 麒麟 V10 真机 `fcntl.flock`、`0700` 目录权限与 MySQL 并发事务 | 在目标离线测试机运行 `scripts/verify_intranet_linux_mysql.py --test-mysql-url <TEST_MYSQL_URL>` 完成多进程原子占位、`0700`/`0600` 权限与 MySQL `FOR UPDATE` 并发实测 | `DEFERRED` |
| `IV-07` | 超时/断网/重启恢复与管理员 `ack-idle` 运维演练 | 在内网测试机模拟长耗时超时触发 `remoteBusyUncertain`，实测模型机状态核查与 `ack-idle` 审计闭环 | `DEFERRED` |

---

## 二、后续生产策略分级启用门禁（必须逐级审批，禁止跳级）

### 门禁 0：默认关闭（当前 RC 候选包交付态）
- `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`。
- 零外部调用，原有确定性对比与批量业务零影响。

### 门禁 1：灰度开启 `SHADOW` 人工按需模式（仅单文档工作台手动触发）
必须同时满足：
1. `IV-01`（或 `IV-02`）、`IV-03`、`IV-06`、`IV-07` 全部 `PASS`。
2. 4C8G 模型机单页热推理期间系统无 OOM、无 Swap 抖动（`swapDeltaMb < 256`），主 IntelliDiff 服务接口 P99 无劣化。
3. 仍保持 `DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false` 与 `DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`。

### 门禁 2：开启 `SHADOW` 智能困难页自动触发（仅非批量单文档异步队列）
必须同时满足门禁 1 及：
1. `IV-04` 与 `IV-05` 真实样本对照实验完成归档（`isRealModelEvidence=true`）。
2. 智能路由组 E 实测满足：`routingPrecision >= 0.85`、`wastedCallRate <= 0.15`、相对组 B 存在可复现的正向有效证据增量（`deltaTruePositiveDiffsVsB > 0` 或核心数字/表格准确率显著提升且漏检率下降）。
3. 端到端单文档队列排队等待时间满足业务 SLA，无连续熔断或未确认远端忙碌积压。

### 门禁 3：评估开启 `ASSIST` 受控辅助复核模式
必须同时满足门禁 2 及：
1. 真实契约指纹 6 项绑定参数全部校验通过（`contractVerification.verified=true`）。
2. 连续 14 天 `SHADOW` 灰度观察期内零确定性权威裁决漂移、零隐私脱敏泄漏、零服务稳定性故障。
3. **永久不变红线**：即便进入 `ASSIST` 模式，AI 仍严格禁止自动消除确定性差异、修改最终裁决或覆写 `coreChecks` 核心字段护栏。
