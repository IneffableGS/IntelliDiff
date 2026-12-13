from __future__ import annotations

import importlib.util
import logging
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import Settings

logger = logging.getLogger(__name__)

_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$#]{0,127}$")
_ORACLE_IN_MAX = 900
_ORACLE_CLIENT_INIT_LOCK = threading.Lock()


_ORACLE_SENSITIVE_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)")
_ORACLE_SENSITIVE_KV_RE = re.compile(r"(?i)(password|passwd|pwd|secret|token)\s*=\s*([^\s,;'\"]+)")
_ORACLE_TRANSIENT_CODES = ("ORA-03113", "ORA-03114", "ORA-03135", "ORA-12541", "ORA-12170", "DPY-4011")


def sanitize_oracle_error(exc: BaseException) -> str:
    """Redact credentials from Oracle error strings before surfacing diagnostics."""
    raw = f"{type(exc).__name__}: {str(exc)}"
    redacted = _ORACLE_SENSITIVE_CRED_RE.sub(r"\1***\3", raw)
    redacted = _ORACLE_SENSITIVE_KV_RE.sub(r"\1=***", redacted)
    return redacted[:300]


def _is_transient_oracle_error(exc: BaseException) -> bool:
    msg = str(exc or "").upper()
    return any(code in msg for code in _ORACLE_TRANSIENT_CODES)


class OracleClientModeError(RuntimeError):
    """Safe Oracle client configuration message for batch summaries and diagnostics."""


def _validate_sql_identifier(value: str, *, field_name: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned or not _SQL_IDENTIFIER_RE.fullmatch(cleaned):
        raise ValueError(f"非法的 Oracle SQL 标识符（{field_name}）：{value!r}")
    return cleaned


def _read_oracle_value(val: Any) -> str:
    if val is None:
        return ""
    if hasattr(val, "read"):
        val = val.read()
    return str(val).strip()


def oracle_driver_available() -> bool:
    return importlib.util.find_spec("oracledb") is not None


def oracle_config_gaps(settings: Settings) -> list[str]:
    """Return missing Oracle env field names (never exposes secrets)."""
    gaps: list[str] = []
    if not (settings.oracle_dsn or "").strip():
        if not (settings.oracle_host or "").strip():
            gaps.append("ORACLE_HOST")
        if not (settings.oracle_service_name or "").strip() and not (settings.oracle_sid or "").strip():
            gaps.append("ORACLE_SERVICE_NAME")
    if not (settings.oracle_user or "").strip():
        gaps.append("ORACLE_USER")
    if not (settings.oracle_password or "").strip():
        gaps.append("ORACLE_PASSWORD")
    if not (settings.oracle_schema or "").strip():
        gaps.append("ORACLE_SCHEMA")
    if not (settings.oracle_table or "").strip():
        gaps.append("ORACLE_TABLE")
    return gaps


def resolve_oracle_dsn(settings: Settings) -> str:
    raw_dsn = (settings.oracle_dsn or "").strip()
    if raw_dsn:
        return raw_dsn
    host = (settings.oracle_host or "").strip()
    port = int(settings.oracle_port or 1521)
    sid = (settings.oracle_sid or "").strip()
    service_name = (settings.oracle_service_name or "").strip()
    if sid:
        import oracledb

        return oracledb.makedsn(host, port, sid=sid)
    return f"{host}:{port}/{service_name}"


def oracle_target_summary(settings: Settings) -> str:
    dsn = (settings.oracle_dsn or "").strip()
    if not dsn:
        host = (settings.oracle_host or "").strip() or "?"
        port = int(settings.oracle_port or 1521)
        svc = (settings.oracle_sid or settings.oracle_service_name or "").strip() or "?"
        dsn = f"{host}:{port}/{svc}"
    schema = (settings.oracle_schema or "").strip() or "PUBDATA"
    table = (settings.oracle_table or "").strip() or "PUB_EMAIL_SEND"
    return f"{dsn} ({schema}.{table})"


@dataclass(frozen=True)
class OracleEmailSendRecord:
    policy_no: str
    edor_url: str
    row_id: str = ""
    order_value: str = ""


@dataclass(frozen=True)
class OraclePolicyLookupResult:
    policy_no: str
    status: str  # FOUND | NOT_FOUND | EMPTY_URL | DUPLICATE_CONFLICT
    edor_url: str = ""
    matched_row_count: int = 0
    valid_url_count: int = 0
    distinct_urls: tuple[str, ...] = field(default_factory=tuple)
    selected_rowid: str = ""
    selected_order_value: str = ""
    duplicate_resolved: bool = False
    warning: str = ""


def resolve_duplicate_records(
    policy_no: str,
    records: list[OracleEmailSendRecord],
    *,
    duplicate_strategy: str = "latest",
    require_business_order: bool = False,
) -> OraclePolicyLookupResult:
    """Resolve zero, one, or multiple Oracle PUB_EMAIL_SEND rows for a single policy."""
    total_rows = len(records)
    if total_rows == 0:
        return OraclePolicyLookupResult(
            policy_no=policy_no,
            status="NOT_FOUND",
            matched_row_count=0,
        )

    valid: list[OracleEmailSendRecord] = []
    for rec in records:
        cleaned_url = (rec.edor_url or "").strip()
        if cleaned_url:
            valid.append(
                OracleEmailSendRecord(
                    policy_no=rec.policy_no,
                    edor_url=cleaned_url,
                    row_id=rec.row_id,
                    order_value=rec.order_value,
                )
            )

    if not valid:
        return OraclePolicyLookupResult(
            policy_no=policy_no,
            status="EMPTY_URL",
            matched_row_count=total_rows,
            valid_url_count=0,
            warning=f"Oracle 匹配到 {total_rows} 条记录，但 EDOR_URL 均为空",
        )

    distinct_ordered: list[str] = []
    for rec in valid:
        if rec.edor_url not in distinct_ordered:
            distinct_ordered.append(rec.edor_url)

    strategy = (duplicate_strategy or "latest").strip().lower()
    selected = valid[0]
    ambiguous_order = require_business_order and any(
        rec.edor_url != selected.edor_url
        and (not rec.order_value or rec.order_value == selected.order_value)
        for rec in valid[1:]
    )
    if len(distinct_ordered) > 1 and (strategy == "fail_on_conflict" or ambiguous_order):
        reason = (
            "策略设置为 fail_on_conflict"
            if strategy == "fail_on_conflict"
            else "业务排序值缺失或并列"
        )
        return OraclePolicyLookupResult(
            policy_no=policy_no,
            status="DUPLICATE_CONFLICT",
            matched_row_count=total_rows,
            valid_url_count=len(valid),
            distinct_urls=tuple(distinct_ordered),
            warning=(
                f"Oracle 存在 {total_rows} 条重复记录且包含 {len(distinct_ordered)} 个不同 EDOR_URL，"
                f"{reason}，已阻断该保单"
            ),
        )

    duplicate_resolved = total_rows > 1
    warning = ""
    if duplicate_resolved:
        if len(distinct_ordered) > 1:
            warning = (
                f"Oracle 命中 {total_rows} 条记录（含 {len(distinct_ordered)} 个不同 EDOR_URL），"
                f"已按最新顺序选取 ROWID={selected.row_id or '—'}"
            )
        else:
            warning = f"Oracle 命中 {total_rows} 条重复记录（EDOR_URL 一致），已去重"

    return OraclePolicyLookupResult(
        policy_no=policy_no,
        status="FOUND",
        edor_url=selected.edor_url,
        matched_row_count=total_rows,
        valid_url_count=len(valid),
        distinct_urls=tuple(distinct_ordered),
        selected_rowid=selected.row_id,
        selected_order_value=selected.order_value,
        duplicate_resolved=duplicate_resolved,
        warning=warning,
    )


class OraclePolicyProvider(Protocol):
    def configured(self) -> bool: ...

    def driver_available(self) -> bool: ...

    def test_connection(self) -> dict[str, Any]: ...

    def lookup_policies(self, policy_nos: list[str]) -> dict[str, OraclePolicyLookupResult]: ...


class OracleDBPolicyProvider:
    """python-oracledb client querying PUBDATA.PUB_EMAIL_SEND."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        # Validate identifiers early to block SQL injection via configuration.
        self._schema = _validate_sql_identifier(settings.oracle_schema, field_name="oracle_schema")
        self._table = _validate_sql_identifier(settings.oracle_table, field_name="oracle_table")
        self._policy_col = _validate_sql_identifier(
            settings.oracle_policy_no_column, field_name="oracle_policy_no_column"
        )
        self._url_col = _validate_sql_identifier(
            settings.oracle_edor_url_column, field_name="oracle_edor_url_column"
        )
        order_col = (settings.oracle_order_by_column or "").strip()
        self._order_col = (
            _validate_sql_identifier(order_col, field_name="oracle_order_by_column")
            if order_col
            else ""
        )

    def configured(self) -> bool:
        return not oracle_config_gaps(self.settings)

    def driver_available(self) -> bool:
        return oracle_driver_available()

    def _init_thick_client(self) -> None:
        import oracledb

        with _ORACLE_CLIENT_INIT_LOCK:
            if not oracledb.is_thin_mode():
                return
            lib_dir = self.settings.oracle_lib_dir.strip()
            try:
                if sys.platform == "win32" and lib_dir:
                    oracledb.init_oracle_client(lib_dir=lib_dir)
                else:
                    oracledb.init_oracle_client()
            except oracledb.Error as exc:
                if "DPI-1047:" in str(exc):
                    raise OracleClientModeError(
                        "DPI-1047: 无法加载 Oracle Thick 客户端。请检查 Instant Client "
                        "与 Python 的架构及系统依赖。Windows 检查 ORACLE_LIB_DIR 或 PATH，"
                        "Linux / Docker 检查 ldconfig 或进程启动前的 LD_LIBRARY_PATH。"
                    ) from exc
                raise

    def _connect(self):
        import oracledb

        dsn = resolve_oracle_dsn(self.settings)
        timeout = max(1, int(self.settings.oracle_connect_timeout_seconds or 10))
        if self.settings.oracle_client_mode == "thick":
            self._init_thick_client()
            if not self.settings.oracle_dsn.strip():
                # Oracle Net receives the DSN directly in Thick mode, so encode its timeout.
                params = oracledb.ConnectParams(tcp_connect_timeout=timeout)
                params.parse_connect_string(dsn)
                dsn = params.get_connect_string()
        try:
            connection = oracledb.connect(
                user=self.settings.oracle_user,
                password=self.settings.oracle_password,
                dsn=dsn,
                tcp_connect_timeout=timeout,
            )
        except oracledb.Error as exc:
            if "DPY-3010:" in str(exc) and oracledb.is_thin_mode():
                raise OracleClientModeError(
                    "DPY-3010: 当前 Oracle 服务端版本不支持 Thin 模式。请部署兼容的 Oracle "
                    "Instant Client（Oracle 11.2 使用 19c），设置 ORACLE_CLIENT_MODE=thick "
                    "后重启后端。Windows 配置 ORACLE_LIB_DIR，Linux / Docker 配置动态库搜索路径。"
                ) from exc
            raise
        connection.call_timeout = max(1, self.settings.oracle_query_timeout_seconds) * 1000
        return connection

    def _build_lookup_sql(self, bind_names: list[str]) -> str:
        placeholders = ", ".join(f":{name}" for name in bind_names)
        order_clause = (
            f"{self._order_col} DESC NULLS LAST, ROWID DESC"
            if self._order_col
            else "ROWID DESC"
        )
        order_select = f", {self._order_col}" if self._order_col else ", NULL AS ORDER_VAL"
        return (
            f"SELECT {self._policy_col}, {self._url_col}, ROWIDTOCHAR(ROWID){order_select} "
            f"FROM {self._schema}.{self._table} "
            f"WHERE {self._policy_col} IN ({placeholders}) "
            f"ORDER BY {order_clause}"
        )

    def test_connection(self) -> dict[str, Any]:
        target = oracle_target_summary(self.settings)
        if not self.configured():
            gaps = oracle_config_gaps(self.settings)
            return {
                "ok": False,
                "target": target,
                "latencyMs": 0,
                "error": f"Oracle 配置缺失：{', '.join(gaps)}",
            }
        if not self.driver_available():
            return {
                "ok": False,
                "target": target,
                "latencyMs": 0,
                "error": "未安装 oracledb 驱动包",
            }
        started = time.monotonic()
        conn = None
        cursor = None
        try:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM DUAL")
            cursor.fetchone()
            cursor.execute(self._build_lookup_sql(["policy"]), {"policy": None})
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            return {
                "ok": True,
                "target": target,
                "latencyMs": elapsed_ms,
                "error": "",
            }
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            return {
                "ok": False,
                "target": target,
                "latencyMs": elapsed_ms,
                "error": sanitize_oracle_error(exc),
            }
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:  # noqa: BLE001
                    pass
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass

    def lookup_policies(self, policy_nos: list[str]) -> dict[str, OraclePolicyLookupResult]:
        cleaned_policies: list[str] = []
        seen: set[str] = set()
        for raw in policy_nos:
            pol = (raw or "").strip()
            if pol and pol not in seen:
                seen.add(pol)
                cleaned_policies.append(pol)
        if not cleaned_policies:
            return {}

        if not self.configured():
            raise RuntimeError(f"Oracle 数据库未配置完整：{', '.join(oracle_config_gaps(self.settings))}")
        if not self.driver_available():
            raise RuntimeError("未安装 oracledb 驱动包，无法查询 Oracle 数据库")

        batch_size = min(_ORACLE_IN_MAX, max(1, int(self.settings.oracle_query_batch_size or 500)))
        grouped: dict[str, list[OracleEmailSendRecord]] = {pol: [] for pol in cleaned_policies}

        max_attempts = 2
        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            grouped = {pol: [] for pol in cleaned_policies}
            conn = None
            cursor = None
            try:
                conn = self._connect()
                cursor = conn.cursor()
                for start in range(0, len(cleaned_policies), batch_size):
                    chunk = cleaned_policies[start : start + batch_size]
                    bind_names = [f"p{idx}" for idx in range(len(chunk))]
                    bind_params = {name: val for name, val in zip(bind_names, chunk)}
                    sql = self._build_lookup_sql(bind_names)
                    cursor.execute(sql, bind_params)
                    for row in cursor.fetchall():
                        pol_val = _read_oracle_value(row[0])
                        url_val = _read_oracle_value(row[1])
                        rowid_val = _read_oracle_value(row[2]) if len(row) > 2 else ""
                        order_val = _read_oracle_value(row[3]) if len(row) > 3 else ""
                        if pol_val in grouped:
                            grouped[pol_val].append(
                                OracleEmailSendRecord(
                                    policy_no=pol_val,
                                    edor_url=url_val,
                                    row_id=rowid_val,
                                    order_value=order_val,
                                )
                            )
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < max_attempts and _is_transient_oracle_error(exc):
                    logger.warning("Transient Oracle lookup error (attempt %d/%d): %s", attempt, max_attempts, sanitize_oracle_error(exc))
                    time.sleep(0.2 * attempt)
                    continue
                raise
            finally:
                if cursor is not None:
                    try:
                        cursor.close()
                    except Exception:  # noqa: BLE001
                        pass
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
        if last_exc is not None:
            raise last_exc

        strategy = self.settings.oracle_duplicate_strategy
        return {
            pol: resolve_duplicate_records(
                pol, recs, duplicate_strategy=strategy, require_business_order=True
            )
            for pol, recs in grouped.items()
        }


class FakeOraclePolicyProvider:
    """In-memory Oracle provider for deterministic testing without live Oracle."""

    def __init__(
        self,
        *,
        configured: bool = True,
        driver_available: bool = True,
        duplicate_strategy: str = "latest",
        target: str = "10.0.15.115:1521/dev4 (PUBDATA.PUB_EMAIL_SEND)",
    ) -> None:
        self._configured = configured
        self._driver_available = driver_available
        self.duplicate_strategy = duplicate_strategy
        self.target = target
        self._records: dict[str, list[OracleEmailSendRecord]] = {}
        self._lock = threading.RLock()
        self.lookup_calls: list[list[str]] = []
        self.connection_error: str = ""

    def configured(self) -> bool:
        return self._configured

    def driver_available(self) -> bool:
        return self._driver_available

    def add_record(
        self,
        policy_no: str,
        edor_url: str | None,
        *,
        row_id: str = "",
        order_value: str = "",
        prepend: bool = True,
    ) -> None:
        pol = (policy_no or "").strip()
        rec = OracleEmailSendRecord(
            policy_no=pol,
            edor_url=(edor_url or "").strip(),
            row_id=row_id or f"AAARow{len(self._records.get(pol, [])) + 1}",
            order_value=order_value,
        )
        with self._lock:
            bucket = self._records.setdefault(pol, [])
            if prepend:
                # Default prepend mimics ORDER BY ... DESC so latest added row comes first.
                bucket.insert(0, rec)
            else:
                bucket.append(rec)

    def clear_policy(self, policy_no: str) -> None:
        with self._lock:
            self._records.pop((policy_no or "").strip(), None)

    def test_connection(self) -> dict[str, Any]:
        if not self._configured:
            return {
                "ok": False,
                "target": self.target,
                "latencyMs": 0,
                "error": "Oracle 配置缺失：ORACLE_USER, ORACLE_PASSWORD",
            }
        if self.connection_error:
            return {
                "ok": False,
                "target": self.target,
                "latencyMs": 1,
                "error": self.connection_error,
            }
        return {
            "ok": True,
            "target": self.target,
            "latencyMs": 1,
            "error": "",
        }

    def lookup_policies(self, policy_nos: list[str]) -> dict[str, OraclePolicyLookupResult]:
        if not self._configured:
            raise RuntimeError("Oracle 数据库未配置完整")
        if not self._driver_available:
            raise RuntimeError("未安装 oracledb 驱动包")
        cleaned = [str(p).strip() for p in policy_nos if str(p).strip()]
        with self._lock:
            self.lookup_calls.append(list(cleaned))
            snapshot = {pol: list(self._records.get(pol, [])) for pol in cleaned}
        return {
            pol: resolve_duplicate_records(
                pol, recs, duplicate_strategy=self.duplicate_strategy
            )
            for pol, recs in snapshot.items()
        }


def build_oracle_provider(settings: Settings) -> OraclePolicyProvider:
    return OracleDBPolicyProvider(settings)
