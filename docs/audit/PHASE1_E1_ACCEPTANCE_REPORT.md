# CIVS Phase 1 / Track E1 验收报告（Engine v3.1 前端三层契约集成）

> **日期**：2026-12-13｜**状态**：**`PASS WITH LIMITATIONS`（离线前端实现、单测与构建全部 PASS；端到端真实 PDF 联调等待 Phase 0 RC1 基线恢复与 Gate B 放行）**
> **前置声明**：本 Track 仅依赖已离线 PASS 的 Track E0 与 Track S1，**未降低 Phase 0 任何验收标准，未虚标 `PHASE0_CLOSED`**。

## 1. 交付内容与修改文件

- [src/types/pdfCompare.ts](file:///d:/Print-Platform/src/types/pdfCompare.ts)：补全 Engine v3.1 三层契约 TypeScript 类型（`DifferenceEvent`、`EvidenceRelation`、`RawEvidenceItem`、`UnresolvedConflict`、`CoverageCompleteness`、`EngineBuildIdentity`、`EvidenceCollectionMeta`、`EvidenceIntegrityRef`、`finalVerdict` / `coreFieldVerdict` / `documentVerdict` 及 `evidenceFusionMs` / `policyMs` 阶段耗时字段）。
- [src/utils/engineV31Contract.ts](file:///d:/Print-Platform/src/utils/engineV31Contract.ts)：统一视图模型归一化（优先消费 `differenceEvents` / `diffCards`，无 `differenceEvents` 时无缝兼容历史 `diffs[]`）、按 `eventId` 建立 `evidenceRelations` 溯源索引、显式识别 `rawEvidences` 外置/截断状态、提供带 Cookie/CSRF 的分页拉取客户端（`fetchPagedRawEvidences` / `fetchPagedEvidenceRelations`）。
- [src/components/EngineV31AuditPanel.tsx](file:///d:/Print-Platform/src/components/EngineV31AuditPanel.tsx)：严格遵循 `DESIGN.md` Cut-Glass 直角玻璃与冷白纯蓝语义的独立可折叠「引擎证据契约与覆检审计」面板，展示覆盖完整度（`passEligible` / 阻断未检区）、版面健康事故、未解检测冲突、真实构建身份（`engineVersion` / `gitCommitSha` / `configHash` / `dirty`）、差异事件与关联溯源、以及原始证据显式截断提示与按需分页加载。
- [src/components/AiObservabilityPanel.tsx](file:///d:/Print-Platform/src/components/AiObservabilityPanel.tsx)：补齐 `evidenceFusionMs`（证据融合与溯源）与 `policyMs`（策略与最终裁决）阶段耗时标签。
- [src/App.tsx](file:///d:/Print-Platform/src/App.tsx)：在对比工作台可观测面板区挂载 `EngineV31AuditPanel`（默认折叠，不影响后台执行）。
- [src/utils/engineV31Contract.test.ts](file:///d:/Print-Platform/src/utils/engineV31Contract.test.ts)：新增 E1 专项契约单测。

## 2. 验证结果

- `npm test`：**`62 / 62 passed`**（含 3 项 E1 专项测试：三层契约归一化与溯源、历史 `diffs[]` 兼容、401/403/SHA-256 损坏/网络可重试错误分类，0 失败）。
- `npm run build`（Vite 8.3.8 生产构建）：**`PASS`**（1.84s）。
- **异常交互闭环（`dcb615e`）**：已补齐 401/403/SHA-256 证据完整性损坏（Fail-Closed）与网络错误重试按钮，以及差异事件卡片关联 `engineTask.reviews` 人工复核状态显示。
- **剩余限制**：待 Phase 0 权威 RC1 制品恢复与真实内网联调后，补充真实 PDF 任务的分页原始证据端到端视觉验收记录。
