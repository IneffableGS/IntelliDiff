import { RoadmapEntry } from '../types/roadmap';

/**
 * 2026-12-25 会话开发更新日志条目，与 DEVLOG.md 保持完全一致。
 */
export const ROADMAP_SEED_20261225: RoadmapEntry[] = [
  {
    id: 'RM-20261225-02',
    entryDate: '2026-12-25',
    title: '主干收敛与版本封存（v1.0.0-docai-off-rc1）、纯净离线重构包及 Phase 4 独立工具包封存',
    summary:
      '正式将 Document AI 独立适配层合入主干并封存 v1.0.0-docai-off-rc1（默认全关、零外调、零数据库变更、零核心引擎侵入），基于干净主干重新构建全量与增量 Linux 离线包；Phase 4 智能核验策略与无泄漏评估基准独立封存及自包含内网验收工具包，内网真机验收继续标记为待执行。',
    category: 'infra',
    status: 'done',
    module: '发布治理 / 离线交付 / 架构文档',
    highlights: [
      '完成稳定候选分支主干收敛与版本标签封存，保留完整研发历史与 Phase 4 独立评估分支及封存标签',
      '同步更新架构说明、演进路线、开发日志、工程知识库、离线部署手册与集成运维手册，明确默认关闭边界与生产启用门禁',
      '归档历史候选包并基于干净主干重新构建 Linux 全量与增量离线部署包（零新增依赖）；明确本地工程验收通过不等同于生产模型正式可用',
    ],
    affectedPaths: [
      'README.md',
      'ARCHITECTURE.md',
      'ROADMAP.md',
      'DEVLOG.md',
      'ENGINEERING_KNOWLEDGE.md',
      'docs/DEPLOY_OFFLINE_LINUX.md',
      'docs/PADDLEOCR_VL_INTEGRATION.md',
      'backend/app/services/roadmap.py',
      'backend/app/services/roadmap_seed_20261225.py',
      'src/data/roadmapSeed20261225.ts',
      'src/components/RoadmapPanel.tsx',
    ],
    author: '研发团队',
  },
  {
    id: 'RM-20261225-01',
    entryDate: '2026-12-25',
    title: 'PaddleOCR-VL-1.8 / PP-OCRv5 Document AI 独立适配层集成（默认关闭、严格安全隔离）',
    summary:
      '完成外部文档解析引擎独立适配层与全系统受控入口挂载，覆盖单并发跨进程状态治理、持久化队列与心跳租约、远端忙碌保护、4 角色权限鉴权、系统诊断面板及 PDF 对比工作台只读辅助证据抽屉，严格保持默认关闭零外调与确定性引擎唯一权威裁决。',
    category: 'feature',
    status: 'done',
    module: 'Document AI 适配层 / 系统诊断 / PDF 工作台',
    highlights: [
      '全量默认关闭且禁用批量与自动触发，关闭状态下零后台线程、零外部请求，原有 PDF 对比与批量核验能力零回归',
      '核心对比引擎、执行治理模块与既有真值基线保持零修改，零新增数据库表结构，服务端二次核查阻断批量隔离绕过',
      '完成跨平台进程与锁加固、事务异常隔离、历史任务恢复证据抽屉挂载及本地全量回归与浏览器端验证；真实内网模型联调待现场实测',
    ],
    affectedPaths: [
      'backend/app/services/document_ai/',
      'backend/app/api/v1/document_ai.py',
      'backend/app/main.py',
      'backend/app/services/pdf_compare_store.py',
      'backend/app/services/rbac_policy.py',
      'src/components/DocumentAiStatusPanel.tsx',
      'src/components/DocumentAiEvidenceDrawer.tsx',
      'src/components/SystemDiagnosticsSection.tsx',
      'src/components/RealPdfDualViewer.tsx',
      'src/App.tsx',
      'deploy/document-ai.env.example',
      'scripts/verify_document_ai_intranet.py',
    ],
    author: '研发团队',
  },
];
