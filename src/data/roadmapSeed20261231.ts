import { RoadmapEntry } from '../types/roadmap';

/**
 * 2026-12-31 会话开发更新日志条目，与 DEVLOG.md 保持完全一致。
 */
export const ROADMAP_SEED_20261231: RoadmapEntry[] = [
  {
    id: 'RM-20261231-02',
    entryDate: '2026-12-31',
    title: 'Document AI V3.1：独立审计 12 项缺陷收敛、600 DPI ImageMask 低资源引擎与隔离消融验证',
    summary:
      '对 Document AI V3 在线执行链开展零信任独立审计并全量收敛 12 项 P0/P1/P2 缺陷：将视觉预筛、600 DPI 1-bit ImageMask 精确低资源比较器、已批准模板先验与 C0-C4 缓存全量接线至 orchestrator.py 在线路径；修正人为蓝色隐私遮盖事实口径（保留通用不透明矢量盖字检测）；全面加固微墨迹小数点防线、伪列增广匈牙利匹配、多数值 Decimal / 前导零标识符 / 表头单位校验、28 场景 Dev/Holdout 合成 GT 与严格隔离 A-G 消融基准。42 核心文件 0 改动、本轮离线打包按要求冻结延期。',
    category: 'engine',
    status: 'done',
    module: 'Document AI V3.1 / 独立审计 / ImageMask 性能 / 证据融合',
    highlights: [
      '新建 600 DPI 1-bit ImageMask 高精度低资源比较器（imagemask_comparator.py）：五重可见语义等价验证 → Stage 0 压缩流 SHA-256 → Stage 1 256 行分条 1-bit XOR（零 RGB 展开），捕 0.48pt 小数点较 600 DPI RGB 提速 2.28×、峰值内存降 95.85%（9.71 MB vs 234.20 MB）',
      '全量贯通 orchestrator.py 在线执行链（视觉预筛、ImageMask、已批准模板先验、C0-C4 缓存与融合上下文透传），补齐 visual_prescreen.py 微墨迹双通道与辅助 SSIM、roi_renderer/router_v2 紧凑单行 320 DPI 与同行合并、以及前端抽屉跨任务竞态保护',
      '修正人为蓝色隐私遮盖非正常业务特征的事实口径并移除专项产品逻辑（保留通用颜色无关不透明矢量盖字检测），升级伪列增广匈牙利算法消除普通 A4 误配并显式标注启发式模板复用指数',
      '加固 evidence_fusion.py 多数值逐项 Decimal、精确标识符前导零保护、畸形千分位拦截、日期三元组与表头单位强检；28 场景 Dev/Holdout 合成 GT 与严格隔离 A-G 消融（实证 E→F 降调用与 G 组表头保真+直达 L3）全通过',
    ],
    affectedPaths: [
      'backend/app/services/document_ai/imagemask_comparator.py',
      'backend/app/services/document_ai/visual_prescreen.py',
      'backend/app/services/document_ai/profiler.py',
      'backend/app/services/document_ai/roi_renderer.py',
      'backend/app/services/document_ai/router_v2.py',
      'backend/app/services/document_ai/evidence_fusion.py',
      'backend/app/services/document_ai/persistent_cache.py',
      'backend/app/services/document_ai/service.py',
      'backend/app/services/document_ai/orchestrator.py',
      'backend/app/services/document_ai/evaluation/perf_v3_benchmark.py',
      'backend/tests/test_document_ai_v31_audit_and_optimizations.py',
      'src/components/DocumentAiEvidenceDrawer.tsx',
      'docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md',
    ],
    author: '研发团队',
  },
  {
    id: 'RM-20261231-01',
    entryDate: '2026-12-31',
    title: 'Document AI V3：基准文档画像、L0/L1-B 视觉预筛、五级语义 ROI、C0-C4 多级缓存与 Decimal 证据融合',
    summary:
      '在保持 42 个受保护 PDF 核心文件 0 字节修改、0 新增离线依赖与默认关闭安全门禁的前提下，完成基于真实脱敏基准保单（48 页横版电子合同）校准的文档智能精准核验升级：建设零 PII 基准文档画像与模板漂移检测、L0 预检与 L1-B 刚体安全配准/XObject 安全提取/分块精确 SHA-256 视觉预筛、五级语义 ROI 与七阶段可逆坐标链、统一 SQLite WAL C0-C4 多级内容寻址缓存、精确 Decimal 18 项保险关键字段融合与三维状态分离，并上线前后端脱敏文档画像管理与 A-G 受控消融基准。',
    category: 'engine',
    status: 'done',
    module: 'Document AI V3 / 基准画像 / 视觉预筛 / 证据融合',
    highlights: [
      '新增零 PII 基准文档画像引擎（profiler.py）与基于真实 48 页脱敏保单的 4 项核心校准（剥离 TEXT_PRESERVE_IMAGES 提速 210×、识别共享信笺底图 vs 600 DPI 1-bit 光栅条款页、检测无线框高密现金价值表与通用不透明矢量遮挡下层文本）',
      '落地 L0 预检与 L1-B 确定性视觉预筛（visual_prescreen.py）：XObject 安全直提与可见渲染分离、受限刚体配准保留配准前后差异与非重叠区、6×8 分块精确 SHA-256 短接零像素差异条款页',
      '升级五级语义 ROI（R1-R5 表格/KV 边界吸附）与七阶段可逆坐标链（coordinate_chain.py，0/90/180/270° 与非零 CropBox 往返误差 <0.05pt，非线性形变显式 Fail-Closed）',
      '在单一 SQLite WAL 扩展统一 C0-C4 内容寻址缓存（persistent_cache.py），新增精确 Decimal 18 项保险字段校验与三维状态分离融合引擎（evidence_fusion.py），新增 5 条 RBAC 保护文档画像 API（OpenAPI 路由 119 → 124）及前端画像/融合证据展示',
    ],
    affectedPaths: [
      'backend/app/services/document_ai/profiler.py',
      'backend/app/services/document_ai/visual_prescreen.py',
      'backend/app/services/document_ai/coordinate_chain.py',
      'backend/app/services/document_ai/roi_renderer.py',
      'backend/app/services/document_ai/persistent_cache.py',
      'backend/app/services/document_ai/router_v2.py',
      'backend/app/services/document_ai/evidence_fusion.py',
      'backend/app/services/document_ai/orchestrator.py',
      'backend/app/api/v1/document_ai.py',
      'backend/app/services/rbac_policy.py',
      'src/components/DocumentAiEvidenceDrawer.tsx',
      'src/components/DocumentAiStatusPanel.tsx',
      'docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md',
    ],
    author: '研发团队',
  },
];
