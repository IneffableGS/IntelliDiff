# IntelliDiff × Paddle Document AI 性能优化 V2 专项技术报告

> **分支**：`feat/document-ai-performance-optimization`（基于 `main` `42b4e7a` / `v1.0.0-docai-off-rc1`）  
> **实施范围**：仅优化 IntelliDiff 侧模型调用策略、区域识别、多级路由、证据复用、在途合并、渐进式持久化与观测治理；**不修改 Paddle 模型权重、推理框架、site-packages 或远端部署环境**；**零侵入冻结核心**（`backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py`、`backend/tests/ground_truth/baseline/*` 均 0 字节修改）。  
> **安全与发布边界**：默认 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`、`DOCUMENT_AI_MAX_CONCURRENCY=1`；本地机制测试与 A–F 消融实验严格标注 `SIMULATED_MOCK`，**不等同于真实内网模型耗时或业务准确率收益**；真实内网模型性能与业务价值验收保持 `DEFERRED` 门禁。

---

## 一、公司内网真实模型环境与已证实推理事实

### 1.1 目标内网模型宿主机硬件与部署约束（`10.154.0.54`）
- **操作系统与硬件**：银河麒麟 V10 Linux x86_64，8 逻辑 CPU，16GB 物理内存（系统识别 ~15 GiB），**无 GPU、无公网、Swap 已完全关闭**。
- **部署与资源硬限制**：`/app/paddleocr-vl`（PaddleX Release `3.8.0-r1`），主模型 `PaddleOCR-VL-1.8-0.9B`（`/layout-parsing`），轻量模型 `PP-OCRv5`（`/ocr`），VL 推理后端 `native`，`CPU_THREADS=6`，`CPUQuota=600%`，cgroup v1 内存硬限制 `12 GiB`，`MIN_MEM_AVAILABLE_MIB=12288`，VL `Batch Size=1`，**模型并发 = 1**，API 本机监听 `127.0.0.1:8080`。
- **互斥运行档位**：`PP-OCRv5` 与 `PaddleOCR-VL-1.8` 互斥运行，**严禁 IntelliDiff 自动启动、停止或切换远端模型档位**。

### 1.2 已观测到的真实推理性能事实（严禁外推为全文档平均/P95）

| 观测项目 | 真实观测值 | 说明与边界 |
|---|---|---|
| `512 × 256` 单行文字图片（VL） | API 成功 **52.12 s**（客户端总耗时 **52.194 s**） | 仅代表单一简单样本，不代表全文档均值 |
| `1524 × 1368` 复杂文档图片（VL） | 返回成功，耗时约 **26 分钟（~1560 s，用户观察值）** | 仅代表单一高复杂度整页样本，严禁描述为所有文档均值或 P95 |
| cgroup 内存峰值 / `memory.failcnt` / Swap | 峰值 **8.763 GiB** / `failcnt = 0` / Swap = **0** | 在 12 GiB 限额内未触发 OOM 或交换 |
| CPU 线程级监控与整机利用率 | 30 个线程中长期**仅 1 个线程接近 100% CPU**，整机空闲约 **87%**，磁盘 I/O 等待接近 **0%** | 明确呈现单线程计算瓶颈而非内存/I/O 瓶颈 |
| PaddleX 本地源码排查结论 | VL Pipeline 默认显式传入 `use_cache=True` 且透传至 `generate()`；`PADDLE_PDX_CPU_NUM_THREADS` 主要作用于静态图路径，不能直接认定对 VL 动态图自回归生成生效；生成 Token 上限存在 `4096`/`8192` 不同路径 | 瓶颈高度可能涉及原生动态图算子、自回归解码、版面区域数量与视觉 Token 计算，尚未定位至具体算子 |

> **核心工程启示**：在 8C16G 纯 CPU 环境下，整页复杂文档调用 VL 的成本极高（可达数十分钟），而单行局部小图耗时比整页复杂图低一个数量级以上。因此 IntelliDiff 侧最直接、确定、安全的优化路径是：**绝不将 Paddle 全页解析作为常规 PDF 对比必经环节**，通过「精准困难区域筛选 + 真实页面对齐单侧优化 + ROI 局部裁剪 + L1/L2 持久化内容寻址缓存 + 跨任务 Single-Flight 去重 + 断点续跑」，最大限度消除不必要的模型调用、输入像素量与重复推理。

---

## 二、改造前系统（`main` `42b4e7a`）独立事实审计

逐项核实 `backend/app/services/document_ai/` 源码后确认以下 10 项事实缺陷：

| 序号 | 缺陷模块 | 改造前事实 | 性能/准确性影响 | V2 解决方案 |
|---|---|---|---|---|
| 1 | `orchestrator.py::render_pdf_page_png` | 固定 150 DPI 渲染完整 PDF 页面 | 局部差异也被迫发送整页高像素大图，视觉 Token 与版面检测耗时倍增 | `roi_renderer.py` 支持 PDF 原始坐标直接裁剪、上下文边距扩展、相邻合并、CropBox/旋转处理与坐标反映射 |
| 2 | `orchestrator.py::execute_claimed_document_ai_job` | 仅按页面循环调度，缺少区域级推理计划与成本比较 | 无法判断「多小 ROI vs 单次整页」哪个总成本更低 | `plan_page_rois()` 综合 ROI 数量、面积占比、固定请求开销、缓存命中与模型档位自动决策 |
| 3 | `orchestrator.py` 双侧循环 | 按同一页码 `pno` 分别渲染 `old.pdf` 与 `new.pdf` | 插页、删页、页码错位或重排时发送错页；一侧已有清晰原生文本仍冗余调用双侧 | `router_v2.py` 基于 `pageMatches` 真实页面对齐并按左右侧证据质量决定单侧或双侧调用 |
| 4 | `service.py::select_difficult_pages` | 仅简单规则打分，未考虑实际模型档位成本与预算 | 缺少 L0–L5 分级路由与互斥档位防误升级护栏 | `router_v2.py` 实现 L0–L5 路由、保险领域风险权重、保守不确定性成本区间与互斥档位防误升级 |
| 5 | `cache.py::DocumentAICache` | 仅进程内 LRU，重启即失；且直接缓存含首次 `page_no` 的对象 | 跨进程/重启无法复用；跨任务命中时会错误传播首次任务的 `page_no` | `persistent_cache.py` 建设 L1 内存 + L2 SQLite WAL 持久化内容寻址缓存，中性存储 + 命中重绑定 |
| 6 | `limiter.py` | 仅有单并发互斥，无同源输入在途合并 | 两个任务并发请求同一困难区域时后者排队/拒绝或重复推理 | `single_flight.py` 实现跨线程/跨进程 Single-Flight，同源在途自动合并、取消隔离与超时 Fail-Closed |
| 7 | `config.py` 超时与预算 | VL 仅单一 180s 超时，无单任务调用数/额外耗时预算与专项诊断长超时分离 | 盲目全局放宽至 1800s 会拖垮常规交互，180s 又无法支撑管理员专项长耗时诊断 | 分离 6 类耗时概念、新增 `max_calls_per_task` / `max_task_extra_budget_ms` 与管理员专项 `diagnosticLongRun` |
| 8 | `paddle_client.py` 参数构造 | 固定硬编码基础参数，无能力矩阵与指纹绑定 | 无法安全评估 PaddleX 3.8 可选参数，也缺乏参数变更触发契约重验与缓存失效机制 | `api_capabilities.py` 建立显式白名单、类型边界、未验证参数默认拦截与指纹绑定 |
| 9 | `orchestrator.py` 落盘时机 | 所有页面跑完后才一次性写入 DB | 跑完第 1 个区域后崩溃/重启导致已完成结果丢失并重复推理 | 区域级渐进式 DB 落盘 + 确定性 `unitId` 断点续跑（已完成区域免重复推理） |
| 10 | `service.py` 可观测性 | 仅统计总耗时与命中率 | 无法归因调用减少、像素降幅、单侧比例或各阶段真实耗时 | `budget_telemetry.py` 覆盖 11 阶段耗时、成本归因与诚实样本量门槛（`<5` 不虚构 P50/P95） |

---

## 三、V2 精准调用与证据复用架构

### 3.1 新增与升级模块清单（零侵入受保护核心）

- `backend/app/services/document_ai/roi_renderer.py`（P0-1 & P1-1）：ROI 候选生成、保险 KV/表格语义边距保护、重叠合并、ROI vs 整页成本决策、内容感知自适应 DPI（保护小数点/千分位/数字/正负号/百分比/单位/小字条款，仅无损 PNG）、CropBox/MediaBox/旋转处理与精确逆坐标映射。
- `backend/app/services/document_ai/strategy/insurance_domain.py`（复用 Phase 4 成熟规则）：保险核心字段属性矩阵与关键数值/金额/单位 Token 识别（与 `AGENTS.md` 规则 #4 一致）。
- `backend/app/services/document_ai/router_v2.py`（P0-2 & P0-3）：L0–L5 六级核验路由、真实页面对齐（1:1 / 1:N / N:1 / 插页 / 删页 / 错位 / 重排）、左右侧证据独立评估（单侧 vs 双侧决策）与保守不确定性成本区间估计。
- `backend/app/services/document_ai/persistent_cache.py`（P0-4）：L1 内存 LRU + L2 SQLite WAL 跨进程持久化内容寻址缓存（零 Redis/Kafka 依赖），11 维完整缓存键、页码/任务中性存储与命中重绑定、SHA-256 完整性校验、损坏安全降级、TTL/容量/磁盘配额淘汰、严禁缓存失败/部分/超时输出、严禁视觉相似度/文件名复用。
- `backend/app/services/document_ai/single_flight.py`（P0-5）：基于 `CrossProcessStateStore`（POSIX `flock` / Win32 `msvcrt`）的跨线程与跨进程 Single-Flight 合并，等待者取消不中断领导者、超时保持 `remoteBusyUncertain` Fail-Closed 不重提。
- `backend/app/services/document_ai/api_capabilities.py`（P1-2）：PaddleX 3.8 参数能力矩阵与白名单治理，未验证候选参数（`useLayoutDetection`/`minPixels`/`maxPixels`/`maxNewTokens`）默认绝不外发，复杂表格与整页严禁关闭版面检测。
- `backend/app/services/document_ai/budget_telemetry.py`（P1-3 & 第 13 节）：11 阶段耗时遥测、成本归因统计、6 类耗时概念分离、仅记录服务端实际返回的 `serverTelemetry`（绝不凭空推算 Paddle 算子耗时）。
- `backend/app/services/document_ai/orchestrator.py` & `service.py` & `config.py` & `protocol.py` & `paddle_client.py`：无缝集成 V2 管线、区域级渐进式落盘与断点续跑，提供 `DOCUMENT_AI_PERF_OPT_ENABLED=false` 一键回退至 V1 整页双侧策略。
- `backend/app/api/v1/document_ai.py` & `rbac_policy.py` & `openapi_v1_contract.json`：扩展 `/tasks/{task_id}/run` 支持 `strategy`/`resume`/`diagnosticLongRun`（管理员专属），新增管理员审计接口 `POST /api/v1/document-ai/cache/clear`（OpenAPI 路由 `118 → 119`）。
- `src/types/documentAi.ts` & `src/components/DocumentAiEvidenceDrawer.tsx` & `src/components/DocumentAiStatusPanel.tsx`：遵循 `DESIGN.md`（直角 `rounded-none`、仅徽章 `2px`、樱桃红 `#D2042D`、`≥12px`、零虚假进度条），展示真实区域进度、ROI 像素缩减、L1/L2 缓存与在途合并、单侧优化及断点续跑入口。

### 3.2 改造前后调用策略对照

| 维度 | V1（改造前 `main`） | V2（性能优化后，可回退） |
|---|---|---|
| 常规健康原生 PDF | 不触发或全页处理 | **L1 确定性引擎直接覆盖，0 次外部模型调用** |
| 困难页对齐方式 | 同页码 `old[p]` + `new[p]` | **基于 `pageMatches` 真实映射 `old[p_old]` ↔ `new[p_new]`**（支持插/删/错位/重排） |
| 左右侧调用策略 | 固定双侧调用 | **单侧原生证据充足时仅调用困难侧**；双侧不确定或双侧低质关键数值差异保留双侧 |
| 图像输入粒度 | 固定整页 150 DPI | **优先合并 ROI 裁剪 + 上下文保护 + 自适应 DPI（数值/表格提升至 180–200 DPI）**；跨页续表/碎片过多/面积 >65% 自动回退整页 |
| 缓存与去重 | 进程内 LRU（重启清空、页码易串） | **L1 内存 + L2 SQLite WAL 跨进程持久化 + 中性重绑定 + 跨进程 Single-Flight 合并** |
| 断点与落盘 | 全部完成后一次写 DB | **逐区域渐进式落盘 + 确定性 `unitId` 断点续跑免重复推理** |
| 回退方式 | `DOCUMENT_AI_ENABLED=false` | `DOCUMENT_AI_ENABLED=false` 秒级全关，或 `DOCUMENT_AI_PERF_OPT_ENABLED=false` 切回 V1 策略 |

---

## 四、A–F 受控消融实验结果（`SIMULATED_MOCK`）

> **诚实溯源声明**：以下实验通过 `scripts/benchmark_document_ai_v2.py --profile lightweight` 在本地受控 HTTP Mock + PyMuPDF 真实多场景合成语料（6 个场景：健康原生 PDF、单侧扫描金额小数点差异、插页错位+90°旋转+正负号百分比差异、跨页复杂现金价值表、跨任务跨重启完全相同区域 A/B）上实测产出。**`executionMode = SIMULATED_MOCK`、`isRealModelEvidence = false`**，仅证明调用次数缩减、ROI 像素缩减、单侧选择、L2 跨重启缓存复用与确定性裁决不可变性等机制正确性，**不代表真实内网 Paddle 推理耗时或业务准确率收益**。

| 实验组 | 策略说明 | 实际远端调用数 | 缓存命中数 | ROI 单元 | 整页单元 | 单侧单元 | 发送总像素 | 发送总字节 | 权威裁决不可变 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **A 组** | 现有确定性完整引擎（Document AI OFF） | **0** | 0 | 0 | 0 | 0 | 0 | 0 B | **100% 不变** |
| **B 组** | 改造前 `main` 基线（整页 150 DPI + 双侧 + 冷启动） | **10** | 0 | 0 | 10 | 0 | 21,762,000 | 183,525 B | **100% 不变** |
| **C 组** | L0–L5 多级路由 + 真实页面对齐 + 单侧选择 | **9** | 0 | 0 | 9 | 1 | 19,585,800 | 165,196 B | **100% 不变** |
| **D 组** | C 组 + ROI 局部裁剪、上下文保护与整页成本决策 | **9** | 0 | 7 | 2 | 1 | 5,048,634 | 83,852 B | **100% 不变** |
| **E 组** | D 组 + 自适应 DPI（数值 ROI 提至 200 DPI）与预算护栏 | **9** | 0 | 7 | 2 | 1 | 6,265,540 | 88,287 B | **100% 不变** |
| **F 组** | E 组 + L1/L2 持久化缓存（含重启复测）+ 在途合并 + 断点 | **4** | **5** | 7 | 2 | 1 | **3,089,789** | **42,129 B** | **100% 不变** |

**关键机制验证结论（相对 B 组基线）**：
1. **A 组 OFF 模式严格零外调**：`0` 次外部模型请求，确定性核验零回归。
2. **远端调用次数缩减 60.0%**（`10 → 4` 次）：C 组单侧选择消除干净基准侧冗余调用，F 组 L1/L2 持久化缓存（含进程重启后跨任务复用）进一步消除 5 次完全相同区域的重复推理。
3. **输入像素量缩减 85.8%**（`21,762,000 → 3,089,789 px`），且跨页复杂现金价值表（2 单元）自动安全回退整页未被截断，数值/小数点 ROI 自动提升至 200 DPI 保护清晰度（D → E 像素温和上调即体现清晰度优先原则）。
4. **互斥档位护栏**：`--profile vl` 下常规 OCR 任务绝不无条件升级至 VL，同步路径自动拦截 VL（`vl_allowed_in_sync=false`）。

---

## 五、内网真实模型性能与业务价值验收操作手册（`DEFERRED` 门禁）

在公司内网获得正式授权后，在测试环境执行以下验收步骤（严禁未经验收在生产开启 `DOCUMENT_AI_ENABLED=true` 或 `MODE=assist`）：

### 5.1 全页 vs ROI 真实模型耗时与完整性对拍（`REAL_INTRANET_MODEL`）
```bash
# 1. PP-OCRv5 轻量档位（需先确认 10.154.0.54 ACTIVE_PROFILE=lightweight）
/idiff/backend/.venv/bin/python /idiff/scripts/verify_document_ai_intranet.py \
  --base-url http://10.154.0.54:8080 \
  --allowed-hosts 10.154.0.54 \
  --profile lightweight \
  --pdf /path/to/desensitized_policy_sample.pdf --page 1 \
  --roi-bbox 60,110,420,210 \
  --timeout 60 --repeat 2 \
  --record-id INTRANET-V2-LW-20261226 \
  --out /tmp/docai_v2_lightweight_acceptance.json

# 2. PaddleOCR-VL-1.8 档位（需模型机已切换至 ACTIVE_PROFILE=vl，单并发错峰执行）
/idiff/backend/.venv/bin/python /idiff/scripts/verify_document_ai_intranet.py \
  --base-url http://10.154.0.54:8080 \
  --allowed-hosts 10.154.0.54 \
  --profile vl \
  --pdf /path/to/desensitized_policy_sample.pdf --page 1 \
  --roi-bbox 60,110,420,210 \
  --timeout 1800 --repeat 1 \
  --record-id INTRANET-V2-VL-20261226 \
  --out /tmp/docai_v2_vl_acceptance.json
```

### 5.2 可选 PaddleX 3.8 参数兼容性受控探测（显式 Opt-in）
```bash
# 仅在需要评估单一文本行 ROI 跳过版面检测时执行（不修改远端任何文件）
/idiff/backend/.venv/bin/python /idiff/scripts/verify_document_ai_intranet.py \
  --base-url http://10.154.0.54:8080 \
  --allowed-hosts 10.154.0.54 \
  --profile vl \
  --image /path/to/single_line_sample.png \
  --timeout 300 --probe-optional-params \
  --out /tmp/docai_v2_param_probe.json
```

### 5.3 内网实机验收准入清单（全部签字后方可进入灰度）

| 验收项 | 目标验证内容 | 当前状态 |
|---|---|---|
| `IV-V2-01` | 银河麒麟 V10 + `10.154.0.54` 真实 `/ocr` 与 `/layout-parsing` 整页 vs ROI 实测耗时与数字/金额/表格完整性对比 | **`DEFERRED`**（待内网实测） |
| `IV-V2-02` | L2 SQLite WAL 持久化缓存目录权限（`0700`/`0600`）、多进程并发读写及服务重启跨任务零外调验证 | **`DEFERRED`**（待麒麟实机验证） |
| `IV-V2-03` | 跨进程 Single-Flight 在 Linux `fcntl.flock` 下并发去重及超时 `remoteBusyUncertain` 保护验证 | **`DEFERRED`**（待麒麟实机验证） |
| `IV-V2-04` | MySQL 8.0 真实并发事务下渐进式区域落盘、断点续跑与 `FOR UPDATE` 无锁死验证 | **`DEFERRED`**（待内网 MySQL 验证） |
| `IV-V2-05` | 真实脱敏保单与产品说明书核心字段/现金价值表双盲抽检，确认 ROI 裁剪与坐标反映射零漏检/零错位 | **`DEFERRED`**（待内网样本验证） |

---

## 六、下一阶段 Paddle 推理后端优化建议（独立立项，本轮不改远端）

鉴于 10.154.0.54 上观测到「30 线程中仅 1 线程满载、整机 CPU 空闲 ~87%、复杂图 ~26 分钟」的明确现象，下一阶段针对 Paddle 服务端可按优先级推进以下独立验证：
1. **算子与线程级 Profiling**：在测试机使用 `py-spy` / `perf record` / `strace` 定位 VL `generate()` 单线程满载究竟发生在 Paddle 动态图 CPU 算子（如 Attention/MatMul 未启用多核 OpenMP/OneDNN）、Python 侧前后处理还是 Tokenizer/Layout 子模块。
2. **核验并行环境变量对动态图生效性**：在隔离测试实例验证 `OMP_NUM_THREADS=6`、`MKL_NUM_THREADS=6`、`CPU_NUM=6`、`FLAGS_use_mkldnn=1` / OneDNN 开关在 8C16G 无 Swap 约束下是否提升多核利用率且不突破 12 GiB cgroup 内存限额。
3. **评估高性能 CPU 推理后端**：调研 PaddleOCR-VL-1.8 导出至 **llama.cpp / OpenVINO / ONNX Runtime / FastDeploy C++** 或 INT8/INT4 权重量化在纯 CPU 环境下的精度与吞吐，避免纯 Python 动态图自回归解码开销。
4. **拆分版面检测与文本识别**：对非复杂表格的普通困难页坚持使用 **PP-OCRv5（轻量档位）** 配合 IntelliDiff ROI 局部裁剪，将 **PaddleOCR-VL-1.8** 严格限定于异步复杂表格与跨页结构化复核。
