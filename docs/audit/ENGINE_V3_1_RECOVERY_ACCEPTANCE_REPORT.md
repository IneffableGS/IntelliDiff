# Engine v3.1 独立恢复候选基线验收报告（`engine-v3.1-recovery-rc1`）

**报告日期**：2026-12-14
**恢复候选版本标识**：`engine-v3.1-recovery-rc1`（独立候选基线，**不冒充**历史冻结版本 `engine-v3.1-accuracy-rc1`）
**独立分支**：`candidate/engine-v3.1-recovery-win`
**原始 RC1 清单保护**：`docs/audit/M0_BASELINE_INTEGRITY_MANIFEST.json` 保持原样未修改。
**独立恢复清单**：[ENGINE_V3_1_RECOVERY_MANIFEST.json](ENGINE_V3_1_RECOVERY_MANIFEST.json)

---

## 一、三方基线差异与测试数量差异溯源

| 对比维度 | `main`（已提交源码） | `candidate/engine-v3.1-recovery-win`（独立恢复候选） | 本地工作区 WIP |
|---|---|---|---|
| 引擎实现版本 | 已提交的 Engine v3.0 稳定内核（不含未提交 v3.1 WIP） | 完整 Engine v3.1 恢复候选（`engine-v3.1-recovery-rc1`） | 含未提交 Engine v3.1 WIP（`extract.py` / `session.py` 存在漂移） |
| 含 `execution_governance.py` | 否（因此 `main` 无需 `resource` 测试桩） | 是（已原生适配 Windows 条件导入 `resource` + Win32 Job Object，保留 Linux 路径） | 是（未跟踪文件，原版顶层硬导入 `resource` 导致 Windows 报错） |
| 含 `test_v31_*` 套件（29 项） | 否（已提交仅 451 项测试：447 passed, 4 skipped） | 是（共收集 **481** 项测试：整合 `main` 后 **477 passed, 0 failed, 4 skipped**） | 是（因 `extract.py`/`session.py` 漂移存在失败） |

**为何此前 `main` 无 `resource` 测试桩即可 447/447 通过**：
1. `main` 仅包含已提交的 Phase 0–3 治理与安全/可靠性/前端/运维代码，尚未合入未提交的 Engine v3.1 WIP（包括顶层硬导入 `resource` 的 `execution_governance.py` 与 29 项 `test_v31_*` 测试）。
2. 因此 `main` 的 447 passed + 4 skipped 与历史工作区 479/481 项测试之间的差额（约 30 项）完全来自于未提交的 `test_v31_*`、`diff_eval_v31` 等 Engine v3.1 测试文件。

---

## 二、恢复候选核心修复清单

1. **`backend/app/services/pdf_compare/session.py`**：恢复 `DocumentSession.telemetry_snapshot()`（基于 `len(self._doc)` 与 `_max_cache_bytes`），消除 8 项引擎回归阻塞。
2. **`backend/app/services/pdf_compare/extract.py`**：恢复 PyMuPDF `page.get_texttrace()` 的 `textZOrderSpans` 提取，修复 `vector_occlusion` 遮挡检测（`test_v31_*` 由 27/29 恢复至 **29/29**）。
3. **`backend/app/services/execution_governance.py`**：Windows 下条件导入 `resource` 并结合 `win_job_governance.py`（Win32 `CreateJobObjectW`），完整保留 Linux 原生 `resource` / `SIGKILL` / `/proc` 资源治理逻辑。
4. **`backend/app/services/engine_version.py`**：版本标识设为 `engine-v3.1-recovery-rc1`，与原始冻结 `engine-v3.1-accuracy-rc1` 明确区分。

---

## 三、自动化验证结果（零测试桩、零 `--ignore`、零 `-k`）

| 测试项 | 命令 | 结果 |
|---|---|---|
| Engine v3.1 全量专项（`test_v31_*`） | `pytest backend/tests/test_v31_*.py -q` | **29 / 29 PASSED** |
| 受控扰动端到端评测（Phase 5） | `pytest backend/tests/test_v31_phase5_end_to_end_eval.py -v` | **PASSED**（Recall 19/19、Event Precision 19/19、F1 100%、fragmentationRate 0%） |
| 后端全量回归（整合最新 `main` 后） | `pytest backend/tests -rs --tb=line -q` | **477 passed, 0 failed, 4 skipped**（1 项缺真实保单 PDF，3 项需 Linux `/proc`） |
| 前端全量单测与构建 | `npm test && npm run build` | **63 / 63 PASSED**，构建 **PASS** |
| 原生 Linux 全量回归 | 目标 Linux x86_64 服务器运行 `pytest backend/tests -rs --tb=line -q` | **BLOCKED / NOT VERIFIED**（本机构建宿主机无原生 Linux/WSL 发行版） |

---

## 四、门禁结论

- **Windows 原生零桩回归**：`PASS`（477/477 可执行测试全绿，含 29/29 `test_v31_*`）。
- **Linux 原生全量回归**：`BLOCKED / NOT VERIFIED`（待目标 Linux 服务器离线安装后执行）。
- **基线替换建议**：因尚未在原生 Linux 环境完成全量实测，本次**不强制替换 `main` 冻结基线**；将完整整合后的独立候选分支 `candidate/engine-v3.1-recovery-win` 推送至远端，同时基于该干净候选树生成可上传内网 Linux 服务器的全量与增量离线部署包，待 Linux 实测与人工审批通过后正式合入 `main`。
