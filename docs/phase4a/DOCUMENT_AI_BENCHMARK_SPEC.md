# Document AI Benchmark 样本与量化指标规范（Phase 4A）

> **路径**：`backend/benchmarks/document_ai_benchmark/`  
> **隔离红线**：本基准完全独立于既有受保护的 `backend/tests/ground_truth/baseline/`，**0 字节修改**既有确定性引擎基线与盲测集；所有样本均为程序可复现合成的非敏感保险/文档 PDF，**零 PII、零未授权真实保单**。

---

## 一、目录结构与样本注册表

```text
backend/benchmarks/document_ai_benchmark/
├── build_benchmark.py       # 确定性合成 PDF 与标准标注生成器
├── registry.json            # 样本注册表（8 场景元数据与困难页真值）
├── configs/
│   └── experiments.json     # A/B/C/D/E 对照实验标准配置与预算约束
└── ground_truth/
    ├── DAI-BM-001.json      # 1. 健康原生电子保单（对照组：不应触发 AI）
    ├── DAI-BM-002.json      # 2. 扫描件保障计划页（保额与等待期数字差异）
    ├── DAI-BM-003.json      # 3. CMap / ToUnicode 乱码责任条款（给付比例差异）
    ├── DAI-BM-004.json      # 4. 复杂现金价值表（扫描/边界不确定表格单元格差异）
    ├── DAI-BM-005.json      # 5. 低对比度噪点扫描件（首期保费细微差异）
    ├── DAI-BM-006.json      # 6. 多栏排版产品说明书（责任免除年期差异）
    ├── DAI-BM-007.json      # 7. 原生保单细微小数/百分号/单位差异（对照组：原生可检出）
    └── DAI-BM-008.json      # 8. 跨页续表利益演示表（跨页现金价值差异）
```

---

## 二、单样本真值标注字段规范（`ground_truth/<sampleId>.json`）

| 字段 | 类型 | 说明 |
|---|---|---|
| `sampleId` / `scenario` / `docType` | `string` | 唯一样本 ID、场景类别与文档类型（`policy_contract` / `product_manual`） |
| `synthetic` / `piiFree` | `bool` | 强制标注 `true`（内网如扩充授权脱敏样本集须单独隔离目录且严禁入 Git） |
| `pageCount` | `int` | 样本页数 |
| `expectedDifficultPages` | `int[]` | 人工标注的真正需要 AI 复核的困难页列表（对照组为空 `[]`） |
| `referenceNewText` | `string` | 目标文档全文规范真值（用于 CER 计算） |
| `expectedNewFields` | `Record<string, string>` | 对应 `docs/core-fields-reference.md` 的核心字段真值 |
| `expectedNewNumbers` | `string[]` | 关键数字、金额、百分号、年期与单位真值列表 |
| `expectedNewTableRows` | `string[][]` | 预期结构化表格二维行数组（用于表格结构与单元格准确率） |
| `expectedDiffs` | `{diffId, oldToken, newToken}[]` | 人工标注的实质业务差异列表 |
| `pageSignals` | `object` | 确定性引擎页面信号与基线本地 OCR 观察基线 |
| `simulatedResponses` | `object` | **仅供离线模拟演练验证评估管线**的 Mock 响应（严禁替代真实内网模型实测） |

---

## 三、11 项核心量化指标定义（`evaluation/metrics.py`）

| 指标 | 公式 / 计算口径 | 业务意义 |
|---|---|---|
| **1. 字符错误率 `CER`** | `Levenshtein(norm(ref), norm(hyp)) / max(1, len(norm(ref)))` | 衡量字符级文本保真度（越低越好） |
| **2. 字段识别准确率 `fieldAccuracy`** | 命中的核心字段数 / 标注核心字段总数 | 衡量 26 项保险核心字段完整检出能力 |
| **3. 数字与金额准确率 `numericAccuracy`** | 精确匹配的数字/金额/百分号/单位多重集计数 / 真值总数 | 衡量高风险金融数字（含千分位与 1–5 位短整数）保真度 |
| **4. 表格结构与单元格准确率 `tableCellAccuracy`** | 位置与值均匹配的单元格数 / 预期非空单元格总数 + `structureMatch` | 量化现金价值表、利益演示表的结构化抽取收益 |
| **5. 差异检测 `Precision / Recall / F1`** | `TP/(TP+FP)`、`TP/(TP+FN)`、`2PR/(P+R)` | 衡量端到端实质业务差异检出质量 |
| **6. 漏检率与误报率 `missRate / falsePositiveRate`** | `FN/(TP+FN)` 与 `FP/(TP+FP)` | 保险合规最核心安全底线（漏检率须趋近 0） |
| **7. 困难页筛选准确率 `routingPrecision/Recall/F1`** | 选中页与 `expectedDifficultPages` 的精确率/召回率/F1 | 评估智能路由器是否精准命中真困难页 |
| **8. AI 调用覆盖率与无效调用率 `aiCallCoverage / wastedCallRate`** | `选中页数 / 总页数`；`误选非困难页数 / 总选中页数` | 量化 4C8G 单并发资源浪费程度（越低越好） |
| **9. 单页耗时与端到端额外耗时 `perPageLatencyMs / e2eOverheadMs`** | 含本地解析与远端调用均值及相对基线 B 的额外耗时 | 评估对交互等待与单并发队列的真实开销 |
| **10. CPU / 内存 / Swap 消耗 `cpuTimeMs / peakRssMb / swapDeltaMb`** | 跨平台进程 CPU 时间、工作集/VmRSS 与 Swap 增量采样 | 评估 4C8G 离线宿主机的内存安全余量 |
| **11. 单次 AI 调用有效证据增量 `evidenceGainPerCall`** | `(本组 TP 差异数 - 基线 B 组 TP 差异数) / totalAiCalls` | 核心 ROI 指标：单位模型调用换取的新增有效差异检出量 |

---

## 四、模拟实验与真实实验严格区分规范

1. 所有实验报告 JSON 与 Markdown 必须强制输出 `executionMode`（`SIMULATED_MOCK` / `RECORDED_REPLAY` / `REAL_INTRANET_MODEL`）与布尔标记 `isRealModelEvidence`。
2. 当 `isRealModelEvidence=false` 时，报告头部强制嵌入防误用声明，**禁止任何人员或汇报材料将 Mock/模拟指标引用为真实 PaddleOCR-VL-1.8 / PP-OCRv5 的准确率、耗时或业务 ROI 证据**。
3. 内网真机实验扩充授权脱敏真实保单时，样本文件必须存放在 Git 仓库之外的受控目录，仅可归档脱敏后的聚合指标报告。
