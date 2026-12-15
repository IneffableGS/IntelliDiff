import React from 'react';
import { ArrowRight } from 'lucide-react';
import type { PlatformCapabilitiesResponse } from '../types/unifiedCompare';

export interface HelpCenterPanelProps {
  view: 'guide' | 'about';
  capabilities: PlatformCapabilitiesResponse;
  capabilitiesStatus: 'loading' | 'live' | 'fallback_offline' | 'denied';
  onNavigatePath: (path: string) => void;
}

const FORMAT_GUIDE_ROWS = [
  {
    name: 'PDF 对比',
    path: '/',
    inputs: 'PDF 文件',
    highlights: '文本、表格、矢量图元/印章、二维码、图像与像素热力图全链路确定性比对',
  },
  {
    name: '图片对比',
    path: '/compare/image',
    inputs: 'PNG / JPEG / BMP / TIFF / WebP',
    highlights: '并排、叠加透明度、卷帘对比与差异热力图，输出 SSIM / PSNR / MAE 指标',
  },
  {
    name: '文本对比',
    path: '/compare/text',
    inputs: '文件上传或直接粘贴',
    highlights: '严格/规范化/段落三模式、行内词/字符高亮、编码探测与块移动识别',
  },
  {
    name: '结构化数据',
    path: '/compare/structured',
    inputs: 'JSON / XML / YAML / CSV（支持直接粘贴）',
    highlights: '语义树与主键对齐、防 XXE/YAML 炸弹、严格保留 CSV 前导零与大整数精度',
  },
  {
    name: 'Markdown 对比',
    path: '/compare/markdown',
    inputs: '文件上传或直接粘贴',
    highlights: '源码层 + GFM AST 结构层 + 沙箱零 XSS 渲染预览层三层协同对比',
  },
  {
    name: '代码对比',
    path: '/compare/code',
    inputs: '11+ 语言文件上传或直接粘贴',
    highlights: '纯静态分析，Python 原生 AST 语义对比 + 多语言符号与 Token 结构比对',
  },
];

export const HelpCenterPanel: React.FC<HelpCenterPanelProps> = ({
  view,
  capabilities,
  capabilitiesStatus,
  onNavigatePath,
}) => {
  if (view === 'about') {
    return (
      <div className="space-y-6">
        <section className="space-y-1">
          <h2 className="wb-title">关于系统</h2>
          <p className="text-[13px] text-ink-600">
            瑞智核芯 • 智核比对（RZCore · IntelliDiff）多格式内容对比与差异验证平台
          </p>
        </section>

        <section className="glass-panel rounded-none p-5 sm:p-6 space-y-5">
          <div className="wb-hairline-grid grid grid-cols-1 md:grid-cols-3">
            <div className="wb-hairline-cell space-y-1">
              <div className="wb-meta">平台标识</div>
              <div className="wb-card-title text-ink-900">瑞智核芯 • 智核比对</div>
              <div className="wb-meta wb-mono text-[12px]">RZCore · IntelliDiff</div>
            </div>
            <div className="wb-hairline-cell space-y-1">
              <div className="wb-meta">统一差异协议</div>
              <div className="wb-card-title wb-mono text-ink-900">
                {capabilities.protocolVersion || 'unified-diff-protocol-v1.0'}
              </div>
              <div className="wb-meta text-[12px]">Fail-Closed 裁定与完整覆盖账本</div>
            </div>
            <div className="wb-hairline-cell space-y-1">
              <div className="wb-meta">后端引擎状态</div>
              <div className="wb-card-title text-ink-900">
                {capabilitiesStatus === 'live'
                  ? `${capabilities.engines.length} 大格式引擎在线`
                  : capabilitiesStatus === 'loading'
                    ? '探测中…'
                    : '离线默认配置'}
              </div>
              <div className="wb-meta text-[12px]">支持 Linux 内网全离线部署</div>
            </div>
          </div>

          <div className="space-y-2 text-[13.5px] text-ink-700 leading-relaxed">
            <h3 className="wb-subtitle">核心工程原则</h3>
            <ul className="list-disc pl-5 space-y-1.5">
              <li>
                <strong>Fail-Closed 裁定底线</strong>：遇到解析异常、乱码、OCR/二维码失败或覆盖不完整时，严禁输出「一致」，显式保留未检区域与人工复核提示。
              </li>
              <li>
                <strong>单一事实来源</strong>：统一多格式任务与 PDF 核验任务共用同一套底层引擎、任务表与操作审计链路，无重复计算与静默吞没差异。
              </li>
              <li>
                <strong>只读安全与内网离线</strong>：对源文档严格只读，纯静态代码分析不执行上传代码，内置安全解析防 XXE、YAML 炸弹、图像解压炸弹及 Markdown XSS。
              </li>
            </ul>
          </div>

          <div className="pt-2 flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => onNavigatePath('/guides')}
              className="wb-btn-secondary text-[13px] inline-flex items-center gap-1.5"
            >
              <span>查看实施指南</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => onNavigatePath('/roadmap')}
              className="wb-btn-secondary text-[13px] inline-flex items-center gap-1.5"
            >
              <span>查看更新日志</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <section className="space-y-1">
        <h2 className="wb-title">使用指南</h2>
        <p className="text-[13px] text-ink-600">
          快速掌握多格式内容对比、保险业务专项核验、任务恢复与常用快捷键。
        </p>
      </section>

      {/* Quick Start 3 Steps */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-4">
        <h3 className="wb-subtitle">三步完成内容对比</h3>
        <div className="wb-hairline-grid grid grid-cols-1 md:grid-cols-3">
          <div className="wb-hairline-cell space-y-1.5">
            <div className="wb-mono text-[12px] text-brand-700 font-semibold">01 · 选择入口</div>
            <div className="wb-card-title text-ink-900">新建对比或进入专业工作台</div>
            <p className="wb-meta text-[13px]">
              点击左侧「＋ 新建对比」自动识别格式，或直接进入 PDF、图片、文本、结构化数据、Markdown、代码等锁定工作台。
            </p>
          </div>
          <div className="wb-hairline-cell space-y-1.5">
            <div className="wb-mono text-[12px] text-brand-700 font-semibold">02 · 上传或直接粘贴</div>
            <div className="wb-card-title text-ink-900">文件拖拽与免建文件粘贴</div>
            <p className="wb-meta text-[13px]">
              文本、JSON/XML/YAML/CSV、Markdown 与代码均支持「直接粘贴」与一键「互换基准/目标」，系统自动记忆常用比对参数。
            </p>
          </div>
          <div className="wb-hairline-cell space-y-1.5">
            <div className="wb-mono text-[12px] text-brand-700 font-semibold">03 · 定位复核与沉淀</div>
            <div className="wb-card-title text-ink-900">证据定位、任务恢复与台账归档</div>
            <p className="wb-meta text-[13px]">
              在右侧差异检查器逐条复核并导出报告；随时在「任务中心」恢复历史任务，或在「业务核验」归档至验收台账。
            </p>
          </div>
        </div>
      </section>

      {/* Supported Formats Matrix */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-3.5">
        <h3 className="wb-subtitle">支持格式与专业工作台</h3>
        <div className="overflow-x-auto border border-border-subtle">
          <table className="wb-table w-full text-left border-collapse text-[13px]">
            <thead>
              <tr className="border-b border-border-strong bg-surface-2/70 text-[12.5px] text-ink-600">
                <th className="py-2.5 px-3.5 font-semibold">工作台</th>
                <th className="py-2.5 px-3.5 font-semibold">输入方式</th>
                <th className="py-2.5 px-3.5 font-semibold">核心能力</th>
                <th className="py-2.5 px-3.5 font-semibold text-right">快捷入口</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {FORMAT_GUIDE_ROWS.map((row) => (
                <tr key={row.name} className="hover:bg-brand-50/30">
                  <td className="py-2.5 px-3.5 font-semibold text-ink-900 whitespace-nowrap">
                    {row.name}
                  </td>
                  <td className="py-2.5 px-3.5 text-ink-600 whitespace-nowrap">{row.inputs}</td>
                  <td className="py-2.5 px-3.5 text-ink-700">{row.highlights}</td>
                  <td className="py-2.5 px-3.5 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onNavigatePath(row.path)}
                      className="text-brand-700 hover:underline text-[12.5px] font-medium"
                    >
                      前往
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Keyboard Shortcuts */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-3">
        <h3 className="wb-subtitle">常用键盘快捷键</h3>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-[13px]">
          <div className="wb-glass-well p-3.5 flex items-center justify-between">
            <span className="text-ink-700">展开 / 收起左侧导航栏</span>
            <kbd className="wb-kbd">[</kbd>
          </div>
          <div className="wb-glass-well p-3.5 flex items-center justify-between">
            <span className="text-ink-700">打开全局快速跳转面板</span>
            <kbd className="wb-kbd">Ctrl+K</kbd>
          </div>
          <div className="wb-glass-well p-3.5 flex items-center justify-between">
            <span className="text-ink-700">保存系统设置变更</span>
            <kbd className="wb-kbd">Ctrl+S</kbd>
          </div>
        </div>
      </section>
    </div>
  );
};
