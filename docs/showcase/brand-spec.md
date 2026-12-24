# 品牌资产

- 正式 Web 界面首选纯矢量 SVG 资产：
  - 完整公司 LOGO（展开态侧边栏与移动抽屉）：[rui-insurance-logo.svg](../../public/assets/rui-insurance-logo.svg)（`663×145`，`viewBox="0 0 663 145"`，内容填充 `99.3% × 95.9%`，纯离线安全矢量路径，零外部字体/图片/脚本）。
  - 独立品牌徽标（收起态 `64px` 侧边栏与 Favicon）：[rui-insurance-mark.svg](../../public/assets/rui-insurance-mark.svg)（`256×145`，`viewBox="0 0 256 145"`，内容填充 `97.9% × 95.9%`）。
- 兼容性回退资产：保留无损裁切 PNG（`rui-insurance-logo.png`、`rui-insurance-mark.png`）与历史[瑞众保险标识](../../public/assets/rui-insurance-logo.jpg)，用于不支持 SVG 的渲染环境与历史样稿/导出报告。
- 严格约束：禁止对 LOGO 施加 `mix-blend-mode`、CSS 滤镜、悬停透明度淡化、拉伸变形或擅自重绘；优先通过 `<img src="...">` 安全加载，禁止未经审计通过 `dangerouslySetInnerHTML` 注入 DOM。
- 规范来源为[项目设计系统](../../DESIGN.md)和[产品说明](../../PRODUCT.md)。样稿使用品牌资产原蓝、深海军蓝、冷白及证据标记红，延续工作台的中性色文档区分。
- 公司级独立 VI 文件与可向外分发的审批记录未随仓库提供。本次沿用当前系统已使用的标识来源。
- 样稿采用系统中文字体。正式 HTML 沿用项目中 Noto Sans SC、Noto Serif SC、Inter 的 WOFF2 分片，按演示用字嵌入相交分片，附 [OFL 许可原文](assets/font-licenses)。PPTX 使用宋体和微软雅黑等本机 Office 字体，字体文件不随 PPTX 分发。
- 始终使用本地合成样本实拍。SVG 用于说明两份文档的对应关系。
