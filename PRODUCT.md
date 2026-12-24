# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

文档核验与质检复核人。工作发生在桌面浏览器里：上传基准文档与目标文档，核查两份内容是否一致并定位差异（`[Phase 1–4 已落地]` 统一多格式平台底座、全部 6 大激活对比引擎——PDF、图片、纯文本 TXT、Markdown、结构化数据 JSON/XML/YAML/CSV、多语言代码——以及 Phase 4 48 用例多格式 Ground Truth 准确性评估、安全加固、性能优化与前端 UI/UX 收敛；`[已知局限与阻塞]` 真实 Git 仓库血缘、宿主机 `.venv` 全量 `pytest`、Linux 离线整包组装与 4C/8G/30s 真实内网生产发布门禁留待 Phase 5 验收）。系统默认入口是登录页 `/login`。未登录访问 `/` 或任一业务路由都会回到 `/login`；登录成功后进入「瑞智核芯 • 智核比对（IntelliDiff）」工作台。顶部上下文栏在登录后提供当前账号、所属单位（总公司/分公司）、绑定邮箱与角色标识（支持账号或绑定邮箱登录）；会话认证与鉴权全面采用 `HttpOnly Cookie + CSRF + 默认拒绝型 RbacCsrfMiddleware + ServiceAccount`（历史 `X-Operator-Name` 与 `ADMIN_ACCESS_TOKEN` 机制已废止）。接口返回 `401` 时，前端清除本地会话并回到 `/login`。

## Product Purpose

统一的多格式内容对比与差异验证平台（`[已实现]` 完整 PDF 对比与保险电子保单/产品说明书特化业务核验、统一对比任务与结果协议 `unified-diff-protocol-v1.0`、格式魔数识别与防伪装校验、左侧可折叠导航五区工作台、Phase 2–3 全部 5 套原生引擎与专业前端查看器——纯文本 `text_v1`、结构化数据 `structured_v1` [JSON/XML/YAML/CSV]、图片视觉 `image_v1` [PNG/JPEG/BMP/TIFF/WebP]、Markdown `markdown_v1` [源码+AST+沙箱零 XSS 渲染] 与多语言静态代码 `code_v1` [11+ 语言，Python 原生 AST + 静态结构/Token]——以及 Phase 4 全链路质量/安全/性能治理与资源预算守卫；`[待 Phase 5 验收]` 宿主机 `.venv` 全量测试、离线压缩包构建与真实内网生产发布门禁解除）。对基准文档与目标文档的文本、结构、视觉图像、代码语义或 PDF 表格/印章/签章差异执行高精度对比，精准定位差异位置并支持复核与报告导出。

成功的含义：双版本文档就绪后，给出清晰的一致性裁定（一致 / 不一致 / 需复核 / 无法判定）；差异能精确定位到字段、页码与坐标；验证记录可直接保存，台账明细每份一行，支持弹窗查看详情、导出图文证据与删除/恢复。

## Positioning

入口双轨、台账归一：浏览器手工上传比对，与服务端从对象存储/数据库批量拉取比对，最终都写入同一套验证记录，并在统一视图「验收台账」内按手工上传（`MANUAL`）与批量任务（`BATCH_S3`）分轨核算通过率、风险等级分布、终验引擎占比与高频差异排行，点击任意指标或字段即可就地筛选下方文档明细。基准文档与目标文档的文本、表格（含扫描页 OCR 表格重建）、矢量图元/勾选框/印章、含 `/SMask` 透明通道合成的嵌入图片、双通道配准视觉热力图、OCR 补充、位图及矢量二维码、PDF 内部对象与国密 SM2/SM3 电子签章由 API 比对引擎统一计算并保留坐标；支持「自动识别 / 通用文档 / 电子保单 / 产品说明书」文档策略插件，特化类型的核心字段核对矩阵（`coreChecks`）由后端单一权威口径产出并在前端直接复用。批量路径在 API 进程内写快照。验证记录不永久保存文档原件；双版本比对任务会把当次 PDF 留在本地 `.data/pdf-compare/`。

## Operating Context

默认主库为 MySQL（`DATABASE_URL=mysql+pymysql://...`，utf8mb4，生产默认启动校验已部署的架构）；无 MySQL 的离线调试环境仍可显式配置本地 SQLite（`.data/print_platform.db`，并提供 `scripts/migrate_sqlite_to_mysql.py` 幂等迁入 MySQL）。交互式单文档双 PDF 比对默认运行于独立 `spawn` 子进程（`COMPARE_USE_SUBPROCESS=True`，默认 300 秒超时强杀、支持取消任务立即终止子进程，并强制单文件 300 页上限防 OOM）；Nginx 反向代理与后端文件大小/超时上限对齐（`100MB` / `360s`）。批量跑批采用「按槽位独立的单 Worker 子进程池 + 跨任务全局并发信号量」，单份文档超时或崩溃仅强杀对应槽位子进程 PID，不波及同批次其他健康文档；子进程内自动按并发度分配 PaddleOCR 线程数（`PADDLE_OCR_CPU_THREADS`），避免与 `OMP_NUM_THREADS=1` 冲突。开发时 Vite 在 `127.0.0.1:3000`，API 在 `127.0.0.1:8011`。单机启动由 API 进程托管构建后的页面。

两种手工工作状态必须保持可区分：

- 单边预核对：只上传了一侧文档，不能判定基准文档与目标文档一致。
- 双版本比对：基准文档与目标文档两侧均已就绪，结论针对本次双版文档。

批量：支持对象存储（青云）与 Oracle 数据源自动拉取基准文档与目标文档，每天定时（前端可配）或手动 `POST /api/v1/batch/jobs` 按文档标识配对。任务在到点或手动触发时创建并写入 `batch_jobs`；缺一侧记为 `SKIPPED` 并保持待配对态（`WAITING_PAIR`），补齐对侧文件后下一轮自动跨批纳回核对（标记 `REPAIRED`）；若同文档标识的双版 PDF 均未变化且已成功核对过，后续跑批自动跳过不再重复比对（任一侧文件更新则自动触发新一轮复测）；服务重启标为中断或含失败明细的任务支持「断点续跑」（自动跳过已成功文档）。**系统对本地与对象存储中的源 PDF 严格保持原路径只读，绝不移动、重命名或删除源 PDF**；批量对比结果仅以 JSON 写入对象存储 `pdf-verify/{yyyy}/{mm}/{dd}/{docKey}/result.json`（异常写 `error.json`）。

手动跑批可按业务日期及业务时区内的起止时间指定青云扫描窗口，区间为左闭右开；起始时间可省略并默认为 `00:00`，结束时间支持 `24:00`。界面展示后端报告的时区和目录布局，任务记录保存窗口以供续跑。真实青云和数据库环境的完整链路仍需现场验收。

未上传 PDF 时工作台为空态，不默认载入样例，也不展示双屏样例预览。

## Capabilities and Constraints

- AI 辅助使用后端脱敏的核心矩阵文本提供复核建议，确定性引擎负责差异和终验。图片页识别与逐页预审在本地完成。离线就绪及真实内网验收分别记录。 [内网验收交接清单](docs/INTRANET_ACCEPTANCE_1.0.0.md)

- 页面采用**左侧非覆盖式可折叠全局导航（展开 `240px` / 折叠 `64px`，`220ms` 平滑过渡，`[` 键切换侧栏，`Ctrl+K` 全局快速跳转）+ 五区应用工作台（`AppShell`）**，由单一权威导航注册表（`src/config/navigationRegistry.ts`，ADR-0003 / ADR-0004）与直达 URL RBAC 路由守卫统一驱动，不再挂载大型网站式多栏页脚，仅保留紧凑底部状态栏。展开态品牌区采用三行结构（纯矢量安全 SVG `rui-insurance-logo.svg` + 单行「瑞智核芯·智核比对」/ `IntelliDiff` + 分离热区独立垂直居中收起按钮），折叠态与 Favicon 使用纯矢量 SVG 徽标（`rui-insurance-mark.svg`），保留高清无损裁切 PNG 兼容资产。未登录只能停留在 `/login`（搭载 4K WebGL2/Canvas 2D 动态东方山水与 Clear Liquid Glass 光学折射画布，支持三线性 Mipmap、IGN 去色带与 60fps/30fps 整数步进，纯本地 4K 素材、零外网 CDN），登录成功后安全恢复原合法访问目标（含 `/compare/pdf?taskId=PC-...` 只读历史 PDF 任务深层恢复，不自动重跑对比），默认进入 `/` **「首页」（统一工作门户与核验作业中枢）**（兼容 `/home`、`/overview` 重定向，由轻量聚合接口 `GET /api/v1/home/summary` 驱动，具备 8s 身份隔离主缓存、15s 脱敏共享健康缓存、单飞防击穿、±15% 自适应轮询抖动、北京时间口径去重指标、1:1 行动收件箱、真实作业阶段流转与可选 AI 健康态隔离，并由 `batch_jobs.updated_at` 与 `compare_tasks(source_table, created_at)` 索引保障查询性能）。左侧激活导航按企业级能力域与 RBAC 角色动态组织：独立主操作入口「＋ 新建对比」（`/compare/new`），独立顶层「首页」（`/`），「内容对比」分组（`/compare/pdf` PDF 对比、`/compare/image` 图片对比、`/compare/text` 文本对比、`/compare/structured` 结构化数据 [JSON/XML/YAML/CSV]、`/compare/markdown` Markdown 对比、`/compare/code` 代码对比；进入专业工作台自动锁定对应引擎，文本/结构化/Markdown/代码支持文件上传与直接粘贴、基准/目标互换、参数记忆及常用对比模板），「业务核验」分组（`/verify/policy` 保单核验、`/verify/manual` 产品说明书核验），「任务中心」分组（`/tasks/batch` 批量任务 [兼容 `/batch-jobs`]、`/tasks/schedules` 调度管理；单次对比历史与实时进度收敛至顶栏轻量抽屉 `RecentCompareDrawer`，`/tasks` 保留直达路由兼容），「质量与证据」分组精简为 3 页（`/quality/analytics` 质量分析 [独立纯洞察看板，支持跨页下钻，兼容 `/analytics`]、`/verification-records` 验收台账 [含核验明细、归档文件与图文证据导出，兼容 `/evidence`、`/contracts`]、`/reports` 报告中心 [兼容 `/report-preview`]），「系统管理」分组（`/settings/rules` 核验规则、`/settings/datasources` 数据源管理、`/settings/alerts` 告警与通知、`/settings/audit` 操作审计独立页、`/settings/users` 用户与权限、`/settings/diagnostics` 系统诊断、`/settings` 通用配置），以及底部默认折叠的「帮助与文档」分组（`/help/guide` 使用指南、`/roadmap` 更新日志；原「实施指南」与「关于系统」页面已精简移除）。
- 「更新日志」（`/roadmap`）按日时间轴展示系统历次开发变更与后续迭代规划，仅展示有实际工作内容的日期（不渲染无记录空日期占位）；通过 `/api/v1/roadmap-entries` 持久化至数据库（并写入 `audit_logs`），支持按状态、分类、日期与关键字检索，在线新增/编辑/删除记录及导出 Markdown 日志。
- 接口使用资源路径和 `GET` / `POST` / `PUT` / `DELETE`。会话是 `POST /api/v1/sessions`、`GET /api/v1/sessions/current`、`DELETE /api/v1/sessions/current`。统一多格式对比 API 为 `/api/v1/compare/*`（`/capabilities`、`/detect`、`/tasks`、`/tasks/{id}`、`/tasks/{id}/evidences`、`/tasks/{id}/diffs/{diff_id}`、`/tasks/{id}/cancel`），输出 `unified-diff-protocol-v1.0` 并支持全部 6 大格式家族实时路由执行；现有 `/api/v1/pdf-compare/*` 全部接口保持 100% 向后兼容。页面识别、比对、终验、批量取消/续跑、邮件测试、台账恢复与导出也使用名词路径；旧的动词路径仍保留为别名。
- 「质量与证据」域收敛为 3 页清晰分工：独立「质量分析」（`/quality/analytics`）专注双轨通过率、风险分布、终验引擎占比与高频缺陷排行并支持跨页下钻；「验收台账」（`/verification-records`，兼容 `/evidence`、`/contracts`）顶部改用轻量 4 格可点击 KPI 筛选条并统一承载核验明细、归档文件截图徽标与一键图文 ZIP 导出；「报告中心」（`/reports`，`ArchivedEvidenceReportPreview.tsx`）承接「批次验收报告」（`BatchLedgerReportsSection.tsx`）与「单案归档 HTML 报告」（新增实时关键词检索、结论筛选胶囊与一键全选差异项，对接后端 `POST /api/v1/verification-records/exports` 在线预览与 HTML/Markdown/ZIP 导出）；单笔与批次对比报告统一采用 `DESIGN.md` 零多余圆角专业排版、统一中文化结论（如 `match` 映射为「一致」）并仅统计和展示与核心对比矩阵字段直接相关的「引擎差异与结构化证据」。核验明细与归档文件保持原有单笔核验、多轮历史、软删除回收站、带图 ZIP/HTML 导出与快捷白名单豁免能力不变，并在「验收台账」与「批量任务报告」中新增「对比报告可选择推送」能力（`ReportPushModal` / `/api/v1/report-pushes*`），支持自由勾选单份核验报告或批次报告，统一可选 **HTML / JSON / 无** 三种附件格式（邮件正文采用 Layout A `multipart/alternative` HTML 富文本模板、北京时间展示，并按核心矩阵及缺页状态判定推送一致性），并按角色、指定人员或「系统设置 → 告警与通知 → 报告推送邮箱」中预先配置的推送邮箱发送（仅限管理员可额外补充 `@ruiinsurance.com` 企业推送邮箱，其他域名严格拒绝并拦截，系统严格限定仅存在一名启用管理员 `linbowen`；自动去重并落盘 `report_push_logs` 与 `REPORT_PUSH` 审计）。
- 「批量任务」读取数据库中的任务、文档明细、字段差异和执行事件，支持在前端直接设置定时调度（定时开关、每天时刻、对象存储扫描前缀及基准文档源模式），支持手动触发跑批与对中断/失败任务执行「断点续跑 / 重试失败项」，并对缺单跳过项展示「待补齐配对 / 已重配」状态。青云未配置时不会创建任务。批量任务支持在「告警与推送」中开启独立开关「源 JSON 附件」（默认关闭）：开启后将后端生成的**完整源 JSON**（而非前端裁剪/格式化展示 JSON）以标准附件（`batch-report-{jobId}.json`，`application/json; charset=utf-8`）随邮件推送，并展示包含文件名、文件大小、批量任务 ID、PDF 比对任务数与生成状态的「邮件发送前 · 源 JSON 附件摘要」；源 JSON 缺失、生成失败或任务 ID 不匹配时明确记录错误并阻断发送，绝不静默发出不完整附件。
- 「系统管理」各子页职责去重（SSOT）：「通用配置」（`/settings`，`SystemSettingsHub.tsx`）作为全局配置枢纽集中承载全域健康总览、AI 辅助护栏参数、存储生命周期清理与本地工作台偏好；「核验规则」（`/settings/rules`，含 `IgnoreRulesSection.tsx`）集中管理默认关注字段（带硬护栏不可豁免保护标识）、规则健康度 KPI 与容差/忽略白名单（`ignore_rules`：字段级与归一化坐标区双模式、前后端对齐不可豁免硬护栏、实时命中试算与审计留痕）；「数据源管理」（`/settings/datasources`，`DatasourcesPanel.tsx`）独立承载对象存储与基准源实时状态、按需连通性实测与扫描前缀/读取模式配置（含路径穿越校验）；「系统诊断」（`/settings/diagnostics`，`SystemDiagnosticsSection.tsx`）采用 3 格核心健康条、可收起 AI 实测面板与「AI 调用追踪 / 已注册比对引擎」双标签工作区；「操作审计」（`/settings/audit`，`AuditLogsView.tsx`）提供 4 格业务域 KPI 筛选条、单行精准检索、可展开完整 JSON 载荷与 UTF-8 BOM CSV 合规导出；「任务中心」聚焦「批量任务」（`/tasks/batch`，跑批队列、折叠式手动窗口与独立的 4 标签任务详情工作区 `BatchJobDetailWorkspace.tsx`，支持电子保单批量报告「标准版 / 脱敏版」切换与导出，默认青云对象存储 PDF 为目标文档、服务器本地 PDF 为基准文档，且前端不暴露服务器绝对路径）与「调度管理」（`/tasks/schedules`，默认每天中午 11:30 与下午 16:30 自动执行两次，支持多固定时刻配置与未来 5 次触发推演；旧版 `VARCHAR(5)` `schedule_time` 环境通过 `alerts_json.scheduleTimeOverride` 实现零 DDL 持久化兼容，默认数据库连接池回收周期为 `300s`），单次对比历史统一收敛至顶栏抽屉，全系统执行中任务（PDF 工作台与阶段进度、批量任务列表/详情/子保单、报告中心批量台账、多格式工作台、最近对比抽屉）均以后端真实启动时间为基准每秒实时动态更新耗时，排队/待处理态不跳秒，终态（完成/失败/取消/中断）立即停表并与后端权威 `durationMs` 及导出报表格式完全一致；「告警与通知」（`/settings/alerts`）管理 SMTP、值班收件人、报告推送邮箱（`pushEmails`）、待配对积压阈值与源 JSON 附件开关。告警按 P1 紧急 / P2 关注 / P3 恢复分级推送：覆盖批量失败与中断、扫描失败、服务重启中断、致命差异文档、定时未能启动、待配对积压及对应恢复通知；正文含级别、类别、摘要、关键信息、建议处理与追踪字段；投递写入 `audit_logs`（`ALERT_EMAIL`）并更新最近一次 `lastResult`。设置页不提供本地原件 TTL 清理配置。比对引擎密钥、青云对象存储密钥与服务账号密钥均只从服务端环境变量或受控密文存储读取，绝不在设置页暴露。
- 归档前可勾选重点关注核心字段；手工与批量均会做 AI 终验（未配置基座时降级规则终验，仅本地 OCR 预览时显式标记 `local_ocr_preview`）。终验护栏严格覆盖全部 16 项保单核心字段与 10 项产品说明书关键字段（详单见 `docs/core-fields-reference.md`；原 `RiderSchedule` 附加险保障表已从核心字段矩阵移除，附险明细差异由正文/表格比对层直接承载），且对 `OLD_PLATFORM_DIFF` 与双空 `BOTH_DIFF` 禁止 AI 覆写放行。
- 核心字段抽取遵循业务语义等价与确定性互核：支持中文大写人民币金额与 `万↔元` 换算、大小写金额一致性交叉校验（`UPPER_LOWER_MISMATCH`）、生效日期 ISO 归一化、受益人含顺序/份额标注时的精确比对，以及多险种（主险+附险）保障表结构化核对。
- 双 PDF 比对引擎（当前工程基线 `engine-v3.1-recovery-rc1`，承载 `coverage-contract-v3.1`、`diff-event-ir-v1.0` 与 `final_verdict.py` 单一权威裁决，并通过薄适配层接入统一对比平台）执行严格 Fail-Closed 策略，采用五层确定性架构（L5 运行时基础 → L4 原生检测 → L3 逻辑文档理解 → L2 确定性裁决 → L1 只读解释审计）：
  - 支持基于 `LogicalDocument` IR 的零模型页眉/页脚/边栏聚类剥离、章节锚点跨页逻辑流、基于 `get_drawings()` 的原生矢量拓扑与斑马纹建表（显式关闭 PyMuPDF 隐式 ONNX 布局分析，优先单次遍历矢量网格拓扑并保留跨页单行续表，含表头单位强制核验与任意列合并单元格）、排版健康度体检（文字重叠撞车、页边/单元格截断溢出、红字/免责加粗样式退化）以及按需字符级精确 BBox 高亮与同句修订卡片（`diffCards[]` + 五级 `noiseTier` 低噪分层）；
  - 支持双视觉模式：`native_roi_fast`（默认高精度低耗模式：对 100% 健康原生页采用对象级图像/矢量印章 ROI/矢量遮挡校验免全页光栅化，异常/扫描/未覆盖图/遮挡/位移页自动升格 96 DPI 全页视觉并按有界分块并行比对、仅对差异页落盘热力图）与 `strict_full_raster`（全页像素审计回滚模式），全部特性开关均可在环境变量独立启停回滚；
  - 当发生整页或局部子集字体 CMap 乱码、OCR 推理异常或全页低置信度、二维码解码器不可用/失败、页面对齐不确信或覆盖不完整时，严禁输出「一致」，必须显式输出 `NEEDS_REVIEW` / `INDETERMINATE` 与未检区域说明（`uninspectedRegions`）。
- PDF 内部对象与电子签章校验覆盖表单、超链接、批注、附件、OCG 图层、五盒几何、`/Perms /DocMDP` 与数字签名；内置零第三方依赖的国密 GM/T 0004-2012 SM3 + GM/T 0003.2-2012 SM2 密码学验签、多 `SignerInfo` 遍历及防阴影攻击 `ByteRange` 空洞核查（CA 证书链、CRL/OCSP/LTV 吊销与可信时间戳核验不作为离线内置承诺，须按需对接外部 PKI）。
- 主导航「对比工作台」对应双屏比对工作区：比对进行中，右侧差异清单以基于后端真实阶段状态的 Agent 过程式中文时间线动态展示读取、解析、分析、比对与结果生成进度（严禁虚构进度），工作台元信息条精简为仅展示「文档类型 / 文档标识」，侧边栏搜索框与「全部 / 文本 / 表格 / 印章」分类常驻可见（不再提供「高亮差异」开关）；比对完成后过滤无坐标双空幽灵卡片，产品说明书场景隐藏 PDF 元数据与页面尺寸差异；顶部最终裁定仅展示两份 PDF 的一致性结论；画布工具栏使用清晰的 `- / +` 缩放按钮（已移除「适应宽度」）。工作区下方提供两块默认折叠、互不影响独立展开的可观测区域：
  - **JSON 对比结果**：完整展示结构化对比 JSON，支持完整/页面级/区域级/字段级切换、折叠/展开、检索、复制与下载；
  - **AI 调用情况**：基于后端真实执行追踪与数据库持久化台账（`ai_invocation_logs`、`aiObservability`、`stageTimingsMs`、`/api/v1/pdf-compare/ai-invocations`）展示实际调用模型、处理阶段、调用时间、请求耗时、HTTP 状态码、重试次数、上游错误码、Token 用量（或不支持说明）、调用状态、诊断建议、输入输出摘要与完整裁决时间线，明确区分 AI 建议、传统 OCR、确定性规则引擎、系统最终裁决及人工复核，并可在「系统设置 → 系统诊断」一键执行实测连通性探针（`POST /api/v1/governance/ai-probe`，含 HTTP 401 请求头 A/B 诊断），严禁使用模拟数据。
- 已移除手工「本页核对」「全部页核对」按钮：所有文档类型的双版对比默认在确定性引擎比对后自动调用 AI 基座接口进行兜底核对，过程时间线实时展示 `llm_assist` 阶段进度，待 AI 兜底核对落定（成功、失败或显式跳过）后侧边差异栏才完整展示全部差异结果。核心字段「主险产品名称」（`RiskName`）优先从「个人保险合同」页（通常为 PDF 第 3 页）「投保险种」正下方抽取，兼容双栏交错、折行短尾续接、括号内及未闭合括号续行逗号（统一归一化为全角 `，`）、前导标签/序号、表头含金额行及窄列断字折行，并严格执行空值 Fail-Closed、括号外逗号拦截、跳过目录页与示例页及剥离书名号 `《》`。PDF 比对规则默认排除纯版式位移与字体格式差异（不计为差异且不在前端展示），内容差异一律判定为严重差异；同时强制检查目标文档页数完整性，缺页 3 页及以上判为严重差异，因排版重排引起的少 1–2 页不计为差异。
- 「导出清单」只在验收台账页可用，且需勾选文档记录后批量导出。
- 双屏预览和本地 OCR 留在浏览器。基准文档与目标文档的文本、表格、图形/勾选框/印章、含透明掩码的图片、视觉、OCR、位图/矢量二维码、内部对象/签章、页面配对、坐标与权威核心字段核对矩阵（`coreChecks`）均由后端 PDF 对比引擎（`/api/v1/compare/*` 与 `/api/v1/pdf-compare/*` 共享底层单源引擎）计算。页面要素预览使用矢量文字或浏览器内 Tesseract，双版本一致性由后端比对结果决定。
- 批量验证在服务端编排（青云对象存储 + 任务表 + 可选 APScheduler），不经浏览器扛批量 PDF。
- 进入工作台必须先登录。所有业务接口均受默认拒绝型 `RbacCsrfMiddleware` 保护（按 4 角色 `VIEWER` / `REVIEWER` / `AUDITOR` / `ADMIN` 与服务账号 Scope 授权，每个账号强制绑定唯一邮箱并记录所属单位，状态变更接口强制 CSRF 校验；管理员可通过 `/settings/users` 管理用户账号、所属单位、绑定邮箱与 Service Account），每次保存、编辑、软删除、恢复、导出台账、触发跑批或修改设置均写入 `audit_logs` 操作审计表。
- 视觉识别密钥与对象存储密钥只放在 API 进程环境变量里。
- 不改比对引擎来换视觉。

## Brand Commitments

界面主色是白色和蓝色。这是本次视觉重构的明确约束。参考站点是 https://directoryyy.com/ 的光感、排版和控件语言，不复制它的作品集版式。

## Evidence on Hand

- 产品与架构说明：`README.md`、`ARCHITECTURE.md`、`ROADMAP.md`、`docs/adr/`
- 界面实现：`src/App.tsx`、`src/components/`、`src/index.css`、`DESIGN.md`
- 没有客户引言、价格或对外宣传素材。不要编造。

## Product Principles

- 功能完整优先于视觉。单边预核对与双版本比对两种状态不能被样式盖掉（本平台聚焦基准文档与目标文档的双版本通用比对，后续可扩展多模态文档类型）。
- 比对耗时、任务终态与检测覆盖分别表达。引擎按实际覆盖给出一致性裁定，未检查区域保留在结果中。性能目标以规定环境下的完整真实任务验收为准。
- 结论先被看见：一致性裁定（一致 / 不一致 / 需复核 / 无法判定）与差异统计要能在顶部摘要带一眼扫到。
- 密度服从任务。表格和双屏 PDF 保持可扫读，营销式大留白不进入数据区。
- 语义色只表达状态和通道，不拿来当品牌色。
