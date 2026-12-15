# CIVS Coding Agent 工程规范（修订草案）

> **文档状态**：`[目标设计草案 / 修订建议稿]` — 本文件为 `/AGENTS.md` 的修订草案，**尚未正式替换现行 `/AGENTS.md`**。评审通过后将成为全仓唯一 AI Coding Agent 规范（仓库不维护重复的 `CLAUDE.md`）。

---

## 1. 核心文档单一权威与同步铁律

1. `DESIGN.md` 是唯一前端视觉与交互规范；修改任何颜色、字体、间距、布局、查看器交互模式前必先阅读 `DESIGN.md`，并在同一次变更中同步更新 `DESIGN.md` 与 `u1DesignGovernance.test.ts`。
2. `ARCHITECTURE.md` 是唯一技术架构权威（禁止再编辑已弃用的 `docs/architecture.md`）；`PRODUCT.md` 是唯一产品事实权威；`docs/DEPLOY_OFFLINE_LINUX.md` 是唯一离线部署权威。
3. 重大架构/协议/选型变更必须新增 `docs/adr/ADR-XXXX.md`；实际完成的功能、重构、审计与运维记录追加至 `docs/development-log.md`，严禁把未落地规划写成已完成事实。
4. 严禁在任何文档中写入本地绝对路径（如 `file:///d:/...` 或 `C:\...`），一律使用仓库内可移植相对路径。
5. 仓库内仅维护 `AGENTS.md` 一份 Agent 规范正文，严禁复制出内容重复的 `CLAUDE.md`。

---

## 2. 全平台多格式 Fail-Closed 与引擎不变量

1. **Fail-Closed 判定优先级**：全平台统一严格执行 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS`。任何格式出现解析失败、编码损坏/替换符、CMap 乱码、OCR 运行时/全低置信度失败、QR 解码失败、AST `ERROR` 节点降级、安全超限跳过或必填通道未覆盖时，**严禁输出 `PASS`（“一致”）**，必须输出 `INCOMPLETE` 或 `REVIEW_REQUIRED` 并明示 `uninspectedRegions`。
2. **不可变证据与零静默删除**：所有格式引擎产生的底层 `DetectionEvidence` 永久不可变；融合层仅允许关联、归因、解释或标记冲突，严禁静默删除检测结果或用超大遮罩清洗残差差异。
3. **人工复核隔离**：人工标记“确认/忽略/升级”只写入 `compare_diff_reviews` 与 `audit_logs`，绝不篡改原始检测结果、覆盖率账本与不可变证据。
4. **格式专项安全底线**：
   - XML 必须禁用外部实体与 DTD（`defusedxml` + `lxml` `resolve_entities=False, no_network=True`）；
   - YAML 必须使用安全加载器（严禁 `yaml.load` / `UnsafeLoader`）并限制别名展开；
   - 图片必须设置像素上限防解压缩炸弹；
   - Markdown 预览必须经过严格白名单 XSS 净化且禁止自动加载外部 URL 资源；
   - 导出 CSV 必须转义公式注入前缀（`=`, `+`, `-`, `@`）。
5. **五层单向依赖**：所有引擎均遵守 `L5 Runtime → L4 Native Detection → L3 IR → L2 Deterministic Verdict → L1 Read-Only Presentation/AI`。

---

## 3. PDF 引擎 v3.1 与保险业务保护红线（继承现行全部不变量）

1. **严禁破坏 `pdf_compare` (v3.1) 既有不变量**：保持 `use_layout=False`（防止 PyMuPDF 隐式调用 ONNX 布局）、`_PDFIUM_LOCK` 串行、`native_roi_fast` 门控条件、数字/千分位/短整数保真、跨页 KV 严格相邻窗口 (`±1`)、`/SMask` 透明合成、纯 Python SM2/SM3 诚实验签、以及 `diffs[]` 向后兼容。
2. **核心字段权威与 Matrix-Only AI**：`policy_contract` 与 `product_manual` 的权威 `coreChecks` 始终来自后端对比引擎；AI 统一走 `model_scene.review_matrix()` 只读辅助，保留脱敏与保单身份校验，严禁 AI 覆写 `OLD_PLATFORM_DIFF` 或双方均空的 `BOTH_DIFF`；页面 OCR 始终本地执行。
3. **既有接口与批次保护**：保留 `/api/v1/pdf-compare/*`、`/api/v1/batch/*`、`/api/v1/records/*` 向后兼容；维持半开时间窗 `[start, end)`、源 PDF 严格只读、事务型邮件 Outbox 及 opt-in 源 JSON 附件一致性校验。
4. **冻结基线不可触碰**：严禁修改 `backend/tests/ground_truth/baseline/`，严禁在 `blind_test` 上调参，严禁将真实保单样本、凭据或大体积部署归档提交到 Git。

---

## 4. 运行隔离、离线依赖与性能验证规范

1. **分级子进程隔离**：PDF、大图 OCR 与超大结构化文件留在 `HEAVY_ISOLATED_SUBPROCESS`（`spawn` + 温进程复用 + RSS 回收 + 超时强杀）；轻量格式走 `LIGHT_WORKER` 独立池，互不阻塞；批次维持每槽位单进程隔离。
2. **Windows 与 Linux 离线对齐**：保留 Windows RapidOCR CPU arena hook 与真实工作集 RSS 采样；维持 `PADDLE_OCR_CPU_THREADS` 显式配置与 `libgomp.so.1` 预加载；新增后端依赖必须在 `backend/pyproject.toml` 声明且具备 Linux x86_64 `manylinux` 预编译 wheel（零目标机编译、零 Docker、零外网 CDN）。
3. **诚实性能与验收验证**：性能回归必须在相同授权哈希样本、相同硬件预算与完整提交至终态链路上连续运行 ≥3 轮；严禁通过缓存终态结果或删减检测通道满足性能目标；严禁混淆离线验证 (`OFFLINE_READY`) 与内网真实环境验收。
4. **分支资产规则**：保持 `ai-studio-import` 分支 `public/fonts` 排除策略不变。
