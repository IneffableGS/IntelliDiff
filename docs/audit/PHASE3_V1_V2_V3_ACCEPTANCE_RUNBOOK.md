# CIVS Phase 3（V1 / V2 / V3）验收执行手册

> **适用阶段**：在 Gate B 解除、权威 RC1 恢复、7 项安全/合规/样本审批完成后，于内网隔离验收环境正式执行。

## 1. V1：真实样本 Pilot 双盲评测（`scripts/pilot_v1_evaluator.py`）
- 按 `docs/pilot/PILOT_REDACTION_AND_AUTH_SPEC.md` 完成 30–50 对脱敏样本授权与入库（严禁入 Git）。
- 按 `docs/pilot/PILOT_SAMPLING_AND_ANNOTATION_GUIDE.md` 完成双盲标注与仲裁，生成 `adjudicated_gt.json` 与引擎预测 `civs_pred.json`。
- 执行：
  ```bash
  python scripts/pilot_v1_evaluator.py --gt adjudicated_gt.json --pred civs_pred.json --real-authorized --out v1_pilot_report.json
  ```
- 验收标准：标注员 `Kappa >= 0.85`，高风险漏报（`CRITICAL_MISS_FALSE_PASS`）严格为 `0`，报告同时附带 95% Clopper-Pearson 置信区间。

## 2. V2：内网全依赖联调与故障演练（`scripts/intranet_v2_drill.py`）
- 在内网验收机加载只读环境变量后执行：
  ```bash
  python scripts/intranet_v2_drill.py --timeout 3.0 --out v2_intranet_drill.json
  ```
- 核对 CIVS MySQL、外部 Oracle、外部 MySQL（或书面豁免）、青云 S3、企业 SMTP、AI 基座 6 项均为 `REACHABLE`（脱敏输出，零密码泄露）。

## 3. V3：目标机 4C/8GB 端到端性能与 MySQL 压测（`scripts/target_v3_perf_acceptance.py` & `backend/scripts/r1_mysql_benchmark.py`）
- 在 4C/8GB 目标机使用 Windows Job Object / Linux cgroup 限定进程树资源，对同哈希真实 PDF 执行至少 3 轮连续端到端请求，汇总：
  ```bash
  python scripts/target_v3_perf_acceptance.py --runs timed_runs.json --real-sample --target-seconds 30
  ```
- 在独立可销毁 MySQL 8.0+ 压测库执行 10k/100k 记录与 20 并发双实例争抢：
  ```bash
  python backend/scripts/r1_mysql_benchmark.py --db-url "mysql+pymysql://bench:pw@host:3306/civs_bench_isolated" --records 10000 --concurrency 20
  ```
