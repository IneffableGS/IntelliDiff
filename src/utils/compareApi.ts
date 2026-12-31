import { apiJson } from './api';
import type { PdfCompareTask } from '../types/pdfCompare';
import type {
  FormatDetectResponse,
  PlatformCapabilitiesResponse,
  UnifiedComparisonResult,
  UnifiedReviewStatus,
  UnifiedTaskSummaryItem,
} from '../types/unifiedCompare';

export interface CancelCompareTaskResponse {
  task?: UnifiedComparisonResult;
  leaseCancel?: Record<string, unknown>;
}

export interface CancelPdfCompareTaskResponse {
  task?: PdfCompareTask;
  leaseCancel?: Record<string, unknown>;
}

interface ApiEnvelope<T> {
  data?: T;
  error?: { code?: string; message?: string };
}

function extractErr(res: Response, body: ApiEnvelope<unknown>, fallback: string): string {
  return body?.error?.message || `${fallback} (HTTP ${res.status})`;
}

export async function fetchCompareCapabilities(): Promise<PlatformCapabilitiesResponse> {
  const { response, data } = await apiJson<ApiEnvelope<PlatformCapabilitiesResponse>>('/api/v1/compare/capabilities');
  if (!response.ok || !data?.data) {
    throw new Error(extractErr(response, data, '获取平台对比能力清单失败'));
  }
  return data.data;
}

export async function detectCompareFiles(
  baselineFile: File,
  targetFile?: File | null,
  formatOverride?: string
): Promise<FormatDetectResponse> {
  const fd = new FormData();
  fd.append('baselineFile', baselineFile);
  if (targetFile) fd.append('targetFile', targetFile);
  if (formatOverride && formatOverride !== 'auto') fd.append('formatOverride', formatOverride);

  const { response, data } = await apiJson<ApiEnvelope<FormatDetectResponse>>('/api/v1/compare/detect', {
    method: 'POST',
    body: fd,
  });
  if (!response.ok || !data?.data) {
    throw new Error(extractErr(response, data, '文件格式识别失败'));
  }
  return data.data;
}

export async function createCompareTask(params: {
  baselineFile: File;
  targetFile: File;
  compareMode?: string;
  formatOverride?: string;
  engineId?: string;
  options?: Record<string, unknown>;
  async?: boolean;
  signal?: AbortSignal;
}): Promise<UnifiedComparisonResult> {
  const fd = new FormData();
  fd.append('baselineFile', params.baselineFile);
  fd.append('targetFile', params.targetFile);
  if (params.compareMode) fd.append('compareMode', params.compareMode);
  if (params.formatOverride && params.formatOverride !== 'auto') {
    fd.append('formatOverride', params.formatOverride);
  }
  if (params.engineId) fd.append('engineId', params.engineId);
  if (params.options && Object.keys(params.options).length > 0) {
    fd.append('optionsJson', JSON.stringify(params.options));
  }

  const endpoint = params.async ? '/api/v1/compare/tasks?async=true' : '/api/v1/compare/tasks';
  const { response, data } = await apiJson<ApiEnvelope<{ task: UnifiedComparisonResult }>>(endpoint, {
    method: 'POST',
    body: fd,
    signal: params.signal,
  });
  if (!response.ok || !data?.data?.task) {
    throw new Error(extractErr(response, data, '创建多格式对比任务失败'));
  }
  return data.data.task;
}

export async function listCompareTasks(params?: {
  limit?: number;
  formatFamily?: string;
  status?: string;
}): Promise<UnifiedTaskSummaryItem[]> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set('limit', String(params.limit));
  if (params?.formatFamily) qs.set('formatFamily', params.formatFamily);
  if (params?.status) qs.set('status', params.status);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const { response, data } = await apiJson<ApiEnvelope<{ tasks: UnifiedTaskSummaryItem[] }>>(`/api/v1/compare/tasks${query}`);
  if (!response.ok || !data?.data) {
    throw new Error(extractErr(response, data, '获取对比任务列表失败'));
  }
  return data.data.tasks || [];
}

export async function getCompareTask(
  taskId: string,
  signal?: AbortSignal
): Promise<UnifiedComparisonResult> {
  const { response, data } = await apiJson<ApiEnvelope<{ task: UnifiedComparisonResult }>>(
    `/api/v1/compare/tasks/${encodeURIComponent(taskId)}`,
    signal ? { signal } : undefined
  );
  if (!response.ok || !data?.data?.task) {
    throw new Error(extractErr(response, data, '获取对比任务详情失败'));
  }
  return data.data.task;
}

export async function reviewCompareDiff(
  taskId: string,
  diffId: string,
  status: UnifiedReviewStatus,
  note: string
): Promise<UnifiedComparisonResult> {
  const { response, data } = await apiJson<ApiEnvelope<{ task: UnifiedComparisonResult }>>(
    `/api/v1/compare/tasks/${encodeURIComponent(taskId)}/diffs/${encodeURIComponent(diffId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status, note }),
    }
  );
  if (!response.ok || !data?.data?.task) {
    throw new Error(extractErr(response, data, '提交差异复核状态失败'));
  }
  return data.data.task;
}

export async function cancelCompareTask(taskId: string): Promise<CancelCompareTaskResponse> {
  const { response, data } = await apiJson<ApiEnvelope<CancelCompareTaskResponse>>(
    `/api/v1/compare/tasks/${encodeURIComponent(taskId)}/cancel`,
    { method: 'POST' }
  );
  if (!response.ok) {
    throw new Error(extractErr(response, data, '取消对比任务失败'));
  }
  return data?.data || {};
}

export async function cancelPdfCompareTask(taskId: string): Promise<CancelPdfCompareTaskResponse> {
  const { response, data } = await apiJson<ApiEnvelope<CancelPdfCompareTaskResponse>>(
    `/api/v1/pdf-compare/tasks/${encodeURIComponent(taskId)}/cancel`,
    { method: 'POST' }
  );
  if (!response.ok) {
    throw new Error(extractErr(response, data, '停止 PDF 对比任务失败'));
  }
  return data?.data || {};
}
