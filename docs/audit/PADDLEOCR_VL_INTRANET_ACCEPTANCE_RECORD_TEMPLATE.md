# IntelliDiff × PaddleOCR-VL-1.8 公司内网现场取证与实机验收记录表（空白模板）

> **使用说明**：本记录表用于内网现场操作人员逐项记录客观实测事实并作为解除 `API_CONTRACT_VERIFIED=BLOCKED` 及后续灰度审批的签字依据。  
> **脱敏红线**：禁止在本表或附件中填入真实保单号、客户 PII、账号密码、API Token 或未脱敏保单原文；严禁提交真实保单至任何外部仓库。

---

## 一、基本信息与版本指纹核对

| 字段 | 现场填写值 |
|---|---|
| 验收记录编号（`RECORD_ID`） | `INTRANET-ACCEPT-YYYYMMDD-01` |
| 执行日期 / 时间窗口 | `YYYY-MM-DD HH:MM ~ HH:MM` |
| IntelliDiff 主机信息 | IP：`10.154.0.73` ｜ 部署目录：`[ ] /idiff  [ ] /home/ruiapp/idiff  [ ] /civs  [ ] 其他：` |
| IntelliDiff 服务托管方式与账号 | `[ ] systemd (idiff.service)  [ ] systemd (civs.service)  [ ] nohup` ｜ 运行用户： |
| IntelliDiff 候选包 Commit SHA / SHA-256 | Commit： ｜ 包 SHA-256 核对：`[ ] 一致  [ ] 不一致` |
| Nginx 关键超时与体上限 | `proxy_read_timeout=` ｜ `client_max_body_size=` |
| Paddle 模型主机信息 | IP：`10.154.0.54` ｜ 操作系统： |
| 现场执行人 / 安全复核人 / 业务负责人 | 执行人： ｜ 安全： ｜ 业务： |

---

## 二、模型机（`10.154.0.54`）宿主机规格与服务事实核查（步骤 1–3）

| 核查项 | 实测值（由 `collect_paddle_contract_evidence.py --host-only` 采集） | 备注 / 结论 |
|---|---|---|
| 实际 CPU 型号与逻辑核数 | 核数： （解决 4C8G vs 8C16G 冲突：`[ ] 4C8G  [ ] 8C16G  [ ] 其他`） | AVX：`[ ] 支持  [ ] 不支持` |
| 物理内存 / 可用内存 / Swap | Total： ｜ Avail： ｜ Swap：`[ ] 关闭  [ ] 开启（大小：）` | |
| cgroup 内存与 CPU 限额 | `memory.limit/max=` ｜ `cpu.quota/max=` ｜ `failcnt=` | |
| 实际监听地址与端口（`ss -ltnp`） | 绑定地址：`[ ] 0.0.0.0  [ ] 10.154.0.54  [ ] 127.0.0.1` ｜ 实际端口： | 是否为 8080：`[ ] 是  [ ] 否` |
| Paddle 运行栈版本 | Python： ｜ PaddlePaddle： ｜ PaddleX： ｜ PaddleOCR： | |
| 当前运行档位（`ACTIVE_PROFILE`） | `[ ] lightweight (PP-OCRv5)  [ ] vl (PaddleOCR-VL-1.8)  [ ] 未知/自定义：` | |
| 服务端是否启用鉴权 | `[ ] 无鉴权  [ ] Bearer Token  [ ] 自定义头（头名称：）` | **严禁记录真实 Token** |

---

## 三、真实 Paddle API 契约逐项对照表（步骤 4 / 6 / 7 / 8）

> **门禁规则**：以下任意关键项为「不匹配」时，必须保持 `API_CONTRACT_VERIFIED=BLOCKED`，先修正客户端再复测。

| 序号 | 核查维度 | 客户端预期（暂定契约） | 服务端实测值（来自 JSON 取证） | 匹配判定 |
|---|---|---|---|---|
| 1 | Base URL & 监听端口 | `http://10.154.0.54:<PORT>` | | `[ ] 匹配  [ ] 不匹配` |
| 2 | 健康检查路由与状态码 | `GET /health` → HTTP 200 | | `[ ] 匹配  [ ] 不匹配` |
| 3 | 健康响应档位与版本字段 | `activeProfile` / `active_profile` / `modelVersion` | | `[ ] 匹配  [ ] 不匹配` |
| 4 | 轻量 OCR 路由与方法 | `POST /ocr` | | `[ ] 匹配  [ ] 不匹配` |
| 5 | VL 推理路由与方法 | `POST /layout-parsing` | | `[ ] 匹配  [ ] 不匹配` |
| 6 | 请求 `Content-Type` | `application/json` | | `[ ] 匹配  [ ] 不匹配` |
| 7 | 文件与文档类型参数 | `file` (Base64) + `fileType` (`0=PDF, 1=Img`) | | `[ ] 匹配  [ ] 不匹配` |
| 8 | 固定控制参数 | `useDocOrientationClassify` / `useDocUnwarping` / `returnMarkdownImages` | | `[ ] 匹配  [ ] 不匹配` |
| 9 | 业务状态码字段与类型 | `errorCode` (整数 `0` 表示成功) | | `[ ] 匹配  [ ] 不匹配` |
| 10 | OCR 响应结构 | `result.ocrResults[].prunedResult.{rec_texts, rec_scores, rec_boxes}` | | `[ ] 匹配  [ ] 不匹配` |
| 11 | VL 响应结构 | `result.layoutParsingResults[].{markdown.text, prunedResult.parsing_res_list, table_res_list}` | | `[ ] 匹配  [ ] 不匹配` |
| 12 | 坐标体系 | 像素 `[x0, y0, x1, y1]`（左上原点） | | `[ ] 匹配  [ ] 不匹配` |
| 13 | 表格结构 | HTML / Markdown（是否存在结构化 rows） | | `[ ] 匹配  [ ] 不匹配` |
| 14 | 多页 PDF 支持行为 | `fileType=0` 多页返回或仅支持单页图片 | | `[ ] 匹配  [ ] 不匹配` |
| 15 | 4xx / 429 / 5xx 错误结构 | 400 / 401 / 403 / 404 / 429 / 500 / 503 | | `[ ] 匹配  [ ] 不匹配` |
| 16 | 服务端并发与超时上限 | 服务端 worker 数与内部超时配置 | | `[ ] 匹配  [ ] 不匹配` |

- **契约核验总判定**：`[ ] PASS（全部匹配，可进入步骤 9+）  [ ] BLOCKED（存在差异，须先修正客户端）`
- **取证文件存档路径（内网受控目录）**：
  - `paddle_054_host_facts.json`：
  - `paddle_054_local_contract.json`：
  - `idiff_073_remote_contract.json`：
  - `idiff_073_sample_contract.json`（如执行）：

---

## 四、内网实机验收分项清单（`IV-01` ~ `IV-14`）

| 编号 | 验收项目 | 实测结果摘要 / 耗时 / 指标 | 状态（勾选一项） |
|---|---|---|---|
| `IV-01` | `10.154.0.73 → 10.154.0.54` 单向 TCP 连通性 | RTT： ms | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-02` | Paddle HTTP `/health` 实时探活 | HTTP： ｜ 档位： | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-03` | 真实 API 契约核验与指纹生成 | 指纹： | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-04` | 轻量 PP-OCRv5 真实单页调用（`S1`） | 冷： s ｜ 热： s | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-05` | PaddleOCR-VL-1.8 真实单页推理（`S2`） | 耗时： s ｜ 峰值 RSS： MiB ｜ Swap 增量： | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-06` | 复杂文档/表格真实推理与 ROI 对照（`S3`） | 整页： s vs ROI： s | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-07` | IntelliDiff `SHADOW` 业务链路端到端调用 | 主裁决 0 变更：`[ ] 是` | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-08` | 解析结果持久化、刷新历史恢复与前端 11 态展示 | 非管理员 `probe=true` 403：`[ ] 是` | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-09` | 真实 `systemctl restart` 后跨重启 L2 缓存复用 | 重启后命中 L2 且远端调用=0：`[ ] 是` | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-10` | 异常降级、`remoteBusyUncertain` 保护与管理员 `ack-idle` 演练 | 审计日志落库：`[ ] 是` | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-11` | 脱敏双盲 GT 业务精度与性能对比（OFF vs V1 vs V2） | 样本数： ｜ 净增量： | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-12` | 原有 PDF / 多格式 / 批量核验功能零退化验证 | 批量零外调：`[ ] 是` | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-13` | 麒麟 Linux `fcntl.flock`、`0700/0600` 权限与 MySQL 并发（`verify_intranet_linux_mysql.py`） | 退出码： | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |
| `IV-14` | 全源 OFF 一键关闭与版本回滚复验（`offline-verify.sh`） | 全源 OFF 通过：`[ ] 是` | `[ ] PASS  [ ] FAIL  [ ] DEFERRED` |

---

## 五、14 天受控 `SHADOW` 灰度观察每日巡检记录（门禁 3 前置必须）

| 观察日 | 日期 | 调用总次数 | 降级/超时次数 | `remoteBusyUncertain` 次数 | 主裁决漂移数（须为 0） | 模型机 OOM/Swap 异常（须为 0） | 巡检人 |
|---|---|---|---|---|---|---|---|
| Day 1 | | | | | | | |
| Day 2 | | | | | | | |
| Day 3 | | | | | | | |
| Day 4 | | | | | | | |
| Day 5 | | | | | | | |
| Day 6 | | | | | | | |
| Day 7 | | | | | | | |
| Day 8 | | | | | | | |
| Day 9 | | | | | | | |
| Day 10 | | | | | | | |
| Day 11 | | | | | | | |
| Day 12 | | | | | | | |
| Day 13 | | | | | | | |
| Day 14 | | | | | | | |

---

## 六、阶段签字审批

- **契约核验签字（解除 `API_CONTRACT_VERIFIED=BLOCKED`）**：操作人 _____________ ｜ 复核人 _____________ ｜ 日期 _____________
- **实机验收与 14 天观察终裁签字（评估生产灰度）**：应用负责人 _____________ ｜ 运维/安全负责人 _____________ ｜ 业务质检负责人 _____________ ｜ 日期 _____________
