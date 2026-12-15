/**
 * Unified validation & formatting helpers for manual batch job business date and time range.
 * Mirrors backend `resolve_batch_time_window` (`backend/app/services/s3_client.py`) strictly:
 * - businessDate: required, valid calendar YYYY-MM-DD (historical dates allowed)
 * - startTime: optional HH:MM (00:00–23:59), defaults to 00:00 when blank
 * - endTime: required HH:MM (00:01–24:00), strictly later than startTime
 * - Boundary semantics: half-open [startTime, endTime) in the configured business timezone
 */

export interface BatchTimeRangeInput {
  businessDate: string;
  startTime?: string;
  endTime: string;
  timezone?: string;
}

export interface ValidatedBatchTimeRange {
  valid: true;
  businessDate: string;
  startTime: string;
  endTime: string;
  timezone: string;
  startMinutes: number;
  endMinutes: number;
  isFullDay: boolean;
  summary: string;
}

export interface InvalidBatchTimeRange {
  valid: false;
  error: string;
  field: 'businessDate' | 'startTime' | 'endTime';
}

export type BatchTimeRangeValidationResult = ValidatedBatchTimeRange | InvalidBatchTimeRange;

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const TIME_RE = /^(\d{2}):(\d{2})$/;

function isValidCalendarDate(yyyy: number, mm: number, dd: number): boolean {
  if (mm < 1 || mm > 12 || dd < 1 || dd > 31) return false;
  const dt = new Date(Date.UTC(yyyy, mm - 1, dd));
  return (
    dt.getUTCFullYear() === yyyy &&
    dt.getUTCMonth() === mm - 1 &&
    dt.getUTCDate() === dd
  );
}

function parseClockMinutes(
  raw: string,
  allow24: boolean
): { normalized: string; minutes: number } | null {
  const m = TIME_RE.exec(raw.trim());
  if (!m) return null;
  const hh = Number(m[1]);
  const mm = Number(m[2]);
  if (hh === 24 && mm === 0 && allow24) {
    return { normalized: '24:00', minutes: 24 * 60 };
  }
  if (hh < 0 || hh > 23 || mm < 0 || mm > 59) return null;
  return {
    normalized: `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`,
    minutes: hh * 60 + mm,
  };
}

export function validateBatchTimeRange(
  input: BatchTimeRangeInput
): BatchTimeRangeValidationResult {
  const rawDate = (input.businessDate || '').trim();
  if (!rawDate) {
    return { valid: false, field: 'businessDate', error: '请选择业务日期（必填）' };
  }
  const dateMatch = DATE_RE.exec(rawDate);
  if (!dateMatch) {
    return { valid: false, field: 'businessDate', error: '业务日期格式须为 YYYY-MM-DD' };
  }
  const yyyy = Number(dateMatch[1]);
  const mm = Number(dateMatch[2]);
  const dd = Number(dateMatch[3]);
  if (!isValidCalendarDate(yyyy, mm, dd)) {
    return { valid: false, field: 'businessDate', error: `业务日期不是合法公历日期：${rawDate}` };
  }

  const rawStart = (input.startTime || '').trim();
  let normStart = '00:00';
  let startMinutes = 0;
  if (rawStart) {
    const parsedStart = parseClockMinutes(rawStart, false);
    if (!parsedStart) {
      return {
        valid: false,
        field: 'startTime',
        error: '起始时间格式须为 HH:MM（00:00–23:59）',
      };
    }
    normStart = parsedStart.normalized;
    startMinutes = parsedStart.minutes;
  }

  const rawEnd = (input.endTime || '').trim();
  if (!rawEnd) {
    return { valid: false, field: 'endTime', error: '请填写结束时间（必填）' };
  }
  const parsedEnd = parseClockMinutes(rawEnd, true);
  if (!parsedEnd) {
    return {
      valid: false,
      field: 'endTime',
      error: '结束时间格式须为 HH:MM（00:01–24:00）',
    };
  }
  if (parsedEnd.minutes <= startMinutes) {
    return {
      valid: false,
      field: 'endTime',
      error: `结束时间（${parsedEnd.normalized}）必须晚于起始时间（${normStart}）`,
    };
  }

  const timezone = (input.timezone || '').trim() || 'Asia/Shanghai';
  return {
    valid: true,
    businessDate: rawDate,
    startTime: normStart,
    endTime: parsedEnd.normalized,
    timezone,
    startMinutes,
    endMinutes: parsedEnd.minutes,
    isFullDay: normStart === '00:00' && parsedEnd.normalized === '24:00',
    summary: formatBatchTimeWindowSummary(rawDate, normStart, parsedEnd.normalized, timezone),
  };
}

export function formatBatchTimeWindowSummary(
  businessDate: string,
  startTime: string,
  endTime: string,
  // timezone 仍保留形参以兼容既有调用；界面摘要不再展示时区后缀
  _timezone = 'Asia/Shanghai'
): string {
  const effectiveStart = (startTime || '').trim() || '00:00';
  return `${businessDate} [${effectiveStart}, ${endTime})`;
}

export function getTodayInTimezone(timezone = 'Asia/Shanghai', now: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: timezone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(now);
    const y = parts.find((p) => p.type === 'year')?.value;
    const m = parts.find((p) => p.type === 'month')?.value;
    const d = parts.find((p) => p.type === 'day')?.value;
    if (y && m && d) return `${y}-${m}-${d}`;
  } catch {
    // Fallback to local calendar date
  }
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(
    now.getDate()
  ).padStart(2, '0')}`;
}

export function getDefaultEndTimeInTimezone(
  timezone = 'Asia/Shanghai',
  now: Date = new Date()
): string {
  try {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: timezone,
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(now);
    const h = Number(parts.find((p) => p.type === 'hour')?.value ?? '9');
    const m = Number(parts.find((p) => p.type === 'minute')?.value ?? '0');
    const clampedH = h === 24 ? 0 : h;
    if (clampedH === 0 && m === 0) return '01:00';
    return `${String(clampedH).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
  } catch {
    return '09:00';
  }
}

export function extractJobTimeWindowLabel(configJson?: Record<string, unknown>): string | null {
  if (!configJson || typeof configJson !== 'object') return null;
  const businessDate = typeof configJson.businessDate === 'string' ? configJson.businessDate.trim() : '';
  const endTime = typeof configJson.endTime === 'string' ? configJson.endTime.trim() : '';
  if (!businessDate || !endTime) return null;
  const startTime =
    typeof configJson.startTime === 'string' && configJson.startTime.trim()
      ? configJson.startTime.trim()
      : '00:00';
  const tz =
    typeof configJson.batchTimezone === 'string' && configJson.batchTimezone.trim()
      ? configJson.batchTimezone.trim()
      : 'Asia/Shanghai';
  return formatBatchTimeWindowSummary(businessDate, startTime, endTime, tz);
}
