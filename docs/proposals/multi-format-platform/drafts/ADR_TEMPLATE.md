# ADR-XXXX: <简明架构决策标题>

> **说明**：本文件为建议引入的轻量级架构决策记录（Architecture Decision Record）模板。正式启用时请将文件放置于 `docs/adr/` 目录，按顺序编号（如 `ADR-0001-unified-diff-protocol.md`）。ADR 一经 `Accepted` 不可篡改历史正文；若未来推翻决策，应新建后续 ADR 并将旧文档状态标记为 `Superseded by ADR-YYYY`。

- **状态**：`Proposed` | `Accepted` | `Deprecated` | `Superseded by ADR-YYYY`
- **日期**：YYYY-MM-DD
- **决策参与方**：<架构/后端/前端/运维/业务代表>
- **关联文档**：<关联的 ARCHITECTURE.md / DESIGN.md / 提案章节>

---

## 1. 背景与问题（Context）

用 3–5 句话说明促成本次决策的客观背景、当前系统事实约束（含内网离线、性能、安全或存量兼容限制）以及待解决的具体矛盾。

## 2. 备选方案评估（Options Considered）

### 方案 A（推荐）：<名称>
- **核心做法**：...
- **优点**：...
- **缺点/成本**：...

### 方案 B：<名称>
- **核心做法**：...
- **优点**：...
- **缺点/成本**：...

## 3. 最终决策（Decision）

明确陈述最终采纳的方案、适用范围、硬性边界条件（例如不可破坏的 Fail-Closed 规则或兼容周期）。

## 4. 影响与后果（Consequences）

- **正面收益**：...
- **需要承担的代价/风险**：...
- **离线部署与运维影响**：（是否新增 wheel、系统依赖、数据库迁移、内存开销）
- **回滚策略**：...

---

## 建议首批创建的 4 篇 ADR 清单

1. `docs/adr/ADR-0001-unified-diff-protocol.md` — 统一多格式四层差异与覆盖率协议（兼容 PDF v3.1）
2. `docs/adr/ADR-0002-two-tier-execution-isolation.md` — 轻量工作池与重型隔离池双级调度架构
3. `docs/adr/ADR-0003-left-sidebar-five-zone-workbench.md` — 前端从顶栏长滚重构为左侧可折叠五区工作台
4. `docs/adr/ADR-0004-offline-multi-format-parsers.md` — 公司内网离线多格式解析与 AST 库选型
