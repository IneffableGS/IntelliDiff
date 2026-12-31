import type {
  DocumentAICircuitBreakerSnapshot,
  DocumentAIConfigPublic,
  DocumentAIHealthSnapshot,
  DocumentAILimiterSnapshot,
} from '../types/documentAi';

export function formatDocumentAiProfileLabel(profile?: string | null): string {
  if (profile === 'vl') return 'PaddleOCR-VL-1.8（/layout-parsing）';
  if (profile === 'lightweight') return 'PP-OCRv5 轻量档位（/ocr）';
  return '未知档位';
}

export interface ResolvedDocumentAiReadiness {
  code:
    | 'disabled'
    | 'unconfigured'
    | 'remote_uncertain'
    | 'circuit_open'
    | 'unreachable'
    | 'unhealthy'
    | 'profile_mismatch'
    | 'profile_unknown'
    | 'busy'
    | 'ready_unverified_contract'
    | 'ready';
  label: string;
  tone: 'neutral' | 'success' | 'warning' | 'danger';
  detail: string;
}

/**
 * Pure state-derivation helper (DEF-08): NEVER equates HTTP 200 or `/health` reachable
 * directly with model readiness; explicitly separates all governance, profile & contract states.
 */
export function resolveDocumentAiReadiness(
  cfg?: DocumentAIConfigPublic,
  health?: DocumentAIHealthSnapshot,
  cb?: DocumentAICircuitBreakerSnapshot,
  limiter?: DocumentAILimiterSnapshot
): ResolvedDocumentAiReadiness {
  if (!cfg?.enabled) {
    return {
      code: 'disabled',
      label: 'Document AI 未启用（OFF）',
      tone: 'neutral',
      detail: '默认关闭，零外部模型请求。',
    };
  }
  if (!cfg.configured) {
    return {
      code: 'unconfigured',
      label: '服务未配置',
      tone: 'warning',
      detail: '尚未配置远端模型服务地址（DOCUMENT_AI_BASE_URL）。',
    };
  }
  if (limiter?.stateIntegrityError || limiter?.remoteBusyUncertain) {
    return {
      code: 'remote_uncertain',
      label: limiter?.stateIntegrityError ? '状态文件异常（Fail-Closed）' : '远端推理状态不确定（已阻断）',
      tone: 'danger',
      detail: limiter?.stateIntegrityError || limiter?.remoteBusyReason || '需管理员核实远端空闲后解除。',
    };
  }
  if (cb && cb.state !== 'closed') {
    return {
      code: 'circuit_open',
      label: cb.state === 'open' ? `熔断保护中（${cb.remainingSeconds}s）` : '熔断半开试探中',
      tone: 'warning',
      detail: cb.lastFailureReason || '连续失败已触发熔断降级。',
    };
  }
  if (!health?.reachable) {
    return {
      code: 'unreachable',
      label: '网络不可达',
      tone: 'danger',
      detail: health?.error || '未能连接远端模型服务。',
    };
  }
  if (!health.healthy) {
    return {
      code: 'unhealthy',
      label: 'HTTP 可达 · 模型健康状态异常',
      tone: 'danger',
      detail: health.error || '健康检查未返回成功标识。',
    };
  }
  if (health.profileMatches === false) {
    return {
      code: 'profile_mismatch',
      label: '模型档位不匹配（不可调用）',
      tone: 'danger',
      detail: `期望 ${formatDocumentAiProfileLabel(cfg.profile)}，远端上报 ${formatDocumentAiProfileLabel(health.activeProfile)}。`,
    };
  }
  if (health.profileMatches == null) {
    return {
      code: 'profile_unknown',
      label: `HTTP 可达 · 远端档位未知（${health.latencyMs ?? 0} ms）`,
      tone: 'warning',
      detail: '健康接口未声明 activeProfile，不可默认视为与本地配置档位匹配。',
    };
  }
  if ((limiter?.inFlight ?? 0) >= (limiter?.maxConcurrency ?? 1)) {
    return {
      code: 'busy',
      label: '模型繁忙（单并发占用中）',
      tone: 'warning',
      detail: `当前已有推理请求在执行（${limiter?.inFlight}/${limiter?.maxConcurrency ?? 1}）。`,
    };
  }
  if (!cfg.contractVerification?.verified) {
    return {
      code: 'ready_unverified_contract',
      label: `档位匹配 · 真实契约待验证（${health.latencyMs ?? 0} ms）`,
      tone: 'warning',
      detail: '仅允许受控 SHADOW 影子模式，未完成内网真实契约验真前禁止 ASSIST。',
    };
  }
  return {
    code: 'ready',
    label: `可执行受控解析 · 档位匹配（${health.latencyMs ?? 0} ms）`,
    tone: 'success',
    detail: `远端档位与配置一致（${formatDocumentAiProfileLabel(health.activeProfile)}）。`,
  };
}
