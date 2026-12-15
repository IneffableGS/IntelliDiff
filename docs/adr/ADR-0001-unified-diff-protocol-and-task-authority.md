# ADR-0001: 统一多格式对比协议（v1.0）与单事实源任务表归属

- **状态**：`Accepted`
- **日期**：2026-12-14
- **决策参与方**：平台架构 / 后端引擎 / 质量治理
- **关联决策**：DEC-01、DEC-02、DEC-07

---

## 1. 背景与问题

CIVS 正在从专用双版 PDF 核验系统演进为统一的多格式内容对比与差异验证平台。现有 `pdf_compare_tasks` 表、`pdf_compare_store.py` 与 `/api/v1/pdf-compare/*` 路由承载了 `engine-v3.1-recovery-rc1`、批量跑批与历史验收台账的完整生命周期。在引入统一平台表 `compare_tasks` 与统一协议 `unified-diff-protocol-v1.0` 时，必须解决两大核心风险：
1. 若将 PDF 大体积 `result_json` / `reviews_json` 同时双写进 `pdf_compare_tasks` 与 `compare_tasks`，会产生双重事实来源、状态漂移与存储翻倍；
2. 若强行要求所有格式引擎共用同一套位置坐标、置信度公式或判定口径，将导致编造置信度或丢失 PDF 原始证据链。

## 2. 决策结论

1. **分阶段接入格式（DEC-01）**：Phase 1 仅正式接入 `pdf`（通过薄适配层无损包装 `engine-v3.1-recovery-rc1`）；TXT、Markdown、图片、代码、结构化数据仅预留格式/引擎/查看器接口契约，在 Phase 2–3 分批实施，绝不创建空引擎或伪功能入口。
2. **明确单事实源归属的 `compare_tasks` 设计（DEC-02）**：
   - 新增 `compare_tasks` 表（迁移 `20261214_0008`）作为多格式统一平台任务注册与路由表；
   - **PDF 任务（`engine_id = "pdf_v31"`）**：`pdf_compare_tasks` 继续作为唯一权威执行、大结果 JSON（`result_json`）、人工复核（`reviews_json`）与分布式租约表；`compare_tasks` 仅保存轻量路由/归属索引（`source_table = "pdf_compare_tasks"`、`source_task_id = "PC-..."`、`created_by`、`format_family`、`engine_id`、`engine_version`、`compare_mode`、`options_json`），**严禁重复存储 PDF `result_json` 或 `reviews_json`**。统一 API 读取详情、分页证据、提交复核或取消任务时，直接委托并实时解析权威表；
   - **未来原生多格式任务（Phase 2–3）**：`compare_tasks` 作为唯一权威表持久化 `unified_result_json` 与 `reviews_json`（`source_table = "compare_tasks"`）。
3. **统一差异结果协议 `unified-diff-protocol-v1.0`**：
   - 定义显式版本化的 `ComparisonResult`、`UnifiedDifference`、`UnifiedLocation`（多态 `kind`，不强迫所有格式用相同坐标）、`UnifiedEvidence`、`UnifiedConfidence`（允许 `null`/未校准诚实标注，严禁编造）、`ReviewStatus`、`Provenance`、`ComparisonStatus`、`UnifiedCoverageLedger` 与 `engineExtensions`；
   - PDF 映射层无损透传全部 `diffs`、`differenceEvents`、`diffCards`、`rawEvidences`、`evidenceRelations`、`coreChecks`、`layoutHealth`、`aiObservability` 与 Fail-Closed 覆盖率账本，严禁将“0 条差异但覆盖不全”判定为 `PASS`。
4. **复用既有资源治理与安全边界**：统一 API 复用 `pdf_compare_store` 既有 `spawn` 子进程隔离、`BoundedTaskQueueGuard`、`task_lease`、`RbacCsrfMiddleware` 与 `StreamingUploadLimitMiddleware`，严禁重复进程管理或重复超时计时。

## 3. 影响与回滚

- **正面收益**：零修改 `backend/app/services/pdf_compare/*` 核心算法；零双重事实源；`/api/v1/pdf-compare/*` 与保险跑批 100% 向后兼容；
- **迁移与回滚**：迁移 `20261214_0008` 仅新增独立表 `compare_tasks` 及其索引，不改任何既有 19 张表列结构；支持直接 `alembic downgrade 20261213_0007` 无损回滚。
