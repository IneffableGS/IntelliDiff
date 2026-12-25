# PaddleOCR-VL-1.8 / PP-OCRv5 纯 CPU 推理性能瓶颈归因与优化研究报告

> **适用目标机**：`10.154.0.54`（银河麒麟 V10 Linux x86_64，8 逻辑 CPU，16GB 物理内存 / ~15 GiB 可用，无 GPU，无公网，Swap=0，cgroup v1 内存硬限制 `12 GiB` / `CPUQuota=600%` / `CPU_THREADS=6`，`/app/paddleocr-vl`，PaddleX `3.8.0-r1`，`VL Batch Size=1`，并发 `1`）。  
> **研究边界**：本报告基于 PaddleOCR-VL-0.9B 官方架构文档、PaddleX 3.x 源码与已观测真实运行事实编制，**严禁未经验证假设所有推理后端均兼容，严禁擅自替换或修改内网正式模型服务**。所有服务端实验均须在独立隔离端口或非生产时段按可回滚方案验证。

---

## 一、已证实运行事实与架构级根因拆解

### 1.1 真实观测事实（不可外推为均值/P95）
- `512 × 256` 单行文字图片（VL `/layout-parsing`）：API 耗时 **52.12 s**（客户端总耗时 **52.194 s**）。
- `1524 × 1368` 复杂文档图片（VL `/layout-parsing`）：耗时约 **26 分钟（~1560 s，用户观察值）**。
- 资源画像：cgroup 内存峰值 **8.763 GiB**（< 12 GiB 限额，`memory.failcnt = 0`），Swap = **0**，磁盘 I/O 等待接近 **0%**；**30 个线程中长期仅 1 个线程接近 100% CPU**，整机空闲率约 **87%**，CPU 亲和性 `0–7`，未新增 CPU 配额限流。
- PaddleX 本地源码已核实：VL Pipeline 默认显式传入 `use_cache=True` 并透传至 `generate()`；`PADDLE_PDX_CPU_NUM_THREADS` 主要涉及静态图推理路径；生成上限存在 `4096 / 8192` 不同代码路径。

### 1.2 PaddleOCR-VL-0.9B 实际模型结构与耗时放大机制
依据 PaddleOCR 官方技术架构，PaddleOCR-VL 并非单一端到端分类网络，而是两阶段串联管线：
1. **阶段 A — 版面检测与阅读顺序排序（PP-DocLayoutV2/V3，静态图/CNN-DETR 类模型）**：将输入整页切分为若干版面区域（标题、正文段落、表格、公式、图表）并排序。
2. **阶段 B — 多模态识别（NaViT 动态分辨率视觉编码器 + ERNIE-4.5-0.3B 自回归语言解码器）**：
   - 每个被切分出来的版面区域独立裁剪后输入 **NaViT 视觉编码器**（受 `minPixels` / `maxPixels` 控制动态 Patch 数量，生成视觉 Token）；
   - 随后进入 **ERNIE-4.5-0.3B 自回归 `generate()`** 逐 Token 解码输出 Markdown / HTML 表格（每生成一个 Token 执行一次全层 Transformer 前向矩阵乘）。

**核心放大逻辑（解释 52.12s vs ~1560s 的 30× 差距）**：
- 复杂整页（`1524 × 1368`）不仅包含更多视觉 Patch，更会被 PP-DocLayout 切分为 **十余至数十个子区域**（尤其密集表格/条款），每个子区域触发一次独立的视觉编码与长序列自回归生成（HTML 表格单表即可达数百至数千 Token）。
- 当动态图算子在 CPU 上实际仅使用 **1 个线程** 时，单次 `generate()` 的数百至数千次串行 `matmul` 无法利用其余 5–7 个空闲核，导致总耗时线性甚至超线性放大至数十分钟。

---

## 二、七大优化路径逐项技术评估与兼容性核查

| # | 优化路径 | 真实可行性 & 官方兼容性 | 预期作用环节 | 风险与前置核验 |
|---|---|---|---|---|
| **1** | **CPU 多线程利用率与算子级 Profiling** | **高可行（零改动、优先执行）** | 定位单线程满载的精确函数/算子 | 使用只读脚本 `scripts/profile_paddle_cpu_bottleneck.sh` + `py-spy`/`perf` 采样，不改服务状态 |
| **2** | **OpenMP / MKL / OneDNN / 亲和性与 cgroup** | **高可行（需实机 A/B 验证）** | `native` 动态图 CPU 矩阵乘并行度 | 核实 `OMP_NUM_THREADS=6`、`MKL_NUM_THREADS=6`、`paddle.set_num_threads(6)`、`FLAGS_use_mkldnn=1` 是否对动态图 `generate()` 真正生效，且内存峰值保持 `< 11 GiB`（避免触发 12 GiB cgroup OOM） |
| **3** | **视觉编码（NaViT）vs 自回归解码（ERNIE-4.5-0.3B）阶段拆解** | **高价值诊断** | 明确瓶颈在 Prefill 还是 Decode | 在隔离测试脚本中对同一图分别计时 `layout_detect` / `vision_encode (prefill)` / `decode (tokens/s)`；在 CPU 无 GPU 环境下，通常长输出表格的 **Decode 阶段** 占主导，而高分辨率单行图的 **Prefill 阶段** 占比更高 |
| **4** | **native 动态图 vs 静态图 / 官方 Serving 后端** | **中-高可行（须对照版本）** | 消除 Python Eager 调度开销与融合算子 | PaddleOCR-VL 官方文档明确支持 `vl_rec_backend` 切换至 `llama-cpp-server`、`fastdeploy-server`、`vllm-server`、`sglang-server`；其中 `vllm`/`sglang` 主打 GPU，纯 CPU 优先评估 **`llama-cpp-server`** 与 **`fastdeploy-server`**（须先核实内网 PaddleX `3.8.0-r1` 离线镜像是否已包含对应后端及 GGUF/静态图资产） |
| **5** | **ONNX Runtime / OpenVINO / C++ / 量化真实兼容性** | **分层兼容（不可一概而论）** | 经典检测/识别 vs VLM 解码器 | **严格区分**：① `PP-OCRv5` 与 `PP-DocLayout` 经典子模型成熟支持 `paddle2onnx` → ONNX Runtime / OpenVINO CPU 加速；② **PaddleOCR-VL-0.9B（NaViT + ERNIE-4.5-0.3B）尚无 PaddleX 一键导出单一 ONNX/OpenVINO 端到端动态图推理的官方开箱方案**，纯 CPU 量化推理的官方推荐路径为 **GGUF + `llama-cpp-server`（Q8_0 / Q4_K_M）**；任何 INT8/INT4 量化必须在保险数字、小数点、金额与现金价值表上做严格精度回归，精度退化即否决 |
| **6** | **输入分辨率、视觉 Token 与输出 Token 关系** | **已由 IntelliDiff V2 立即生效** | 减少区域数量、视觉 Patch 与无用输出 | IntelliDiff V2 通过 **ROI 局部裁剪**（减少区域数与像素数）与 **单侧调用 + L1/L2 持久化缓存** 直接削减服务端总计算量；PaddleX 侧 `useLayoutDetection`、`minPixels`、`maxPixels`、`maxNewTokens` 均为官方确认存在的参数，但须经 `--probe-optional-params` 在 `3.8.0-r1` 实机契约确认后方可按白名单谨慎启用（复杂表格严禁关闭 `useLayoutDetection` 或低估 `maxNewTokens`） |
| **7** | **模型常驻、预热与消除重复初始化** | **高可行（运维低风险）** | 消除冷启动与重复加载 | 核查 `/app/paddleocr-vl` 服务启动后是否常驻内存、首请求是否触发权重懒加载/JIT 算子编译；在服务启动脚本增加 1 次小图预热请求可消除首个业务用户的冷启动毛刺 |

---

## 三、只读诊断与可回滚隔离实验方案（不改动正式服务）

### 阶段 1：只读瓶颈定位（零风险，可在维护窗口直接运行）
在 `10.154.0.54` 上传并执行只读诊断脚本：
```bash
bash /idiff/scripts/profile_paddle_cpu_bottleneck.sh /tmp/paddle_diag.txt
```
重点核查以下 4 项输出（均标记为 **`[待实机确认]`**）：
1. CPU 指令集是否支持 `avx2` / `avx512f` / `avx512_vnni` / `amx_bf16`；
2. 进程 `/proc/<pid>/environ` 中实际生效的 `OMP_NUM_THREADS`、`MKL_NUM_THREADS`、`FLAGS_use_mkldnn` 与 `paddle.get_num_threads()`；
3. `/proc/<pid>/maps` 是否实际加载了 `libgomp` / `libiomp5` / `libdnnl`（若缺失 `libdnnl` 或 `is_compiled_with_mkldnn=False`，将直接解释单核慢速根因）；
4. 触发 1 次复杂推理期间执行 `ps -L -p <PID> -o pid,tid,psr,pcpu,stat,comm --sort=-pcpu` 与 `py-spy record`，确认满载单线程位于 Paddle C++ 算子还是 Python 循环。

### 阶段 2：隔离端口动态图线程参数 A/B 实验（完全可回滚）
**严禁修改正在监听 `127.0.0.1:8080` 的正式服务！** 在非业务高峰时段，在测试进程或隔离副本（如独立临时端口 `127.0.0.1:18080`，须先确认主机剩余内存充足或临时暂停测试服务以免超出 12 GiB 内存上限）依次对比：
- **实验 T0（当前基线）**：保持原环境变量不变，记录 `512×256` 与 `1524×1368` 耗时、线程 CPU% 与峰值 RSS。
- **实验 T1（动态图多线程对齐物理核）**：显式设置 `OMP_NUM_THREADS=6`、`MKL_NUM_THREADS=6`、`OPENBLAS_NUM_THREADS=6`、`FLAGS_use_mkldnn=1`，并在 Python 入口验证 `paddle.set_num_threads(6)`，复测同一样本耗时、多核 CPU 利用率与 cgroup 内存峰值（红线：峰值必须 `< 11 GiB`、`failcnt=0`）。
- **实验 T2（区域裁剪 vs 整页，由 IntelliDiff V2 驱动）**：使用 `verify_document_ai_intranet.py --pdf ... --roi-bbox ... --dpi-sweep 150,180,200` 量化真实模型上 ROI 相对整页的实际耗时比与字段完整性。

### 阶段 3：候选替代推理后端可行性立项（仅在阶段 1–2 仍不满足业务 SLA 时启动）
1. **第一候选（推荐优先评估）**：在离线测试机评估 PaddleOCR-VL 官方支持的 **`vl_rec_backend="llama-cpp-server"`（GGUF Q8_0 / FP16）**，对比原生动态图在 `10.154.0.54` 8C16G 纯 CPU 上的吞吐、内存峰值及保险金额/小数点/表格精确率。
2. **第二候选**：评估 **`fastdeploy-server`**（离线 wheel/二进制包与麒麟 V10 `glibc` 版本兼容性须先实机核查）。
3. **业务路由分工（立即可落地）**：将 **PP-OCRv5 轻量档位** 与 IntelliDiff V2 ROI 裁剪作为常规扫描/CMap/低置信度 OCR 的主力辅助引擎，仅将 **PaddleOCR-VL-1.8** 严格限定于异步复杂表格/多栏核验，从架构层面避开单核 VL 长时间阻塞。
