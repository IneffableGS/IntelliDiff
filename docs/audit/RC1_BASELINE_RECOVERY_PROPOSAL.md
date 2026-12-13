# Engine v3.1 候选基线（RC1）恢复与专项授权方案

> **日期**：2026-12-13｜**关联门禁**：Phase 0 / Track D1 & Engine v3.1 冻结基线完整性
> **现状判定**：**`BLOCKED`（等待项目负责人提供权威 RC1 原始文件并批准精确覆盖）**

## 1. 权威制品检索核实结论

已对当前 Git 仓库全量对象（全部本地/远程分支、所有 historical blobs）及工作区全部目录（`.data/`、`backend/build/`、`dist-offline/`）完成完整 SHA-256 扫描，确认以下 2 个权威 RC1 文件**不存在于当前机器**：

| 文件路径 | 预期权威 SHA-256 | 当前工作区状态 | 差异说明 |
|---|---|---|---|
| `backend/app/services/pdf_compare/session.py` | `456c23a7cabeebeb845110c3fa6766f898713e79e49fcd99b41a284869e99026` | `6924ef2b720f`（13,364 B，Git HEAD `4e1d289`） | 缺失 `DocumentSession.telemetry_snapshot()`（预期 14,197 B） |
| `backend/app/services/pdf_compare/extract.py` | `451224de749cb3d75c02dac879eceb45b6aa0afe7dfbd51cd374352412ca772d` | `148c6c50d7d9`（66,987 B，工作区既有 WIP） | 缺失 2,283 B（预期 69,270 B） |

> 遵循工程红线：**绝不自行拼接或伪造 RC1 代码**；本方案待人工提供原始 Linux RC1 归档中的上述 2 个文件并签署覆盖授权后立即执行。

## 2. 精确恢复执行步骤（待人工授权后运行）

1. **备份既有文件**：将当前 `session.py` 与 `extract.py` 备份至工作区外（如 `../rc1_backup_20261213/`）并保存 `diff -u` 留档，保护 `extract.py` 既有 WIP。
2. **校验权威来源与完整 SHA-256**：对提供的 2 个文件校验 LF 字节流 SHA-256，必须与上表 64 位哈希 100% 严格匹配，否则中止恢复。
3. **精确覆盖并复核 Manifest**：执行 `M0_BASELINE_INTEGRITY_MANIFEST.json` 33 项历史文件与 7 棵目录树全量校验。
4. **独立提交与原生 Linux 全量回归**：创建独立 Commit `chore(rc1): restore authoritative engine-v3.1-accuracy-rc1 session.py and extract.py`，并在原生 Linux 环境执行 `pytest backend/tests -rs --tb=line -q`（零 `--ignore`、零 `-k`、零 `resource` 测试桩）。
