# 核心字段对照矩阵规范（电子保单 / 产品说明书）

本文档汇总 **瑞智核芯 • 智核比对（IntelliDiff）** 后端权威比对引擎输出的全部核心字段对照矩阵定义，涵盖 **电子保单（`policy_contract`）** 与 **产品说明书（`product_manual`）** 两类专项文档策略。

> **权威真值来源（Single Source of Truth）**：所有核心字段抽取、归一化与比对结果均由后端比对引擎确定性产出（`engineTask.coreChecks`），前端仅展示权威结果；AI 基座遵循 Matrix-Only 只读边界，仅接收脱敏后的核心矩阵文本并返回核验建议，无权覆写规则护栏结论。

---

## 一、电子保单（`policy_contract`）核心字段（共 16 项）

- **策略实现**：`backend/app/services/doc_policies/policy_contract.py`（`POLICY_CONTRACT_PATTERNS` / `extract_policy_core_checks`）
- **AI 矩阵白名单**：`backend/app/services/ai_matrix.py`（`FIELD_KEYS["policy_contract"]`）
- **默认重点关注字段**：`backend/app/services/final_verify.py`（`DEFAULT_CORE_FIELDS`，共 15 项；`InsuredIdTypeValidDate` 仍在 16 项矩阵及规则护栏内，可在工作台按需勾选）
- **变更说明**：原 `RiderSchedule`（附加险保障表）已从核心字段对照矩阵中移除，多附险明细差异由正文/表格比对层直接承载，不再作为核心字段矩阵独立行输出。

| 序号  | 字段键（`fieldKey`）          | 中文名称（`fieldLabel`） | 默认重点关注 | AI 出站脱敏 | 抽取与归一化比对规则摘要                                                                                          |
| --- | ------------------------ | ------------------ | :----: | :-----: | ----------------------------------------------------------------------------------------------------- |
| 1   | `ContNo`                 | 保单合同号              |   是    |    是    | 匹配 `保险合同编号 / 保单合同号 / 合同编码 / 保单号`；若正文未检出则按文件名合同号归集；新旧合同号不一致时直接触发 AI 矩阵发送阻断（`different_policy_numbers`） |
| 2   | `PrtNo`                  | 投保单印刷号             |   是    |    是    | 匹配 `投保单印刷号 / 投保单号 / 印刷号`（8–25 位字母数字）                                                                  |
| 3   | `AppntName`              | 投保人姓名              |   是    |    是    | 匹配 `投保人姓名 / 投保人` 后姓名段，剔除性别/证件后缀噪声                                                                     |
| 4   | `AppntIDNo`              | 投保人证件号码            |   是    |    是    | 匹配投保人上下文中的 `证件类型及号码 / 证件号码`（含掩码 `*` 与 `X`）                                                            |
| 5   | `InsuredName`            | 被保险人姓名             |   是    |    是    | 匹配 `被保险人姓名 / 被保险人 / 被保人` 后姓名段                                                                         |
| 6   | `InsuredIDNo`            | 被保险人证件号码           |   是    |    是    | 匹配被保险人上下文中的 `证件类型及号码 / 证件号码 / 被保险人证件`                                                                 |
| 7   | `InsuredIdTypeValidDate` | 被保险人证件有效期          |   可选   |    是    | 匹配 `证件有效期限 / 证件有效期 / 证件有效日期`（支持具体日期及 `长期有效 / 长期 / 永久有效 / 永久`）                                         |
| 8   | `RiskName`               | 主险产品名称             |   是    |    否    | 匹配 `投保险种 / 主险产品 / 险种名称` 及保单保障表主险行（支持跨行括注拼接）                                                           |
| 9   | `Amnt`                   | 基本保险金额             |   是    |    否    | 匹配 `基本保险金额`，统一币种/千分位与小数格式后比对                                                                          |
| 10  | `PayIntv`                | 交费方式               |   是    |    否    | 匹配 `交费频率 / 交费方式 / 缴费方式`，兼容勾选框（`✓/☑/■`）与同义词（如 `一次交清 / 趸交 / 年交 / 半年交 / 季交 / 月交`）归一化                     |
| 11  | `PayYears`               | 交费期间               |   是    |    否    | 匹配 `交费期间 / 交费年期`（支持 `一次交清 / 趸交 / N年 / 至N周岁`）                                                          |
| 12  | `Years`                  | 保险期间               |   是    |    否    | 匹配 `保险期间 / 保障期间`（支持 `终身 / 日期起止区间 / 至N周岁 / N年 / N天`）                                                   |
| 13  | `ShiftPremAndPrem`       | 首期保险费合计            |   是    |    否    | 匹配 `首期保险费合计 / 首期总保费`，校验大小写金额一致性（不一致时标记 `UPPER_LOWER_MISMATCH` → `NEW_PLATFORM_ERR`）                   |
| 14  | `CValiDate`              | 合同生效日期             |   是    |    否    | 匹配 `合同生效日期 / 生效日期`，归一化日期格式（`YYYY-MM-DD` / `YYYY年MM月DD日`）                                              |
| 15  | `AppntBankAccNo`         | 银行账号               |   是    |    是    | 匹配 `银行账号 / 银行卡号 / 扣款账号 / 转账账号 / 交费账号 / 账户账号`（支持含空格/分隔符及掩码 `*` 的 8–30 位账号，且至少 6 位数字）                   |
| 16  | `BnfNames`               | 身故受益人              |   是    |    是    | 匹配 `身故保险金受益人 / 身故受益人`（支持 `法定 / 法定受益人 / 法定继承人 / 同被保险人` 及多人姓名列表）                                        |

> **说明**：
> - `AI 出站脱敏` 列标注为「是」的 9 项字段属于 `PRIVATE_POLICY_FIELDS`（`ContNo`, `PrtNo`, `AppntName`, `AppntIDNo`, `InsuredName`, `InsuredIDNo`, `InsuredIdTypeValidDate`, `AppntBankAccNo`, `BnfNames`），发送至 AI 基座场景接口前自动执行确定性脱敏。
> - 工作台「重点关注字段」设置页（`workbench_settings.py`）除上述核心字段外，还向后兼容历史上已持久化的扩展勾选键（`AppntZipCode`, `RelationToAppnt`, `RiskCode`, `GetYear`, `BankName`），但权威核心矩阵固定以上述 16 项为准。

---

## 二、产品说明书（`product_manual`）核心字段（共 10 项）

- **策略实现**：`backend/app/services/doc_policies/product_manual.py`（`ProductManualPolicy.extract_core_checks`）
- **AI 矩阵白名单**：`backend/app/services/ai_matrix.py`（`FIELD_KEYS["product_manual"]`）
- **多条款全量证据校验**：其中 4 项条款类字段（`EligibilityCondition`、`BenefitScope`、`Exclusions`、`PayoutFormula`）除抽取首条摘要外，还会收集全文最多 40 条关联条款证据逐条比对，防止「首条一致但后续条款存在修改」漏检。

| 序号 | 字段键（`fieldKey`） | 中文名称（`fieldLabel`） | 多条款证据核验 | 抽取与比对规则摘要 |
| --- | --- | --- | :---: | --- |
| 1 | `InsurerName` | 公司主体名称 | 否 | 按保险机构主体正则（`INSURER_ENTITY_RE`）抽取并归一化比对 |
| 2 | `ProductName` | 产品说明书名称 | 否 | 优先匹配书名号标题 `《...》`，未命中时回退匹配 `...产品说明书` 标题行 |
| 3 | `ClauseReference` | 对应条款名称 | 否 | 优先匹配 `《...条款...》`（支持跨行软折行拼接），未命中时回退书名号标题 |
| 4 | `EligibilityCondition` | 投保条件与计算假设 | 是 | 匹配 `投保条件 / 投保范围 / 投保年龄 / 交费方式 / 交费期间 / 保险期间 / 犹豫期 / 等待期 / 演示假设 / 演示利率 / 保底利率 / 结算利率` 及【投保须知】章节 |
| 5 | `BenefitScope` | 保险责任 | 是 | 匹配 `保险责任 / 保障范围 / 给付责任 / 身故保险金 / 全残保险金 / 满期保险金` 及【保险责任】章节 |
| 6 | `Exclusions` | 责任免除 | 是 | 匹配 `责任免除 / 除外责任 / 不承担给付 / 免责 / 不予赔付 / 不在保障范围` 及【责任免除】章节 |
| 7 | `PayoutFormula` | 给付比例与公式 | 是 | 优先匹配强特征（`给付比例 / 计算公式 / 给付系数 / 百分比`），无命中时回退匹配 `基本保额 / 已交保费 / 现金价值 / 利益演示` |
| 8 | `DisclaimerNote` | 风险提示与免责声明 | 否 | 按完整句切分匹配 `生效日期 / 备案号 / 备案编号 / 银保监 / 金监 / 免责声明 / 仅供参考 / 以条款为准 / 有效保险合同为准`（抵御横竖版换行差异） |
| 9 | `VersionOrFiling` | 产品版本号或备案标识 | 否 | 匹配 `（...版） / (...版) / V1.0 / 第X版` 等版本或备案标识 |
| 10 | `BenefitTableSummary` | 利益演示表结构核验 | 表格逐格核验 | 汇总比对引擎抽取的全部逻辑表（含跨页拼接表）张数、行数及逐格差异；若正文提及利益演示/给付表但逻辑表为空，按 Fail-Closed 原则拒绝判定 `MATCH` |

---

## 三、核心字段核验状态码与终验护栏

### 1. 字段状态枚举（`STATUSES`）

| 状态码 | 含义 | 是否触发规则终验不通过 |
| --- | --- | :---: |
| `MATCH` | 基准文档与目标文档抽取归一化后一致 | 否 |
| `NEW_PLATFORM_ERR` | 目标文档（打印平台 / 新版）缺失、值不一致、大小写金额不符或后续关联条款/表格存在差异 | 是（`FAIL`） |
| `OLD_PLATFORM_DIFF` | 基准文档（打印服务商 / 旧版）未检出但目标文档检出 | 是（`FAIL`） |
| `BOTH_DIFF` | 双方均未检出该字段且未满足全覆盖豁免条件，无法判定一致 | 是（`FAIL`） |
| `XML_ONLY` | 仅辅助源存在或产品说明书双方均未抽到该特征词且覆盖不完整 | 待复测（`PENDING_RETEST`） |
| `OLD_MATCH_XML_ONLY` / `NEW_MATCH_XML_ONLY` | 历史三方对账兼容状态（单侧与参考源一致） | 待复测（`PENDING_RETEST`） |

### 2. Fail-Closed 与规则终验护栏（`final_verify.py`）

1. **全量核心字段覆盖**：终验规则护栏强制覆盖 `FIELD_KEYS` 内的全部核心字段（`policy_contract` 16 项、`product_manual` 10 项），即使前端未勾选全部字段也不会漏检核心差异。
2. **严禁 AI 覆写放行**：当任意核心字段为 `NEW_PLATFORM_ERR`、`OLD_PLATFORM_DIFF` 或双空 `BOTH_DIFF` 时，确定性规则直接裁定 `FAIL`，AI 基座建议严禁将其覆写为 `PASS` 或 `PENDING_RETEST`。
3. **覆盖度诚实性**：仅当比对结果的覆盖度满足 `is_coverage_complete_for_pass`（无未核验区域且各检测层无阻断降级）时，才允许最终判定为 `PASS`。
