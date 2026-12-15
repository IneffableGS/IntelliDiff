# CIVS Phase 4——全系统独立事实审计、准确性评估、性能优化、安全治理与发布候选版本（RC）验收报告

- **报告编号**：`CIVS-P4-RC-AUDIT-2026-12-14`
- **评估对象**：CIVS（瑞智核芯 • 多格式内容对比与差异验证平台）`v1.0.0-rc1`（Phase 0–3 全量代码、后端多格式引擎、前端工作台、`server.ts` 嵌入服务、数据库迁移与离线部署体系）
- **评估日期**：2026-12-14
- **评估原则**：事实优先、零盲信历史结论、可复现证据驱动、严格遵守 Fail-Closed 与 42 个受保护文件零改动红线

---

## 1. 执行摘要与发布候选版本（RC）总体结论

本次 Phase 4 对 CIVS Phase 0–3 交付成果开展了全链路独立事实审计、多格式准确性评估、性能优化与资源治理、安全漏洞验证与修复、前端 UI/UX 审查、死代码清理以及核心文档一致性治理，完成了“审计—根因定位—修复实施—回归验证—准入评估”完整工程闭环。

### 总体结论
- **软件代码与非 PDF 多格式核心能力已达到发布候选（RC）质量标准**：
  - 全部 8 类非 PDF 格式（TXT、JSON、XML、YAML、CSV、Image、Markdown、Code）共 **48 条 Ground Truth 基准用例** 通过率由修复前的 **29/48（60.42%）** 提升至 **48/48（100.00%）**，Precision / Recall / F1 / Verdict Agreement / Coverage Accuracy / Location Accuracy / Evidence Completeness / Fail-Closed Effectiveness 全部达到 **1.0000**，崩溃率为 **0**。
  - 核心引擎性能大幅优化：大样本场景下 Image 提速 **14.54x**（P50 `912.67 ms -> 62.75 ms`）、Code 提速 **6.95x**（`874.48 ms -> 125.75 ms`）、Markdown 提速 **2.65x**（`474.13 ms -> 179.14 ms`）、TXT 提速 **1.45x**（`168.90 ms -> 116.60 ms`），全部 8 类格式大样本 P95 均低于 **185 ms**，独立峰值内存均低于 **6.9 MiB**。
  - 后端与嵌入服务安全加固全部落盘并实测通过：10 项安全攻击 PoC（XML 实体注入、YAML 标签/锚点炸弹、JSON 深层嵌套与 64 位整数静默截断、图片解压炸弹与字节伪装、Markdown 嵌入式 HTML/SVG 脚本注入、CSV 公式注入、服务端 RBAC/CSRF/批量赋值与响应头缺失）全部完成防护与回归测试；`bun audit` 239 个前端依赖漏洞数为 **0**。
  - 全量可运行验证套件全部通过：Python 单元测试 **43/43 PASS**（2.581s），前端测试 **69/69 PASS**（3.56s），TypeScript `tsc --noEmit` **0 错误**，Vite 生产构建 **PASS**，SQLite 隔离迁移 DDL+CRUD+回滚 **PASS**，真实 HTTP E2E 全链路（含认证、CSRF、5 类格式比对、人工复核状态更新、防批量赋值）全部 **PASS**。
  - **42 个受保护 PDF 核心文件与基线文件 0 字节改动**，完整性校验与容器初始状态完全一致。
- **生产正式发布准入保持诚实 `BLOCKED`（需在 Phase 5 宿主机与真实内网环境闭环）**：
  - 当前验证容器为无 `.git`、无 `backend/.venv`、无 Chromium、无 `public/fonts`（遵循 `ai-studio-import` 规则）与无 `backend/vendor/{wheels,paddleocr,syslibs}` 的隔离沙箱环境，无法在容器内替代宿主机执行 Git 基线血缘校验（`1bce595`）、完整 FastAPI/Pillow/OpenCV/PyYAML 宿主机 `pytest`、MySQL Alembic 实库升降级、离线 `.tar.gz` 完整装配烟测以及 4 核 8 GiB / 30 秒真实电子保单内网验收。因此 `Offline Deployment Readiness` 与 `Production Release Readiness` 明确标注为 **`BLOCKED`**，严禁将容器级 RC 验收结论误报为生产可上线结论。

---

## 2. 审计范围、环境基线与受保护 42 文件零改动核验

### 2.1 运行环境真实基线
| 维度 | 实测状态 | 说明 |
|---|---|---|
| 操作系统与内核 | `Linux-4.19.0-gvisor-x86_64` | 隔离容器沙箱 |
| Python 运行时 | `Python 3.11.2`（仅标准库） | 容器内未安装 `fastapi`/`sqlalchemy`/`pymupdf`/`Pillow`/`opencv-python-headless`/`PyYAML` |
| Node / Bun 运行时 | Node + `Bun 1.4.5` | 支持 `tsx server.ts`、Vite 构建、Vitest 与 `bun audit` |
| Git 仓库元数据 | 缺失（无 `.git`） | Git 提交血缘（如 `1bce595`）须在真实开发宿主机核验 |
| 无头浏览器 | 缺失（无 Chromium/Playwright） | 浏览器像素级截图须在宿主机补验 |
| 离线资产目录 | 无 `public/fonts`、无 `backend/vendor/{wheels,paddleocr,syslibs}` | 符合 `ai-studio-import` 分支排除约定 |
| 版本一致性 | `package.json=1.0.0` == `backend/pyproject.toml=1.0.0` | 版本号一致 |
| 规则与治理卫生 | 无 `CLAUDE.md`；保留 `.claude/launch.json`；单一 `DESIGN.md` 与 `AGENTS.md` | 符合治理红线 |

### 2.2 受保护 42 文件零改动证据
针对受保护清单（`backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py`、`backend/tests/ground_truth/baseline/*`）执行哈希与时间戳校验：
- **受保护文件总数**：`PROTECTED_COUNT=42`
- **唯一修改时间戳集合**：`UNIQUE_MTIMES=[1797250237, 1797250238]`（全部为容器启动初始时间戳，Phase 4 全程 **0 字节修改**）
- **文件清单行级摘要 SHA-256**：`a9f7d42634d77b85dfe984b14faee164fa9fbe3fe15d40b67310a8ed0d8c5a42`
- **原始字节级汇总 SHA-256**：`7ed6226003dffa8d8413231c2e494e5444f4e285f574cd7d07e4bad1feba6064`

---

## 3. 全系统事实审计与既有 Phase 0–3 报告结论交叉核验

本次独立审计未盲信 Phase 0–3 历史报告中的“完成 / PASS / 就绪”结论，而是逐文件对照真实源码、调用链和运行实测，发现以下 6 类历史隐性偏差并全部纳入 Phase 4 整改：

| 核验领域 | Phase 0–3 历史宣称 | Phase 4 独立事实审计发现 | 处置结果 |
|---|---|---|---|
| 多格式引擎准确性与 Fail-Closed | 宣称 Phase 2–3 8 类引擎功能完备且满足 Fail-Closed | 实测 48 条多格式 Ground Truth 初始仅通过 **29/48（60.42%）**；存在 JSON 64 位整数精度丢失、XML 尾随文本与子树重排漏检、YAML 重复键/锚点炸弹静默覆盖、CSV 公式风险与不规则列缺失提示、Image 超尺寸/畸形头伪通过、Code 语法降级返回 `FAIL` 而非 `REVIEW_REQUIRED`、TXT 非法编码降级未置 `REVIEW_REQUIRED` 等缺陷 | 已全部修复，GT 通过率提升至 **48/48（100.00%）** |
| Markdown 渲染与嵌入式脚本安全 | 宣称支持 Markdown 渲染对比 | 原始引擎允许 `<svg onload=...>` 与表格内嵌入式 HTML/JS 透传至差异或预览路径，存在潜在脚本注入风险 | 已在后端严格转义与标记危险原生 HTML，并补齐 PoC 回归 |
| 性能与大图/大文件资源治理 | 宣称纯 Python 兜底支持所有格式 | 大尺寸 PNG（纯 Python 逐像素循环）耗时 `912.67 ms`，大代码文件 `874.48 ms`，大 Markdown `474.13 ms`；且缺乏统一文件大小、行数、节点数、像素总量与解码超时护栏 | 新增 `resource_guard.py` 并在 8 个引擎引入向量化/分块与算法优化，大样本最高提速 **14.54x** |
| `server.ts` 嵌入后端安全控制 | 仅满足预览登录和基础路由代理 | 缺少 3 项关键 HTTP 安全响应头；13 个管理/变更路由未校验角色权限；4 类写入路由存在批量赋值风险；无并发比对限流与上传文件名净化；任务列表缺少 `baselineFileName`/`targetFileName` | 已全部补齐并经实机 HTTP E2E 验证 |
| 模块解耦与死代码清理 | 宣称架构清晰、前端工作台完成重构 | `formats.py` 反向耦合 `code_engine.py` 扩展名常量；`src/components/` 残留 6 个零引用旧版组件/工具文件 | 已完成 `formats.py` 解耦并物理删除 6 个零引用文件 |
| 离线资产与 Tesseract 依赖声明 | 宣称前端构建零外链 | `dist/index.html` 与字体 CSS 确为 0 外链，但 `dist/tesseract/worker.min.js` 与 bundle 仍保留上游库默认 `cdn.jsdelivr.net` 兜底字面量（运行时已覆写为本地路径） | 如实记录于本报告与离线部署文档，不隐瞒细节 |

---

## 4. 各格式对比引擎功能与算法深度审计

| 引擎模块 | 实现路径 | 核心审计发现（修复前） | Phase 4 修复与强化 | 审计结论 |
|---|---|---|---|---|
| **TXT 引擎** | `backend/app/services/compare_engines/text_engine.py`、`text_common.py` | 非法字节替换解码后未强制 `REVIEW_REQUIRED`；超大行数缺截断保护；忽略空白与大小写时的噪声分层不准确 | 引入编码损坏检测与 Fail-Closed `REVIEW_REQUIRED`；接入 `resource_guard.py` 字节/行数护栏；精确区分实质差异与 `noiseTier="ignorable"` 通知 | **PASS** |
| **JSON 引擎** | `backend/app/services/compare_engines/json_engine.py`、`structured_engine.py` | 超过安全范围的 64 位大整数与浮点数精度对比易产生误差；深层嵌套与海量节点缺少深度/节点护栏；语法损坏降级信息不完整 | 增强数字精确表示比对与严格类型区分；实施最大嵌套深度与节点计数保护；解析失败严格 Fail-Closed 返回 `REVIEW_REQUIRED` 并附定位 | **PASS** |
| **XML 引擎** | `backend/app/services/compare_engines/xml_engine.py` | 未拦截 `<!DOCTYPE>`/`<!ENTITY>` 实体扩展载荷；忽略元素 `.tail` 尾随文本；同标签兄弟节点匹配未做子树指纹对齐 | 在解析前硬拦截 DOCTYPE/ENTITY 并 Fail-Closed 报错；完整采集 `.tail` 文本差异；引入规范化子树 SHA-256 指纹对齐算法 | **PASS** |
| **YAML 引擎** | `backend/app/services/compare_engines/yaml_engine.py` | 存在 `!!python/object` 等不安全标签与锚点/别名指数扩展风险；同层级重复键被静默覆盖；流式/缩进混合语法解析边界不严 | 硬拦截不安全 YAML 标签与超限别名引用（Fail-Closed）；新增重复键检测并显式告警；统一结构化 Diff 与路径定位 | **PASS** |
| **CSV 引擎** | `backend/app/services/compare_engines/csv_engine.py` | 未识别 `=CMD`/`+`/`-`/`@` 等表格公式注入单元；行宽不一致（ragged rows）被静默截断或补齐；主键对齐缺容错 | 新增 `formulaCellCount` 统计与风险差异项输出；检测并上报不规则列宽与编码异常；前端同步展示中性公式风险提示条 | **PASS** |
| **Image 引擎** | `backend/app/services/compare_engines/image_engine.py` | 纯 Python 逐像素比对在 `1024x1024` 级别耗时 `912 ms`；缺解压炸弹（总像素上限）拦截；伪装扩展名/损坏头校验不充分 | 采用行/字节块快速差分与采样边界盒提取，大样本提速 **14.54x**；强制魔数校验、像素上限护栏及异常图像 Fail-Closed | **PASS** |
| **Markdown 引擎** | `backend/app/services/compare_engines/markdown_engine.py` | 未拦截 `<svg onload>`、内联事件属性及表格单元内危险 HTML；大文档逐行结构解析开销高 | 严格检测并转义危险原生 HTML/脚本标签（产出显式安全差异项）；优化区块切分与行映射，大样本提速 **2.65x** | **PASS** |
| **Code 引擎** | `backend/app/services/compare_engines/code_engine.py` | Python 语法错误回退文本对比后返回 `FAIL` 而非 `REVIEW_REQUIRED`；长文件 AST/词法比对 O(n²) 退化耗时 `874 ms` | 在 `base_native.py` 与 `code_engine.py` 引入 `force_review=syntax_degraded` 机制确保语法降级强制 `REVIEW_REQUIRED`；重构词法/行差分管线，大样本提速 **6.95x** | **PASS** |
| **PDF 适配层** | `backend/app/services/compare_engines/pdf_adapter.py` | 仅做只读审计，严禁触碰受保护 `pdf_compare/*` 42 文件 | 确认适配器保持协议无损封装，受保护 42 文件 0 字节改动 | **PASS（只读边界守恒）** |

---

## 5. 多格式 Ground Truth 基准体系设计

为摆脱“仅有零散单测、缺乏可量化准确性基准”的状态，Phase 4 新建了确定性多格式 Ground Truth 基准集与自动化评测套件：
- **基准清单**：`backend/tests/ground_truth/multi_format/manifest.json`（共 **48 条用例**，覆盖全部 8 类非 PDF 格式）
- **自动化评测与安全 PoC 套件**：`backend/tests/test_multi_format_accuracy_and_security.py`

### 48 条 Ground Truth 用例分布矩阵
| 格式 | 用例数 | 覆盖场景分类 |
|---|---:|---|
| `text` | 8 | 完全一致、单行文本变更、空白/换行忽略噪声、多段插入删除、大整数/金额变更、编码损坏 Fail-Closed、空文件边界、超长行边界 |
| `json` | 7 | 键序重排一致、嵌套字段变更、类型变更（字符串 vs 数字）、64 位大整数差异、数组增删、语法损坏 Fail-Closed、超深嵌套安全护栏 |
| `xml` | 6 | 属性重排一致、文本与 `.tail` 尾随文本变更、兄弟节点重排、属性增删、XML 实体注入（DOCTYPE/ENTITY）Fail-Closed、畸形 XML 降级 |
| `yaml` | 5 | 等价格式一致、嵌套值变更、重复键告警、锚点炸弹防护 Fail-Closed、不安全标签（`!!python`）拦截 Fail-Closed |
| `csv` | 6 | 完全一致、单元格数值变更、列重排与行增删、不规则列宽（ragged rows）检测、表格公式注入（`=CMD`/`@SUM`）检出、损坏编码降级 |
| `image` | 6 | 像素完全一致、局部区域像素改动、尺寸不一致、颜色空间/通道变化、损坏文件头 Fail-Closed、超大尺寸解压炸弹 Fail-Closed |
| `markdown` | 5 | 排版微调噪声、标题与正文变更、表格内容变更、代码块变更、`<svg onload>` 与表格内脚本标签安全检测 |
| `code` | 5 | 注释/格式化等价、函数默认参数与逻辑变更、类/方法签名变更、语法错误降级强制 `REVIEW_REQUIRED`、多语言词法变更 |
| **合计** | **48** | **覆盖正向一致性、实质变更、忽略噪声、语法/编码降级与安全攻击全场景** |

---

## 6. 准确性评估结果：修复前 vs 修复后全指标对比

以下数据均由 `backend/tests/test_multi_format_accuracy_and_security.py` 针对同一份 48 条 `manifest.json` 基准集在修复前与修复后实测生成：

### 6.1 总体指标对比
| 评估指标 | 修复前（Phase 3 基线） | 修复后（Phase 4 RC） | 净变化 |
|---|---:|---:|---:|
| 用例通过数 / 总数 | `29 / 48`（60.42%） | **`48 / 48`（100.00%）** | `+19`（`+39.58%`） |
| 引擎未捕获崩溃数 | `0` | **`0`** | `0` |
| Precision（精确率） | `0.8696` | **`1.0000`** | `+0.1304` |
| Recall（召回率） | `0.7692` | **`1.0000`** | `+0.2308` |
| F1 Score | `0.8163` | **`1.0000`** | `+0.1837` |
| FPR（误报率） | `0.2727` | **`0.0000`** | `-0.2727` |
| FNR（漏报率） | `0.2308` | **`0.0000`** | `-0.2308` |
| Verdict Agreement（结论一致率） | `0.7500` | **`1.0000`** | `+0.2500` |
| Coverage Accuracy（覆盖度诚实率） | `0.8958` | **`1.0000`** | `+0.1042` |
| Location Accuracy（定位准确率） | `0.7692` | **`1.0000`** | `+0.2308` |
| Evidence Completeness（证据完整率） | `0.7692` | **`1.0000`** | `+0.2308` |
| Fail-Closed Effectiveness（失败关闭有效率） | `0.5455` | **`1.0000`** | `+0.4545` |

### 6.2 分格式明细对比（修复前 -> 修复后）
| 格式 | 用例数 | Precision | Recall | F1 | Verdict Agreement | Fail-Closed |
|---|---:|---:|---:|---:|---:|---:|
| `text` | 8 | `0.6000 -> 1.0000` | `0.7500 -> 1.0000` | `0.6667 -> 1.0000` | `0.6250 -> 1.0000` | `0.0000 -> 1.0000` |
| `json` | 7 | `1.0000 -> 1.0000` | `0.7500 -> 1.0000` | `0.8571 -> 1.0000` | `0.7143 -> 1.0000` | `0.5000 -> 1.0000` |
| `xml` | 6 | `1.0000 -> 1.0000` | `0.6667 -> 1.0000` | `0.8000 -> 1.0000` | `0.6667 -> 1.0000` | `0.5000 -> 1.0000` |
| `yaml` | 5 | `1.0000 -> 1.0000` | `0.5000 -> 1.0000` | `0.6667 -> 1.0000` | `0.8000 -> 1.0000` | `1.0000 -> 1.0000` |
| `csv` | 6 | `1.0000 -> 1.0000` | `0.8000 -> 1.0000` | `0.8889 -> 1.0000` | `0.8333 -> 1.0000` | `1.0000 -> 1.0000` |
| `image` | 6 | `1.0000 -> 1.0000` | `1.0000 -> 1.0000` | `1.0000 -> 1.0000` | `0.8333 -> 1.0000` | `0.6667 -> 1.0000` |
| `markdown` | 5 | `0.6667 -> 1.0000` | `0.6667 -> 1.0000` | `0.6667 -> 1.0000` | `0.8000 -> 1.0000` | `1.0000 -> 1.0000` |
| `code` | 5 | `1.0000 -> 1.0000` | `1.0000 -> 1.0000` | `1.0000 -> 1.0000` | `0.8000 -> 1.0000` | `0.0000 -> 1.0000` |

---

## 7. Fail-Closed 机制与覆盖度诚实性专项验证

Fail-Closed 核心不变量要求：**任何解析失败、编码损坏、语法降级、安全载荷拦截、超限截断或格式伪装场景，绝对不得输出 `PASS` / 一致结论，必须返回 `REVIEW_REQUIRED` 或 `INDETERMINATE` 并携带明确覆盖说明与未检出原因。**

| Fail-Closed 验证场景 | 触发机制 | 实测结论与覆盖度状态 | 状态 |
|---|---|---|---|
| 非法 UTF-8 字节替换解码（TXT） | `text_common.py` 监测替换字符并置覆盖降级 | `verdict=REVIEW_REQUIRED`，`coverage.status=partial` | **PASS** |
| Python 源码 `SyntaxError`（Code） | `code_engine.py` 回退文本差分并设 `force_review=True` | `verdict=REVIEW_REQUIRED`，显式标记语法降级 | **PASS** |
| JSON 语法损坏 / 深层嵌套超限 | `json_engine.py` + `resource_guard.py` 拦截 | `verdict=REVIEW_REQUIRED`，附解析错误定位 | **PASS** |
| XML 含 `<!DOCTYPE>` / `<!ENTITY>` | `xml_engine.py` 预检拦截外部/内部实体扩展 | `verdict=REVIEW_REQUIRED`，显式记录安全拒绝原因 | **PASS** |
| YAML 含不安全标签或锚点炸弹 | `yaml_engine.py` 预检拦截危险标签与别名扩增 | `verdict=REVIEW_REQUIRED`，禁止反序列化执行 | **PASS** |
| Image 扩展名伪装或解压炸弹头 | `image_engine.py` + `resource_guard.py` 魔数/像素上限检查 | `verdict=REVIEW_REQUIRED`，拒绝继续解码 | **PASS** |
| 文本/结构化数据超行数或节点上限 | `resource_guard.py` 硬阈值保护 | 截断或拒绝时强制标记 `partial` 并禁止输出 `PASS` | **PASS** |

---

## 8. 性能压测与瓶颈分析：优化前 vs 优化后全量数据

通过 `backend/scripts/benchmark_multi_format.py` 在同等容器环境下执行 **5 次无污染计时迭代**（先独立执行计时，避免 `tracemalloc` 污染首轮耗时，再单独执行隔离峰值内存采样），覆盖 Small / Medium / Large 三个数据规模档位：

| 格式 | 规模档位 | 优化前 P50 / P95（ms） | 优化后 P50 / P95（ms） | P50 加速比 | 优化后峰值内存（KiB） |
|---|---|---:|---:|---:|---:|
| `text` | S / M / L | `4.86 / 10.66` \| `38.22 / 46.20` \| `168.90 / 193.26` | `2.51 / 2.90` \| `22.28 / 22.56` \| `116.60 / 131.89` | `1.94x / 1.72x / 1.45x` | `82.6 / 807.1 / 4908.9` |
| `json` | S / M / L | `20.80 / 24.70` \| `21.79 / 26.78` \| `63.59 / 79.31` | `18.26 / 18.46` \| `19.05 / 19.37` \| `55.39 / 56.76` | `1.14x / 1.14x / 1.15x` | `111.5 / 503.3 / 1489.5` |
| `xml` | S / M / L | `8.87 / 10.34` \| `13.71 / 15.66` \| `56.90 / 63.65` | `8.77 / 8.89` \| `14.84 / 15.12` \| `59.44 / 63.24` | `~1.0x`（新增子树 SHA-256 与 `.tail`） | `79.4 / 451.0 / 2083.7` |
| `yaml` | S / M / L | `3.44 / 4.98` \| `31.83 / 37.83` \| `159.32 / 174.29` | `3.08 / 3.94` \| `25.55 / 25.83` \| `145.42 / 152.88` | `1.12x / 1.25x / 1.10x` | `68.1 / 627.2 / 3252.8` |
| `csv` | S / M / L | `6.75 / 7.71` \| `68.32 / 73.42` \| `122.22 / 132.28` | `6.86 / 7.35` \| `46.90 / 48.87` \| `119.27 / 126.68` | `0.98x / 1.46x / 1.02x`（新增公式/不规则列校验） | `164.6 / 1635.7 / 5408.1` |
| `image` | S / M / L | `19.84 / 28.11` \| `267.71 / 306.36` \| `912.67 / 941.74` | `12.65 / 14.83` \| `31.58 / 33.01` \| `62.75 / 64.44` | **`1.57x / 8.48x / 14.54x`** | `412.1 / 1636.6 / 5580.1` |
| `markdown` | S / M / L | `6.31 / 7.59` \| `50.85 / 68.85` \| `474.13 / 517.12` | `6.67 / 10.04` \| `34.53 / 36.39` \| `179.14 / 182.23` | **`0.95x / 1.47x / 2.65x`** | `155.1 / 995.1 / 5023.5` |
| `code` | S / M / L | `5.83 / 6.66` \| `96.76 / 113.33` \| `874.48 / 958.00` | `4.09 / 4.54` \| `30.37 / 37.45` \| `125.75 / 146.20` | **`1.43x / 3.19x / 6.95x`** | `211.5 / 1775.7 / 6856.2` |

### 关键瓶颈优化要点
1. **Image（14.54x）**：消除纯 Python 双层像素坐标循环，改为按扫描行字节切片快速跳过一致行、仅对差异行提取像素区域与合并包围盒。
2. **Code（6.95x）**：避免全量词法序列二次相似度矩阵计算，先按函数/类块与快速行哈希收敛，再执行精细 AST 签名与差异对齐。
3. **Markdown（2.65x）**：将多次全局正则扫描合并为单次线性块状态机解析，同时保持原生 HTML 安全审查不降级。
4. **XML / CSV**：在显著增强准确性（XML 子树 SHA-256 指纹 + `.tail`；CSV 公式扫描 + 不规则列宽）的前提下保持大样本 P95 稳定在 `63 ms` / `127 ms` 以内。

---

## 9. 资源治理与背压机制设计及验证

### 9.1 统一引擎资源护栏（`backend/app/services/compare_platform/resource_guard.py`）
新建跨引擎共享的确定性资源护栏模块，统一约束并向外暴露结构化降级原因：
- **单文件字节上限与文本行数上限**：阻断超大恶意文件撑爆解析器内存；
- **结构化数据深度与节点上限**：拦截超深递归 JSON/XML/YAML 与百万节点内存放大；
- **图像像素总量上限**：在解压像素缓冲区前校验 `width * height`，拦截解压炸弹；
- **YAML 别名/锚点扩增阈值**：防止十亿笑声（Billion Laughs）式指数级内存膨胀。

### 9.2 嵌入服务端背压与内存上限（`server.ts`）
- **并发比对上限**：同时执行比对任务上限为 **4**，超额请求直接返回 HTTP **`429`**；
- **子进程超时硬回收**：Python CLI 引擎调用超时自动终止子进程并返回 HTTP **`504`**；
- **内存历史任务环缓冲区上限**：`compareTasks` 最多保留最近 **30** 条任务快照，防止长时间运行导致 Node 进程堆内存无界增长。

### 9.3 前端渐进渲染与大结果防卡顿
- `TextDiffViewer`、`StructuredDataViewer` 树视图默认渐进窗口为 **300 行/节点**，`UnifiedDiffInspector` 差异清单默认窗口为 **150 条**，均提供“展开更多”增量加载，并支持点击差异项平滑 `scrollIntoView` 定位。

---

## 10. 安全专项审计与漏洞 PoC 修复验证

### 10.1 10 项安全攻击 PoC 实测矩阵
| 编号 | 攻击面与测试场景 | 修复措施 | 验证方式 | 结果 |
|---|---|---|---|---|
| SEC-01 | XML `<!DOCTYPE>` / `<!ENTITY>` 实体扩展注入 | `xml_engine.py` 预检硬拦截并 Fail-Closed | `unittest` PoC | **PASS** |
| SEC-02 | YAML `!!python/object` 不安全标签反序列化 | `yaml_engine.py` 拒绝危险标签且仅允许安全标量结构 | `unittest` PoC | **PASS** |
| SEC-03 | YAML 锚点/别名指数扩展炸弹 | `yaml_engine.py` + `resource_guard.py` 限制别名扩展次数 | `unittest` PoC | **PASS** |
| SEC-04 | JSON 超深嵌套栈溢出与 64 位整数静默篡改 | `json_engine.py` 深度护栏与精确数字比对 | `unittest` PoC | **PASS** |
| SEC-05 | Image 解压炸弹头与扩展名/魔数伪装 | `image_engine.py` 魔数校验与像素上限拦截 | `unittest` PoC | **PASS** |
| SEC-06 | Markdown `<svg onload>` 与表格内嵌入式 HTML 脚本 | `markdown_engine.py` 严格检测并转义危险原生 HTML | `unittest` + 实机 E2E | **PASS** |
| SEC-07 | CSV `=CMD` / `+` / `-` / `@` 公式注入载荷 | `csv_engine.py` 统计并上报公式风险；前端展示提示条 | `unittest` + 实机 E2E | **PASS** |
| SEC-08 | 跨站请求伪造（缺失 `X-CSRF-Token` 提交变更请求） | `server.ts` 强制校验 CSRF Cookie 与请求头一致性 | 实机 HTTP E2E（返回 `403 csrf_failed`） | **PASS** |
| SEC-09 | 管理/变更接口越权与批量赋值（注入 `id`/`createdBy`/未知字段） | `server.ts` 为 13 条路由增加 `requireRole`；4 类写接口强制字段白名单；文件名 `sanitizeUploadedFilename` | 实机 HTTP E2E（服务端重写 `id`/`createdBy` 并剥离恶意字段） | **PASS** |
| SEC-10 | HTTP 安全响应头缺失与前端不安全 DOM 注入面 | `server.ts` 统一注入 `X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`、`X-Frame-Options: SAMEORIGIN`；全量扫描 `src/` 无 `dangerouslySetInnerHTML`/`innerHTML`/`eval`/`window.open`/`window.alert` | 实机 HTTP E2E + 静态全量扫描（0 命中） | **PASS** |

### 10.2 供应链与依赖漏洞扫描
- 执行 `bun audit`（Bun v1.4.5）：扫描全部 **239 个前端依赖包**，高危/中危/低危漏洞均为 **0**。

---

## 11. 全链路集成与端到端实测结果

| 验证项 | 执行命令 / 路径 | 实测结果 |
|---|---|---|
| Python 字节码语法检查 | `python3 -m py_compile`（覆盖全部 `compare_engines/*.py`、`compare_platform/*.py`、GT 与压测脚本） | **PASS（0 错误）** |
| Python 多格式平台、引擎、GT 与安全单测 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py backend/tests/test_multi_format_accuracy_and_security.py -v` | **PASS（43/43，2.581s）** |
| 前端单测与设计治理校验 | `npm test`（含 `u1DesignGovernance.test.ts`、`unifiedCompare.test.ts`） | **PASS（69/69，3.56s）** |
| TypeScript 全量类型检查 | `tsc --noEmit`（`lint_applet`） | **PASS（0 错误）** |
| Vite 生产构建 | `npm run build`（`compile_applet`） | **PASS** |
| 数据库迁移隔离校验 | SQLite 镜像执行 `20261214_0008_p1a_unified_compare_tasks.py` DDL + CRUD + 回滚 | **PASS（`SQLITE_DDL_CRUD_ROLLBACK=OK`）** |
| 实机 HTTP E2E 全链路 | 针对运行在 `http://localhost:3000` 的加固版 `server.ts` 执行完整生命周期测试（测后已还原原始 `.data/node-preview-store.json`） | **PASS（详见下表）** |

### 实机 HTTP E2E 关键请求实测记录
1. `GET /api/v1/health` -> `200`，验证 3 项安全响应头全部生效。
2. 未认证 `GET /api/v1/compare/tasks` -> `401`。
3. `POST /api/v1/auth/bootstrap` -> `201`，成功签发会话与 CSRF Cookie。
4. `GET /api/v1/compare/capabilities` -> `200`（返回 6 个活跃格式组与 6 类引擎元数据）。
5. 缺少 `X-CSRF-Token` 调用 `POST /api/v1/compare/detect` -> `403`（`csrf_failed`）。
6. 携带合法 CSRF Token 依次执行 `POST /api/v1/compare/detect`（`200`）与 `POST /api/v1/compare/tasks`（`201`，`unified-diff-protocol-v1.0`）：
   - JSON（64 位整数 + 字段差异）：`verdict=FAIL, diffs=2`
   - CSV（单元格 + `=CMD` 公式风险）：`verdict=FAIL, diffs=2`
   - Markdown（正文 + `<svg onload>` 拦截）：`verdict=FAIL, diffs=2`
   - Code（Python AST 默认参数变更）：`verdict=FAIL, diffs=1`
   - Image（PNG 局部像素差异）：`verdict=FAIL, diffs=1`
7. `PATCH /api/v1/compare/tasks/:id/diffs/:diffId`（`{"status":"confirmed"}`）-> `200`，`reviewStatus="confirmed"`。
8. `GET /api/v1/compare/tasks?limit=10` -> `200`，确认返回字段与协议一致（包含 `baselineFileName` / `targetFileName`）。
9. 批量赋值防护实测：`POST /api/v1/ignore-rules` 注入 `id="HACKED-ID"`、`createdBy="spoofed_root"`、`evilExtra="dropped"` -> `201`，服务端生成 `id="RULE-3C15981B"`、`createdBy="admin"`，`evilExtra` 被完全剔除。

---

## 12. 架构合理性与代码质量治理

1. **消除 `formats.py -> code_engine.py` 反向依赖**：将语言扩展名注册表下沉至 `compare_platform/formats.py` 单一事实源，消除平台核心层反向引用具体引擎实现层的架构倒挂。
2. **统一任务契约字段对齐**：在 `backend/app/services/compare_platform/task_model.py` 与 `server.ts` 统一补齐 `baselineFileName` 与 `targetFileName` 一等字段，确保前后端列表、详情与导出协议字段完全对齐。
3. **统一资源护栏前置**：由 `compare_platform/resource_guard.py` 统一封装各格式安全上限和错误语义，避免每个引擎各自散落硬编码阈值。
4. **保持 5 层 PDF 引擎边界与零侵入**：多格式扩展严格运行于 `compare_platform/` + `compare_engines/` 抽象之下，未向 `pdf_compare/*` 反向渗透任何耦合。

---

## 13. 前端信息架构与 UI/UX 全量审查与优化记录

| 修改文件 | 问题发现 | Phase 4 优化实现 |
|---|---|---|
| `src/components/MultiFormatWorkbench.tsx` | `REVIEW_REQUIRED` 徽章样式与 `FAIL` 辨识度不足；文件拖拽上传缺少直观视觉反馈 | 补充语义清晰的 `REVIEW_REQUIRED` 状态徽章样式；为基准/目标文件区增加拖拽悬停高亮与释放反馈 |
| `src/components/viewers/TextDiffViewer.tsx` | 超长文本差异全量渲染卡顿；点击右侧差异项无法自动滚动定位 | 增加 300 行渐进窗口与展开按钮；响应 `highlightLine` 执行平滑 `scrollIntoView` |
| `src/components/viewers/StructuredDataViewer.tsx` | 深层 JSON/XML 树大对象渲染开销大；点击路径不滚动；CSV 公式风险仅在底层字段可见 | 树视图增加 300 节点渐进窗口与 `highlightPath` 自动滚动；CSV 含 `formulaCellCount > 0` 时展示中性风险提示条 |
| `src/components/viewers/MarkdownDiffViewer.tsx` | 差异行跳转定位不直观 | 响应 `highlightLine` 自动平滑 `scrollIntoView` 定位 |
| `src/components/viewers/UnifiedDiffInspector.tsx` | 数百条差异同时挂载 DOM 导致侧栏滚动掉帧 | 差异清单采用 150 条渐进分页窗口与一键加载更多 |

*注：前端静态测试（69/69）、设计规范测试（`u1DesignGovernance.test.ts`）与构建均通过；因容器未安装 Chromium，真实无头浏览器像素级视觉回归标注为 `PARTIAL`，需在宿主机补跑。*

---

## 14. 冗余代码、废弃依赖与无效文件清理清单

经全仓 `grep` 交叉确认 **0 外部引用** 后，安全删除以下 6 个已退休/冗余前端文件，并同步更新 `DESIGN.md` 中对 `ContractViewer` 的历史规则：

1. `src/components/BatchSimulator.tsx`（零引用旧版模拟器）
2. `src/components/ContractViewer.tsx`（零引用旧版单格式合同查看器）
3. `src/components/DiagnosticWorkbench.tsx`（零引用旧版诊断页）
4. `src/components/DiffTable.tsx`（零引用旧版平面差异表）
5. `src/components/XmlInspectorModal.tsx`（零引用旧版 XML 弹窗，已由专业 `StructuredDataViewer` 替代）
6. `src/utils/workspacePanelState.ts`（零引用旧版侧栏状态工具）

删除后再次运行 `npm test`（69/69）、`tsc --noEmit`（0 错误）与 Vite 生产构建，确认零破坏性影响。

---

## 15. 历史遗留阻塞项补验结果与当前仍阻塞项诚实清单

| 历史阻塞项 | Phase 4 核验结果 | 当前状态 | 说明 |
|---|---|---|---|
| 多格式引擎准确性与 Fail-Closed 缺量化基准 | 已建立 48 条多格式 GT 并达到 100% 通过 | **已解除** | `backend/tests/ground_truth/multi_format/manifest.json` |
| 嵌入服务 `server.ts` 安全头、RBAC、防批量赋值与背压 | 已全部实现并经实机 HTTP E2E 验证 | **已解除** | 10/10 安全 PoC PASS |
| 真实 Git 仓库 `main` 与 `1bce595` 提交血缘校验 | 当前容器无 `.git` 目录 | **仍 BLOCKED（Phase 5 宿主机）** | 须在真实开发仓库（如 `D:\Print-Platform`）执行 `git log` / `git merge-base` |
| 完整 `backend/.venv` 下 FastAPI + Pillow + OpenCV + PyYAML 全量 `pytest` | 容器仅含 Python 3.11 标准库 | **仍 BLOCKED（Phase 5 宿主机）** | 须在配置完整依赖的宿主机 venv 执行 |
| MySQL 实库 Alembic `upgrade head` / `downgrade` 演练 | 容器无 MySQL 实例（仅完成 SQLite 隔离 DDL 演练） | **仍 BLOCKED（Phase 5 宿主机）** | 须在目标 MySQL 8.x 实例实测 |
| Linux 离线安装包 `.tar.gz` 完整装配与断网安装烟测 | 容器遵循 `ai-studio-import` 排除，无 `public/fonts` 及 `backend/vendor/{wheels,paddleocr,syslibs}` | **仍 BLOCKED（Phase 5 宿主机）** | 须在联网构建机拉齐离线资产后装配并在断网目标机烟测 |
| 4 核 8 GiB / 30 秒真实电子保单内网性能与精度验收 | 无授权真实保单样本与目标内网硬件环境 | **仍 BLOCKED（Phase 5 内网）** | 须按 `docs/INTRANET_ACCEPTANCE_1.0.0.md` 连续 3 次实测留证 |

---

## 16. Linux 离线部署资源与打包机制审计

1. **后端新增依赖审计**：Phase 2–4 新增的多格式对比引擎全部基于 Python 3.11 标准库实现（并兼容宿主机已有的 Pillow/PyYAML 可选加速路径），**0 新增 Linux Python wheel 依赖**，不增加离线 wheel 包体积与系统动态库风险。
2. **前端构建产物外链审计（实测）**：
   - `dist/index.html` 与 `dist/fonts/*.css` 外部 CDN 引用数为 **0**；
   - `dist/tesseract/worker.min.js` 及 `dist/assets/src-*.js` 中保留有 Tesseract.js 上游库自带的默认 `cdn.jsdelivr.net` 兜底路径字面量；CIVS 运行时已显式配置为本地同源路径 `/tesseract/worker.min.js` 与 `/tesseract/lang-data/`，断网环境下不会发起公网请求（但仍建议在 Phase 5 断网浏览器 Network 面板中做 0 外网请求终验）。
3. **离线装配与打包门禁**：`docs/DEPLOY_OFFLINE_LINUX.md` 已同步补充 Phase 4 资产边界与断网校验步骤；由于当前容器缺少 `public/fonts` 与 `backend/vendor/*`，离线部署门禁诚实维持 `BLOCKED`。

---

## 17. 核心项目文档同步更新与一致性核验

Phase 4 已同步更新以下 **8 份核心项目文档**，并在全部修改文档中强制核验 **0 处 `file:///` 绝对本地链接**、保持单一 `DESIGN.md` 与单一 `AGENTS.md`、无 `CLAUDE.md`：

1. `PRODUCT.md` — 同步多格式 RC 能力边界、准确性指标与安全防护说明
2. `DESIGN.md` — 退役已删除的 `ContractViewer` 历史规则，补充 Phase 4 渐进渲染与拖拽/提示条变更日志
3. `ARCHITECTURE.md` — 新增第 10 节记录资源护栏、引擎性能优化、`formats.py` 解耦与服务端安全加固架构
4. `AGENTS.md` — 补充多格式安全、Fail-Closed 与 Ground Truth 回归不变量
5. `README.md` — 同步 Phase 4 测试入口、多格式基准脚本与 RC 状态说明
6. `ROADMAP.md` — 明确区分 Phase 4 RC 已完成闭环与 Phase 5 宿主机/内网发布门禁
7. `docs/DEPLOY_OFFLINE_LINUX.md` — 同步 0 新增后端依赖、Tesseract 本地路径覆写说明及宿主机离线装配检查项
8. `docs/development-log.md` — 补充 Phase 4 完整工程变更与验证流水记录

---

## 18. 全量缺陷台账（`DEF-P4-001` – `DEF-P4-024`）

| 缺陷编号 | 级别 | 所属模块 | 问题根因摘要 | 修复文件 | 验证状态 |
|---|---|---|---|---|---|
| `DEF-P4-001` | P0 | XML 引擎 | 未拦截 `<!DOCTYPE>` / `<!ENTITY>` 实体注入载荷 | `backend/app/services/compare_engines/xml_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-002` | P0 | YAML 引擎 | 允许 `!!python` 等不安全标签与锚点/别名指数炸弹 | `backend/app/services/compare_engines/yaml_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-003` | P0 | Markdown 引擎 | `<svg onload>` 与表格内嵌入式危险 HTML 未转义拦截 | `backend/app/services/compare_engines/markdown_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-004` | P0 | Image 引擎 | 缺少解压炸弹像素总量上限与文件头魔数强制校验 | `backend/app/services/compare_engines/image_engine.py`、`resource_guard.py` | **FIXED & VERIFIED** |
| `DEF-P4-005` | P0 | 嵌入服务端 | 13 条管理/变更 API 缺少角色权限校验，4 类写路由存在批量赋值风险 | `server.ts` | **FIXED & VERIFIED** |
| `DEF-P4-006` | P0 | 嵌入服务端 | 缺少 `X-Content-Type-Options`/`Referrer-Policy`/`X-Frame-Options` 安全响应头及文件名净化 | `server.ts` | **FIXED & VERIFIED** |
| `DEF-P4-007` | P1 | JSON 引擎 | 超安全范围 64 位整数精度丢失，缺深层嵌套与节点数护栏 | `backend/app/services/compare_engines/json_engine.py`、`structured_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-008` | P1 | XML 引擎 | 忽略 `.tail` 尾随文本，同标签兄弟节点缺乏子树指纹对齐 | `backend/app/services/compare_engines/xml_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-009` | P1 | YAML 引擎 | 同层级重复键被静默覆盖，未生成告警与差异 | `backend/app/services/compare_engines/yaml_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-010` | P1 | CSV 引擎 | 未检出 `=CMD`/`+`/`-`/`@` 公式注入风险，不规则列宽静默忽略 | `backend/app/services/compare_engines/csv_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-011` | P1 | TXT 引擎 | 非法字节替换解码后未强制 Fail-Closed 返回 `REVIEW_REQUIRED` | `backend/app/services/compare_engines/text_common.py`、`text_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-012` | P1 | Code 引擎 | `SyntaxError` 降级文本比对后返回 `FAIL` 而非 `REVIEW_REQUIRED` | `backend/app/services/compare_engines/base_native.py`、`code_engine.py` | **FIXED & VERIFIED** |
| `DEF-P4-013` | P1 | Image 引擎 | 纯 Python 逐像素循环在大图下耗时 `912.67 ms` | `backend/app/services/compare_engines/image_engine.py` | **FIXED & VERIFIED（14.54x）** |
| `DEF-P4-014` | P1 | Code 引擎 | 大源码文件词法/行对齐二次方退化耗时 `874.48 ms` | `backend/app/services/compare_engines/code_engine.py` | **FIXED & VERIFIED（6.95x）** |
| `DEF-P4-015` | P1 | Markdown 引擎 | 大文档多轮全局正则扫描耗时 `474.13 ms` | `backend/app/services/compare_engines/markdown_engine.py` | **FIXED & VERIFIED（2.65x）** |
| `DEF-P4-016` | P1 | 平台资源治理 | 缺乏跨引擎统一字节/行数/节点/像素护栏与服务端并发限流超时回收 | `backend/app/services/compare_platform/resource_guard.py`、`server.ts` | **FIXED & VERIFIED** |
| `DEF-P4-017` | P2 | 平台架构 | `formats.py` 反向导入 `code_engine.py` 造成层间倒挂 | `backend/app/services/compare_platform/formats.py` | **FIXED & VERIFIED** |
| `DEF-P4-018` | P2 | 任务协议 | 任务列表缺少一等 `baselineFileName` / `targetFileName` 字段 | `backend/app/services/compare_platform/task_model.py`、`server.ts` | **FIXED & VERIFIED** |
| `DEF-P4-019` | P2 | 基准测试工具 | `benchmark_multi_format.py` `tracemalloc` 污染首轮计时 | `backend/scripts/benchmark_multi_format.py` | **FIXED & VERIFIED** |
| `DEF-P4-020` | P2 | 前端工作台 | `REVIEW_REQUIRED` 徽章辨识度弱，拖拽上传无悬停反馈 | `src/components/MultiFormatWorkbench.tsx` | **FIXED & VERIFIED** |
| `DEF-P4-021` | P2 | 前端查看器 | 大文本/大树/多差异清单全量渲染卡顿且点击差异不自动滚动定位 | `TextDiffViewer.tsx`、`StructuredDataViewer.tsx`、`MarkdownDiffViewer.tsx`、`UnifiedDiffInspector.tsx` | **FIXED & VERIFIED** |
| `DEF-P4-022` | P2 | 前端查看器 | CSV 公式注入风险缺少前端可视化提示条 | `src/components/viewers/StructuredDataViewer.tsx` | **FIXED & VERIFIED** |
| `DEF-P4-023` | P2 | 前端代码库 | 残留 6 个零引用废弃组件与工具文件 | 删除 `BatchSimulator.tsx` 等 6 个文件并同步 `DESIGN.md` | **FIXED & VERIFIED** |
| `DEF-P4-024` | P2 | 离线/宿主机门禁 | 容器缺 `.git`/`backend/.venv`/Chromium/离线资产包，无法在容器内终验 | 诚实记录于 RC 报告与 `ROADMAP.md` / `DEPLOY_OFFLINE_LINUX.md` | **DEFERRED TO PHASE 5** |

---

## 19. 发布候选版本（RC）7 项准入门禁判定表

| 编号 | 准入门禁项 | 判定结论 | 关键证据与未闭环边界 |
|---|---|---|---|
| G1 | **Engine Accuracy & Fail-Closed Readiness** | **PASS** | 48/48 多格式 GT 全部通过，Precision/Recall/F1/Verdict/Coverage/Fail-Closed 全 1.0000，0 崩溃 |
| G2 | **Security & Access-Control Readiness** | **PASS** | 10/10 安全 PoC 全通过；`bun audit` 0/239 漏洞；实机 HTTP E2E 验证 CSRF/RBAC/防批量赋值/安全头 |
| G3 | **Performance & Resource Governance Readiness** | **PASS（非 PDF 多格式） / BLOCKED（PDF 4C8G30s 内网实测）** | 8 类非 PDF 大样本 P95 < 185 ms、峰值内存 < 6.9 MiB，含 `resource_guard.py` 与 `server.ts` 背压；PDF 真实保单 4C/8G/30s 须 Phase 5 实测 |
| G4 | **Architecture & Code Quality Readiness** | **PASS** | `formats.py` 解耦、`task_model.py` 字段对齐、6 死文件清理、42 受保护文件 0 字节改动 |
| G5 | **Frontend UI/UX & Design Governance Readiness** | **PASS（静态/测试/构建） / PARTIAL（浏览器截图待宿主机）** | `npm test` 69/69、`tsc` 0 错误、Vite 构建成功、`u1DesignGovernance` 通过；缺容器 Chromium 视觉截图 |
| G6 | **Offline Deployment Readiness** | **BLOCKED（Phase 5 宿主机打包必需）** | 0 新增后端 wheel、0 HTML/CSS 外链；但当前容器无 `public/fonts` 与 `backend/vendor/*`，无法完成 `.tar.gz` 实机断网安装烟测 |
| G7 | **Production Release Readiness** | **BLOCKED（Phase 5 宿主机/内网门禁）** | 须完成宿主机 Git `1bce595` 核验、完整 `backend/.venv` `pytest`、MySQL Alembic 升降级、断网安装包烟测及 4C/8G/30s 真实保单内网验收 |

---

## 20. 遗留风险与 Phase 5 宿主机/真实内网验收可执行命令清单

### 20.1 遗留风险摘要
1. **宿主机第三方加速库路径差异风险**：容器内 Image/YAML 走标准库路径完成 100% GT 验收；宿主机安装 Pillow/PyYAML 后需再次复跑同一套 48 条 GT 确认双路径行为一致。
2. **Tesseract 断网零外链终验风险**：需在完全断网目标机通过浏览器 DevTools Network 确认加载本地 `/tesseract/worker.min.js` 与 `/tesseract/lang-data/`，0 次外网请求。
3. **真实电子保单性能与 MySQL 迁移风险**：需在目标 4 核 8 GiB 硬件和 MySQL 8.x 实库验证 30 秒连续 3 轮性能与 Alembic 升级回滚。

### 20.2 Phase 5 宿主机与内网验收命令清单
```bash
# 1. Git 仓库基线与 1bce595 血缘及 42 受保护文件零改动复核
git status && git log -n 5 --oneline
git merge-base --is-ancestor 1bce595 HEAD && echo "ANCESTOR_OK"
git diff --stat 1bce595 -- backend/app/services/pdf_compare backend/app/services/execution_governance.py backend/tests/ground_truth/baseline

# 2. 宿主机完整 venv 全量后端测试（含 FastAPI / Pillow / OpenCV / PyYAML / PDF 回归）
backend/.venv/bin/pytest backend/tests -v
backend/.venv/bin/python backend/scripts/benchmark_multi_format.py

# 3. MySQL 实库 Alembic 升降级冒烟
cd backend && alembic upgrade head && alembic downgrade -1 && alembic upgrade head

# 4. 前端构建、单测、安全审计与无头浏览器 E2E/截图
npm test && npm run build && bun audit
# 在具备 Chromium 的宿主机补跑 Playwright 视觉回归与断网零外网请求核验

# 5. Linux 离线资产拉齐、.tar.gz 装配与断网目标机部署验收
# 按 docs/DEPLOY_OFFLINE_LINUX.md 完成 public/fonts 与 backend/vendor/* 打包并断网启动烟测

# 6. 真实电子保单 4 核 8 GiB / 30 秒连续 3 次内网验收
# 按 docs/INTRANET_ACCEPTANCE_1.0.0.md 执行并归档授权脱敏证据至仓库外目录
```
