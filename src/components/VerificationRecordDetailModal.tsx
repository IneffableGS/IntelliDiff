import React from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  Cpu,
  Download,
  Edit3,
  Image as ImageIcon,
  Loader2,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-react';
import {
  QuickExemptDraft,
  RoundComparisonResult,
  VerificationRecord,
  VerificationVerdict,
} from '../types/contract';
import { DOCUMENT_TYPE_LABELS } from '../utils/pdfCompareHelpers';
import { downloadRecordsExport, evidenceImageUrl } from '../utils/api';
import { CtaArrowButton } from './CtaArrowButton';
import { QuickExemptControl } from './QuickExemptControl';
import {
  exportRecordMarkdown,
  getModeLabel,
  getSourceBadge,
  getVerdictBadge,
  getVerifyEngineBadge,
  renderStatusLabel,
} from './verificationRecordHelpers';

export interface VerificationRecordDetailModalProps {
  selectedRecord: VerificationRecord | null;
  closeDetail: () => void;
  editingId: string | null;
  setEditingId: (id: string | null) => void;
  startEditing: (rec: VerificationRecord) => void;
  editVerdict: VerificationVerdict;
  setEditVerdict: (v: VerificationVerdict) => void;
  editReviewer: string;
  setEditReviewer: (v: string) => void;
  editNotes: string;
  setEditNotes: (v: string) => void;
  handleSaveEdit: (id: string) => Promise<void>;
  saving: boolean;
  deletingId: string | null;
  handleDelete: (id: string) => Promise<void>;
  restoringId: string | null;
  handleRestore: (id: string) => Promise<void>;
  onRestoreRecord?: (id: string) => Promise<void>;
  roundDiff: RoundComparisonResult | null;
  roundDiffLoading: boolean;
  showExemptedDetail: boolean;
  setShowExemptedDetail: React.Dispatch<React.SetStateAction<boolean>>;
  onQuickExempt?: (draft: QuickExemptDraft) => Promise<void>;
  handleQuickExemptWithRefresh: (draft: QuickExemptDraft) => Promise<void>;
  lightboxImage: { src: string; title: string } | null;
  setLightboxImage: (img: { src: string; title: string } | null) => void;
  setSelectedId: (id: string | null) => void;
}

export const VerificationRecordDetailModal: React.FC<VerificationRecordDetailModalProps> = ({
  selectedRecord,
  closeDetail,
  editingId,
  setEditingId,
  startEditing,
  editVerdict,
  setEditVerdict,
  editReviewer,
  setEditReviewer,
  editNotes,
  setEditNotes,
  handleSaveEdit,
  saving,
  deletingId,
  handleDelete,
  restoringId,
  handleRestore,
  onRestoreRecord,
  roundDiff,
  roundDiffLoading,
  showExemptedDetail,
  setShowExemptedDetail,
  onQuickExempt,
  handleQuickExemptWithRefresh,
  lightboxImage,
  setLightboxImage,
  setSelectedId,
}) => {
  return (
    <>
      {selectedRecord &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            className="fixed inset-0 z-50 wb-glass-backdrop flex items-center justify-center p-4"
            role="dialog"
            aria-modal="true"
            aria-label="验证记录详情"
            onClick={closeDetail}
          >
          <div
            className="wb-glass-modal text-ink-800 w-full max-w-4xl max-h-[85vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-6 sm:px-7 py-5 border-b border-border-strong/75 flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="wb-data text-[17px] font-semibold text-ink-900">
                    {selectedRecord.documentKey || selectedRecord.policyNo || selectedRecord.id}
                  </span>
                  {selectedRecord.documentType && (
                    <span className="wb-badge wb-badge-brand">
                      {DOCUMENT_TYPE_LABELS[selectedRecord.documentType] || selectedRecord.documentType}
                    </span>
                  )}
                  <span className="wb-badge wb-badge-brand wb-num">
                    第 {selectedRecord.roundNo ?? 1} 轮复测
                  </span>
                  <span className="wb-mono text-ink-500 truncate">{selectedRecord.id}</span>
                  {getSourceBadge(selectedRecord.source)}
                  {getVerifyEngineBadge(selectedRecord.verifyEngine)}
                  {getVerdictBadge(selectedRecord.verdict)}
                  <span className="wb-badge wb-badge-brand">
                    {getModeLabel(selectedRecord.mode).label}
                  </span>
                </div>
                <p className="wb-meta wb-num mt-1">
                  创建: {new Date(selectedRecord.createdAt).toLocaleString('zh-CN')} ·
                  更新: {new Date(selectedRecord.updatedAt).toLocaleString('zh-CN')}
                  {selectedRecord.deletedAt
                    ? ` · 已软删除 (${selectedRecord.deletedBy || '未署名'})`
                    : ''}
                </p>
              </div>

              <div className="flex items-center gap-1.5 flex-wrap">
                <button
                  type="button"
                  onClick={() => void downloadRecordsExport([selectedRecord.id], 'zip')}
                  className="wb-btn-secondary"
                  title="下载带局部截图与明细表的 ZIP 归档包"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>图文 ZIP</span>
                </button>
                <button
                  type="button"
                  onClick={() => void downloadRecordsExport([selectedRecord.id], 'html')}
                  className="wb-btn-ghost"
                  title="下载可离线浏览的带图 HTML 报告"
                >
                  <span>HTML 报告</span>
                </button>
                <button
                  type="button"
                  onClick={() => exportRecordMarkdown(selectedRecord)}
                  className="wb-btn-ghost"
                >
                  <span>MD</span>
                </button>
                {selectedRecord.deletedAt && onRestoreRecord ? (
                  <button
                    type="button"
                    disabled={restoringId === selectedRecord.id}
                    onClick={() => void handleRestore(selectedRecord.id)}
                    className="wb-btn-primary"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    <span>{restoringId === selectedRecord.id ? '恢复中…' : '恢复记录'}</span>
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => startEditing(selectedRecord)}
                      className="wb-btn-secondary"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>更新结论</span>
                    </button>
                    <button
                      type="button"
                      disabled={deletingId === selectedRecord.id}
                      onClick={() => handleDelete(selectedRecord.id)}
                      className="wb-btn-danger"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>删除</span>
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={closeDetail}
                  className="wb-btn-ghost"
                  aria-label="关闭详情"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {selectedRecord.verifyEngine === 'local_ocr_preview' && (
              <div
                role="alert"
                className="mx-5 sm:mx-6 mt-4 flex items-start gap-2 rounded-[3px] border border-warning-line bg-warning-soft px-3.5 py-2.5 text-[13px] font-medium text-warning"
              >
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>
                  <strong>仅本地 OCR 预览，不作为双版本一致结论</strong>
                  ：该记录包含纯图片页在浏览器内执行的 Tesseract 本地 OCR 结果，请结合人工核验或配置 AI 基座平台复核后再作上线裁定。
                </span>
              </div>
            )}

            <div className="p-6 sm:p-7 space-y-6 overflow-y-auto">
              {editingId === selectedRecord.id && (
                <div className="wb-glass-well p-4 space-y-3">
                  <div className="wb-subtitle">编辑审核结论与备注</div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <select
                      value={editVerdict}
                      onChange={(e) =>
                        setEditVerdict(e.target.value as VerificationVerdict)
                      }
                      className="wb-input"
                    >
                      <option value="PASS">PASS (校验通过)</option>
                      <option value="FAIL">FAIL (存在差异)</option>
                      <option value="PENDING_RETEST">
                        PENDING_RETEST (待复测)
                      </option>
                    </select>
                    <input
                      type="text"
                      value={editReviewer}
                      onChange={(e) => setEditReviewer(e.target.value)}
                      placeholder="审核人"
                      className="wb-input"
                    />
                  </div>
                  <textarea
                    rows={2}
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                    className="wb-input w-full"
                    placeholder="审核备注..."
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingId(null)}
                      className="wb-btn-secondary"
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      onClick={() => handleSaveEdit(selectedRecord.id)}
                      className="wb-btn-primary"
                    >
                      保存更新
                    </button>
                  </div>
                </div>
              )}

              <div className="wb-glass-well grid grid-cols-1 sm:grid-cols-2 gap-3 p-4 wb-meta">
                <div>
                  <span className="text-ink-600">审核人员: </span>
                  <span className="text-ink-900">{selectedRecord.reviewer}</span>
                </div>
                <div>
                  <span className="text-ink-600">数据来源: </span>
                  <span className="text-ink-900">{selectedRecord.source === 'BATCH_S3' ? '批量核验' : '手工核验'}</span>
                </div>
                <div>
                  <span className="text-ink-600">基准文档: </span>
                  <span className="wb-data text-ink-900 break-all">
                    {selectedRecord.oldPdfFileName
                      ? `${selectedRecord.oldPdfFileName} (${selectedRecord.oldPdfPageCount}P)`
                      : '未上传'}
                  </span>
                </div>
                <div>
                  <span className="text-ink-600">目标文档: </span>
                  <span className="wb-data text-ink-900 break-all">
                    {selectedRecord.newPdfFileName
                      ? `${selectedRecord.newPdfFileName} (${selectedRecord.newPdfPageCount}P)`
                      : '未上传'}
                  </span>
                </div>
                <div className="sm:col-span-2 flex items-center gap-1.5 flex-wrap">
                  <Cpu className="w-3.5 h-3.5 text-brand-600" />
                  <span className="text-ink-600">国产视觉大模型记录:</span>
                  {selectedRecord.visionModelsUsed.length > 0 ? (
                    selectedRecord.visionModelsUsed.map((m) => (
                      <span key={m} className="wb-badge wb-badge-brand wb-data">
                        {m}
                      </span>
                    ))
                  ) : (
                    <span>仅PDF矢量层全量解析（未触发图片OCR）</span>
                  )}
                </div>
                {selectedRecord.notes && (
                  <div className="sm:col-span-2 rounded-none bg-surface-0/36 backdrop-blur-sm border border-border-subtle p-2.5 text-ink-700">
                    <strong className="text-ink-900">备注说明：</strong>
                    {selectedRecord.notes}
                  </div>
                )}
              </div>

              {/* 多轮复测追踪与上一轮差异闭合对比 */}
              {roundDiffLoading ? (
                <div className="wb-glass-well px-3.5 py-2 text-[12px] text-ink-600 flex items-center gap-2">
                  <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-600" />
                  <span>正在比对历史复测轮次变化…</span>
                </div>
              ) : (
                roundDiff &&
                roundDiff.historyRounds.length > 1 && (
                  <div className="wb-glass-well p-4 space-y-3" aria-label="多轮复测对比">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="wb-subtitle text-[14px]">
                        同文档多轮复测串联（共 {roundDiff.historyRounds.length} 轮）
                      </span>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {roundDiff.historyRounds.map((hr) => (
                          <button
                            key={hr.id}
                            type="button"
                            onClick={() => setSelectedId(hr.id)}
                            className={
                              hr.id === selectedRecord.id
                                ? 'wb-chip wb-chip-active wb-num'
                                : 'wb-chip wb-num'
                            }
                          >
                            第 {hr.roundNo} 轮 ({hr.verdict})
                          </button>
                        ))}
                      </div>
                    </div>

                    {roundDiff.previousRoundNo != null && (
                      <div className="space-y-2 border-t border-border-subtle pt-2.5 text-[12px]">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="wb-meta">
                            相对第 <strong className="wb-num">{roundDiff.previousRoundNo}</strong> 轮演化：
                          </span>
                          <span className="wb-badge wb-badge-success wb-num">
                            已复测关闭 {roundDiff.fixed.length}
                          </span>
                          <span className="wb-badge wb-badge-danger wb-num">
                            仍未修复 {roundDiff.persisting.length}
                          </span>
                          <span className="wb-badge wb-badge-warning wb-num">
                            本轮新增 {roundDiff.new.length}
                          </span>
                          {roundDiff.exempted.length > 0 && (
                            <span className="wb-badge wb-num">
                              已豁免 {roundDiff.exempted.length}
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {roundDiff.fixed.map((d) => (
                            <span key={`fix-${d.signature}`} className="wb-badge wb-badge-success">
                              ✓ 已复测关闭：{d.label}
                            </span>
                          ))}
                          {roundDiff.persisting.map((d) => (
                            <span key={`per-${d.signature}`} className="wb-badge wb-badge-danger">
                              • 仍未修复：{d.label}
                            </span>
                          ))}
                          {roundDiff.new.map((d) => (
                            <span key={`new-${d.signature}`} className="wb-badge wb-badge-warning">
                              + 本轮新增：{d.label}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )
              )}

              <div className="wb-glass-card overflow-hidden">
                <div className="px-4 py-3 border-b border-border-subtle flex items-center justify-between gap-2">
                  <span className="wb-subtitle">
                    核对快照字段明细 (<span className="wb-num">{selectedRecord.checksSnapshot.length}</span> 项)
                  </span>
                  <span className="wb-data text-ink-600">
                    页覆盖: {selectedRecord.stats.recognizedPages} /{' '}
                    {selectedRecord.stats.totalPages} 页
                  </span>
                </div>
                <div className="overflow-x-auto max-h-96">
                  <table className="wb-table w-full text-left">
                    <thead>
                      <tr>
                        <th>字段</th>
                        <th>旧 PDF</th>
                        <th>新 PDF</th>
                        <th>状态与操作</th>
                        <th>缺陷现场截图</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedRecord.checksSnapshot.map((chk) => {
                        const badge = renderStatusLabel(
                          chk.status,
                          chk.oldPdfValue,
                          chk.newPdfValue
                        );
                        const isExempt = Boolean(chk.exempted);
                        const isDiff = !isExempt && chk.status !== 'MATCH';
                        const oldUrl = evidenceImageUrl(chk.evidenceOldPath);
                        const newUrl = evidenceImageUrl(chk.evidenceNewPath);
                        return (
                          <tr key={chk.fieldKey}>
                            <td className="font-medium text-ink-900">
                              {chk.fieldLabel}
                            </td>
                            <td className="wb-data text-ink-900 break-all max-w-[160px]">
                              {chk.oldPdfValue || '-'}
                            </td>
                            <td className={`wb-data break-all max-w-[160px] ${isDiff ? 'text-danger font-semibold' : 'text-ink-900'}`}>
                              {chk.newPdfValue || '-'}
                            </td>
                            <td>
                              <div className="flex flex-wrap items-center gap-1.5">
                                {isExempt ? (
                                  <span className="wb-badge" title={chk.exemptReason || ''}>
                                    已豁免 · {chk.exemptRuleName || '白名单'}
                                  </span>
                                ) : (
                                  <span
                                    className={`inline-block rounded px-1.5 py-0.5 text-[13px] font-medium ${badge.cls}`}
                                  >
                                    {badge.text}
                                  </span>
                                )}
                                {isDiff && onQuickExempt && (
                                  <QuickExemptControl
                                    draft={{
                                      name: `字段豁免 · ${chk.fieldLabel}`,
                                      ruleType: 'field',
                                      templatePrefix: selectedRecord.productName || '',
                                      fieldKey: chk.fieldKey,
                                      reason: `忽略字段 ${chk.fieldLabel} (${chk.fieldKey}) 差异`,
                                    }}
                                    onSubmit={handleQuickExemptWithRefresh}
                                    compact
                                  />
                                )}
                              </div>
                            </td>
                            <td>
                              {oldUrl || newUrl ? (
                                <div className="flex items-center gap-1.5">
                                  {oldUrl && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setLightboxImage({
                                          src: oldUrl,
                                          title: `${selectedRecord.policyNo} · ${chk.fieldLabel}（旧版现场）`,
                                        })
                                      }
                                      className="rounded border border-border-strong overflow-hidden hover:ring-2 hover:ring-brand-600"
                                      title="点击放大查看旧版截图"
                                    >
                                      <img
                                        src={oldUrl}
                                        alt={`${chk.fieldLabel}旧版局部`}
                                        className="h-10 w-16 object-cover"
                                      />
                                    </button>
                                  )}
                                  {newUrl && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setLightboxImage({
                                          src: newUrl,
                                          title: `${selectedRecord.policyNo} · ${chk.fieldLabel}（新版现场）`,
                                        })
                                      }
                                      className="rounded border border-danger-line overflow-hidden hover:ring-2 hover:ring-brand-600"
                                      title="点击放大查看新版截图"
                                    >
                                      <img
                                        src={newUrl}
                                        alt={`${chk.fieldLabel}新版局部`}
                                        className="h-10 w-16 object-cover"
                                      />
                                    </button>
                                  )}
                                </div>
                              ) : (
                                <span className="wb-meta">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {(selectedRecord.compareDiffsSnapshot?.length ?? 0) > 0 && (() => {
                const allEngineDiffs = selectedRecord.compareDiffsSnapshot || [];
                const activeDiffs = allEngineDiffs.filter((d) => !d.exempted);
                const exemptDiffs = allEngineDiffs.filter((d) => Boolean(d.exempted));
                return (
                  <div className="space-y-2.5">
                    <div className="wb-glass-card overflow-hidden">
                      <div className="px-4 py-3 border-b border-border-subtle flex items-center justify-between gap-2">
                        <span className="wb-subtitle flex items-center gap-1.5">
                          <ImageIcon className="w-4 h-4 text-brand-600" />
                          <span>
                            引擎缺陷与固化局部截图（有效 <span className="wb-num">{activeDiffs.length}</span> 项）
                          </span>
                        </span>
                        <span className="wb-meta">缺陷截图长期留存</span>
                      </div>
                      {activeDiffs.length === 0 ? (
                        <div className="p-4 wb-meta">有效引擎差异已全部通过白名单豁免或清零。</div>
                      ) : (
                        <div className="divide-y divide-border-subtle">
                          {activeDiffs.map((ed) => {
                            const oldUrl = evidenceImageUrl(ed.evidenceOldPath);
                            const newUrl = evidenceImageUrl(ed.evidenceNewPath);
                            const box = ed.newBBox || ed.oldBBox;
                            const page = ed.newPage ?? ed.oldPage ?? 1;
                            return (
                              <div key={ed.id} className="p-4 space-y-2.5 text-[13px]">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="wb-badge wb-badge-danger">{ed.diffType}</span>
                                    <span className="wb-data text-ink-900">
                                      {ed.fieldLabel || `旧P.${ed.oldPage ?? '-'} / 新P.${ed.newPage ?? '-'}`}
                                    </span>
                                  </div>
                                  {onQuickExempt && (
                                    <QuickExemptControl
                                      draft={
                                        box
                                          ? {
                                              name: `P.${page} 区域豁免`,
                                              ruleType: 'region',
                                              templatePrefix: selectedRecord.productName || '',
                                              page,
                                              x1: Number(Math.max(0, box.x / 100).toFixed(4)),
                                              y1: Number(Math.max(0, box.y / 100).toFixed(4)),
                                              x2: Number(Math.min(1, (box.x + Math.max(box.w, 1)) / 100).toFixed(4)),
                                              y2: Number(Math.min(1, (box.y + Math.max(box.h, 1)) / 100).toFixed(4)),
                                              tolerance: 1,
                                              reason: `台账详情快捷豁免 (${ed.diffType})`,
                                            }
                                          : {
                                              name: `字段/文本豁免`,
                                              ruleType: 'field',
                                              templatePrefix: selectedRecord.productName || '',
                                              fieldKey: (ed.oldText || ed.newText || ed.diffType).slice(0, 60),
                                              reason: `台账详情快捷豁免`,
                                            }
                                      }
                                      onSubmit={handleQuickExemptWithRefresh}
                                      compact
                                    />
                                  )}
                                </div>
                                {(ed.oldText || ed.newText) && (
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[13px]">
                                    <div className="wb-glass-well px-3.5 py-2.5 break-all">
                                      <span className="wb-meta text-[12.5px] block mb-0.5">旧版内容</span>
                                      <span className="wb-data">{ed.oldText || '—'}</span>
                                    </div>
                                    <div className="rounded-none border border-danger-line bg-danger-soft/80 px-3.5 py-2.5 break-all text-danger">
                                      <span className="text-[12.5px] block mb-0.5">新版内容</span>
                                      <span className="wb-data">{ed.newText || '—'}</span>
                                    </div>
                                  </div>
                                )}
                                {(oldUrl || newUrl) && (
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                    <div className="space-y-1">
                                      <span className="wb-meta block">旧版局部对比截图 (P.{ed.oldPage ?? '-'})</span>
                                      {oldUrl ? (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setLightboxImage({
                                              src: oldUrl,
                                              title: `${selectedRecord.policyNo} · 旧版局部截图 (P.${ed.oldPage ?? '-'})`,
                                            })
                                          }
                                          className="block w-full rounded-none border border-border-strong overflow-hidden hover:ring-2 hover:ring-brand-600 bg-surface-0"
                                        >
                                          <img src={oldUrl} alt="旧版局部缺陷截图" className="w-full max-h-44 object-contain" />
                                        </button>
                                      ) : (
                                        <div className="wb-glass-well px-3 py-4 text-center wb-meta">无旧版局部截图</div>
                                      )}
                                    </div>
                                    <div className="space-y-1">
                                      <span className="wb-meta block">新版局部对比截图 (P.{ed.newPage ?? '-'})</span>
                                      {newUrl ? (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setLightboxImage({
                                              src: newUrl,
                                              title: `${selectedRecord.policyNo} · 新版局部截图 (P.${ed.newPage ?? '-'})`,
                                            })
                                          }
                                          className="block w-full rounded-none border border-danger-line overflow-hidden hover:ring-2 hover:ring-brand-600 bg-surface-0"
                                        >
                                          <img src={newUrl} alt="新版局部缺陷截图" className="w-full max-h-44 object-contain" />
                                        </button>
                                      ) : (
                                        <div className="wb-glass-well px-3 py-4 text-center wb-meta">无新版局部截图</div>
                                      )}
                                    </div>
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>

                    {exemptDiffs.length > 0 && (
                      <div className="wb-glass-well overflow-hidden">
                        <button
                          type="button"
                          onClick={() => setShowExemptedDetail((s) => !s)}
                          className="w-full px-4 py-2.5 flex items-center justify-between text-[13px] text-ink-700"
                        >
                          <span>已豁免差异（{exemptDiffs.length} 项，不计入阻断裁定）</span>
                          <span className="wb-meta text-brand-700">
                            {showExemptedDetail ? '收起' : '展开审计'}
                          </span>
                        </button>
                        {showExemptedDetail && (
                          <div className="border-t border-border-subtle divide-y divide-border-subtle p-3 space-y-2 text-[12px]">
                            {exemptDiffs.map((ed) => (
                              <div key={ed.id} className="pt-2 first:pt-0">
                                <span className="wb-badge mr-2">已豁免 · {ed.exemptRuleName || '白名单'}</span>
                                <span className="wb-meta">{ed.exemptReason}</span>
                                <div className="wb-data text-ink-600 mt-0.5">
                                  旧：{ed.oldText || '—'} ｜ 新：{ed.newText || '—'}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>

            <div className="px-6 sm:px-7 py-3.5 border-t border-border-strong/75 flex flex-wrap items-center justify-between gap-3 bg-surface-0/22">
              <span className="wb-meta wb-num text-[12.5px]">
                记录 ID：{selectedRecord.id} · 可导出带内嵌截图的离线 HTML 报告归档
              </span>
              <CtaArrowButton
                label="导出离线报告"
                onClick={() => void downloadRecordsExport([selectedRecord.id], 'html')}
              />
            </div>
          </div>
        </div>,
          document.body
        )}

      {lightboxImage &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            className="fixed inset-0 z-[60] wb-glass-backdrop flex items-center justify-center p-4"
            role="dialog"
            aria-modal="true"
            aria-label="局部截图放大预览"
            onClick={() => setLightboxImage(null)}
          >
            <div
              className="wb-glass-modal max-w-3xl w-full p-4 space-y-3"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="wb-subtitle text-[15px]">{lightboxImage.title}</span>
                <button
                  type="button"
                  onClick={() => setLightboxImage(null)}
                  className="wb-btn-ghost"
                  aria-label="关闭预览"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
              <div className="rounded-none border border-border-subtle bg-surface-0 p-2 max-h-[75vh] overflow-auto">
                <img
                  src={lightboxImage.src}
                  alt={lightboxImage.title}
                  className="w-full h-auto object-contain mx-auto"
                />
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  );
};
