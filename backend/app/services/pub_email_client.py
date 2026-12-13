from __future__ import annotations

import importlib.util
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL, make_url

from app.core.config import Settings

logger = logging.getLogger(__name__)

_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_MYSQL_IN_MAX = 900


def _validate_sql_identifier(value: str, *, field_name: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned or not _SQL_IDENTIFIER_RE.fullmatch(cleaned):
        raise ValueError(f"非法的 MySQL SQL 标识符（{field_name}）：{value!r}")
    return cleaned


def _quote_ident(ident: str) -> str:
    return f"`{ident}`"


def _read_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (bytes, bytearray)):
        return val.decode("utf-8", errors="replace").strip()
    return str(val).strip()


def mysql_driver_available() -> bool:
    return importlib.util.find_spec("pymysql") is not None


def _has_dedicated_pub_email_config(settings: Settings) -> bool:
    return bool(
        (settings.pub_email_mysql_url or "").strip()
        or (settings.pub_email_mysql_host or "").strip()
        or (settings.pub_email_mysql_user or "").strip()
        or settings.pub_email_mysql_password
        or (settings.pub_email_mysql_database or "").strip()
    )


def pub_email_config_gaps(settings: Settings) -> list[str]:
    """Return missing MySQL pub_email_send configuration fields (never exposes secrets)."""
    gaps: list[str] = []
    if not (settings.pub_email_table or "").strip():
        gaps.append("PUB_EMAIL_TABLE")
    if not (settings.pub_email_policy_no_column or "").strip():
        gaps.append("PUB_EMAIL_POLICY_NO_COLUMN")
    if not (settings.pub_email_edor_url_column or "").strip():
        gaps.append("PUB_EMAIL_EDOR_URL_COLUMN")

    if (settings.pub_email_mysql_url or "").strip():
        return gaps

    if _has_dedicated_pub_email_config(settings):
        if not (settings.pub_email_mysql_host or "").strip():
            gaps.append("PUB_EMAIL_MYSQL_HOST")
        if not (settings.pub_email_mysql_user or "").strip():
            gaps.append("PUB_EMAIL_MYSQL_USER")
        if not (settings.pub_email_mysql_password or "").strip():
            gaps.append("PUB_EMAIL_MYSQL_PASSWORD")
        if not (settings.pub_email_mysql_database or "").strip():
            gaps.append("PUB_EMAIL_MYSQL_DATABASE")
        return gaps

    if not settings.pub_email_use_app_db:
        gaps.extend(
            [
                "PUB_EMAIL_MYSQL_HOST",
                "PUB_EMAIL_MYSQL_USER",
                "PUB_EMAIL_MYSQL_PASSWORD",
                "PUB_EMAIL_MYSQL_DATABASE",
            ]
        )
    elif not (settings.database_url or "").strip():
        gaps.append("DATABASE_URL")
    return gaps


def resolve_pub_email_db_url(settings: Settings) -> str | URL:
    raw_url = (settings.pub_email_mysql_url or "").strip()
    if raw_url:
        return raw_url
    if _has_dedicated_pub_email_config(settings):
        return URL.create(
            drivername="mysql+pymysql",
            username=(settings.pub_email_mysql_user or "").strip(),
            password=settings.pub_email_mysql_password or "",
            host=(settings.pub_email_mysql_host or "").strip(),
            port=int(settings.pub_email_mysql_port or 3306),
            database=(settings.pub_email_mysql_database or "").strip(),
            query={"charset": "utf8mb4"},
        )
    if settings.pub_email_use_app_db:
        return (settings.database_url or "").strip()
    return ""


def pub_email_target_summary(settings: Settings) -> str:
    schema = (settings.pub_email_schema or "").strip()
    table = (settings.pub_email_table or "").strip() or "pub_email_send"
    qualified = f"{schema}.{table}" if schema else table

    raw_url = (settings.pub_email_mysql_url or "").strip()
    if raw_url:
        try:
            parsed = make_url(raw_url)
            host = parsed.host or "127.0.0.1"
            port = parsed.port or 3306
            db = parsed.database or "?"
            return f"mysql://{host}:{port}/{db} ({qualified})"
        except Exception:  # noqa: BLE001
            return f"mysql ({qualified})"

    if _has_dedicated_pub_email_config(settings):
        host = (settings.pub_email_mysql_host or "").strip() or "?"
        port = int(settings.pub_email_mysql_port or 3306)
        db = (settings.pub_email_mysql_database or "").strip() or "?"
        return f"mysql://{host}:{port}/{db} ({qualified})"

    app_url = (settings.database_url or "").strip()
    if settings.pub_email_use_app_db and app_url:
        try:
            parsed = make_url(app_url)
            if parsed.drivername.startswith("mysql"):
                host = parsed.host or "127.0.0.1"
                port = parsed.port or 3306
                db = parsed.database or "?"
                return f"mysql://{host}:{port}/{db} ({qualified})"
            return f"{parsed.drivername} ({qualified})"
        except Exception:  # noqa: BLE001
            pass
    return f"mysql ({qualified})"


@dataclass(frozen=True)
class EmailSendRecord:
    policy_no: str
    edor_url: str
    order_value: str = ""


@dataclass(frozen=True)
class PolicyLookupResult:
    policy_no: str
    status: str  # FOUND | NOT_FOUND | EMPTY_URL | DUPLICATE_CONFLICT
    edor_url: str = ""
    matched_row_count: int = 0
    valid_url_count: int = 0
    distinct_urls: tuple[str, ...] = field(default_factory=tuple)
    duplicate_resolved: bool = False
    warning: str = ""


_SENSITIVE_URL_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)")
_SENSITIVE_KV_RE = re.compile(r"(?i)(password|passwd|pwd|secret|token)\s*=\s*([^\s,;'\"]+)")


def sanitize_db_error(exc: BaseException) -> str:
    """Redact credentials/passwords from database exception text before returning to callers."""
    raw = f"{type(exc).__name__}: {str(exc)}"
    redacted = _SENSITIVE_URL_CRED_RE.sub(r"\1***\3", raw)
    redacted = _SENSITIVE_KV_RE.sub(r"\1=***", redacted)
    return redacted[:300]


def validate_pub_email_isolation(settings: Settings) -> list[str]:
    """Check whether external MySQL pub_email_send is properly isolated from CIVS primary DB."""
    warnings: list[str] = []
    if settings.pub_email_use_app_db and not _has_dedicated_pub_email_config(settings):
        warnings.append("PUB_EMAIL_USE_APP_DB=true shares CIVS primary DB connection/schema; dedicated read-only external MySQL account is required in production")
        return warnings
    try:
        ext_url = resolve_pub_email_db_url(settings)
        app_url = (settings.database_url or "").strip()
        if ext_url and app_url and not app_url.startswith("sqlite"):
            ext_p = make_url(ext_url)
            app_p = make_url(app_url)
            if (
                ext_p.host
                and ext_p.host == app_p.host
                and (ext_p.port or 3306) == (app_p.port or 3306)
                and ext_p.username
                and ext_p.username == app_p.username
            ):
                warnings.append("External MySQL pub_email_send shares the same DB user as CIVS primary DB; use a dedicated read-only account")
    except Exception:  # noqa: BLE001
        pass
    return warnings


def resolve_duplicate_email_records(
    policy_no: str,
    records: list[EmailSendRecord],
    *,
    duplicate_strategy: str = "latest",
    require_business_order: bool = False,
) -> PolicyLookupResult:
    """Resolve zero, one, or multiple MySQL pub_email_send rows for a single policy."""
    total_rows = len(records)
    if total_rows == 0:
        return PolicyLookupResult(
            policy_no=policy_no,
            status="NOT_FOUND",
            matched_row_count=0,
        )

    valid: list[EmailSendRecord] = []
    for rec in records:
        cleaned_url = (rec.edor_url or "").strip()
        if cleaned_url:
            valid.append(
                EmailSendRecord(
                    policy_no=rec.policy_no,
                    edor_url=cleaned_url,
                    order_value=rec.order_value,
                )
            )

    if not valid:
        return PolicyLookupResult(
            policy_no=policy_no,
            status="EMPTY_URL",
            matched_row_count=total_rows,
            valid_url_count=0,
            warning=f"MySQL pub_email_send 匹配到 {total_rows} 条记录，但 EDOR_URL 均为空",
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
            else "缺少可靠排序列或排序值并列（Fail-Closed）"
        )
        return PolicyLookupResult(
            policy_no=policy_no,
            status="DUPLICATE_CONFLICT",
            matched_row_count=total_rows,
            valid_url_count=len(valid),
            distinct_urls=tuple(distinct_ordered),
            warning=(
                f"MySQL pub_email_send 存在 {total_rows} 条重复记录且包含 {len(distinct_ordered)} 个不同 EDOR_URL，"
                f"{reason}，已阻断该保单"
            ),
        )

    duplicate_resolved = total_rows > 1
    warning = ""
    if duplicate_resolved:
        if len(distinct_ordered) > 1:
            warning = (
                f"MySQL pub_email_send 命中 {total_rows} 条记录（含 {len(distinct_ordered)} 个不同 EDOR_URL），"
                "已按最新顺序选取首条有效记录"
            )
        else:
            warning = f"MySQL pub_email_send 命中 {total_rows} 条重复记录（EDOR_URL 一致），已去重选取"

    return PolicyLookupResult(
        policy_no=policy_no,
        status="FOUND",
        edor_url=selected.edor_url,
        matched_row_count=total_rows,
        valid_url_count=len(valid),
        distinct_urls=tuple(distinct_ordered),
        duplicate_resolved=duplicate_resolved,
        warning=warning,
    )


class PubEmailSendProvider(Protocol):
    def configured(self) -> bool: ...

    def driver_available(self) -> bool: ...

    def test_connection(self) -> dict[str, Any]: ...

    def lookup_policies(self, policy_nos: list[str]) -> dict[str, PolicyLookupResult]: ...


class MySQLPubEmailSendProvider:
    """SQLAlchemy/PyMySQL read-only client querying MySQL pub_email_send.EDOR_URL."""

    def __init__(
        self,
        settings: Settings,
        *,
        engine: Engine | None = None,
    ) -> None:
        self.settings = settings
        schema_raw = (settings.pub_email_schema or "").strip()
        self._schema = (
            _validate_sql_identifier(schema_raw, field_name="pub_email_schema")
            if schema_raw
            else ""
        )
        self._table = _validate_sql_identifier(
            settings.pub_email_table, field_name="pub_email_table"
        )
        self._policy_col = _validate_sql_identifier(
            settings.pub_email_policy_no_column, field_name="pub_email_policy_no_column"
        )
        self._url_col = _validate_sql_identifier(
            settings.pub_email_edor_url_column, field_name="pub_email_edor_url_column"
        )
        order_col = (settings.pub_email_order_by_column or "").strip()
        self._order_col = (
            _validate_sql_identifier(order_col, field_name="pub_email_order_by_column")
            if order_col
            else ""
        )
        # Only reuse the injected fallback engine when no dedicated MySQL URL/host is configured.
        self._external_engine = (
            engine if settings.pub_email_use_app_db and not _has_dedicated_pub_email_config(settings) else None
        )
        self._owned_engine: Engine | None = None
        self._engine_lock = threading.Lock()

    def configured(self) -> bool:
        return not pub_email_config_gaps(self.settings)

    def driver_available(self) -> bool:
        url = resolve_pub_email_db_url(self.settings)
        url_str = str(url)
        if url_str.startswith("sqlite"):
            return True
        return mysql_driver_available()

    def _qualified_table(self) -> str:
        if self._schema:
            return f"{_quote_ident(self._schema)}.{_quote_ident(self._table)}"
        return _quote_ident(self._table)

    def _get_engine(self) -> Engine:
        if self._external_engine is not None:
            return self._external_engine
        if self._owned_engine is not None:
            return self._owned_engine
        with self._engine_lock:
            if self._owned_engine is not None:
                return self._owned_engine
            target_url = resolve_pub_email_db_url(self.settings)
            if not target_url:
                raise RuntimeError("MySQL pub_email_send 数据源未配置")
            timeout = max(1, int(self.settings.pub_email_connect_timeout_seconds or 10))
            url_str = str(target_url)
            if url_str.startswith("sqlite"):
                self._owned_engine = create_engine(
                    target_url,
                    connect_args={"check_same_thread": False, "timeout": timeout},
                )
            else:
                read_timeout = max(1, int(getattr(self.settings, "pub_email_query_timeout_seconds", 30) or 30))
                write_timeout = max(1, min(read_timeout, 15))
                self._owned_engine = create_engine(
                    target_url,
                    pool_pre_ping=True,
                    pool_size=2,
                    max_overflow=2,
                    pool_recycle=1800,
                    connect_args={
                        "connect_timeout": timeout,
                        "read_timeout": read_timeout,
                        "write_timeout": write_timeout,
                        "charset": "utf8mb4",
                    },
                )
            return self._owned_engine

    def __enter__(self) -> "MySQLPubEmailSendProvider":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.dispose()

    def dispose(self) -> None:
        with self._engine_lock:
            if self._owned_engine is not None:
                try:
                    self._owned_engine.dispose()
                except Exception:  # noqa: BLE001
                    pass
                self._owned_engine = None

    def _build_lookup_sql(self, bind_names: list[str]) -> str:
        placeholders = ", ".join(f":{name}" for name in bind_names)
        policy_q = _quote_ident(self._policy_col)
        url_q = _quote_ident(self._url_col)
        table_q = self._qualified_table()
        if self._order_col:
            order_q = _quote_ident(self._order_col)
            return (
                f"SELECT {policy_q}, {url_q}, {order_q} "
                f"FROM {table_q} "
                f"WHERE {policy_q} IN ({placeholders}) "
                f"ORDER BY ({order_q} IS NULL) ASC, {order_q} DESC"
            )
        return (
            f"SELECT {policy_q}, {url_q}, NULL AS ORDER_VAL "
            f"FROM {table_q} "
            f"WHERE {policy_q} IN ({placeholders})"
        )

    def test_connection(self) -> dict[str, Any]:
        target = pub_email_target_summary(self.settings)
        if not self.configured():
            gaps = pub_email_config_gaps(self.settings)
            return {
                "ok": False,
                "target": target,
                "latencyMs": 0,
                "error": f"MySQL pub_email_send 配置缺失：{', '.join(gaps)}",
            }
        if not self.driver_available():
            return {
                "ok": False,
                "target": target,
                "latencyMs": 0,
                "error": "未安装 pymysql 驱动包",
            }
        started = time.monotonic()
        try:
            eng = self._get_engine()
            with eng.connect() as conn:
                conn.execute(text("SELECT 1")).fetchone()
                conn.execute(
                    text(f"SELECT COUNT(1) FROM {self._qualified_table()} WHERE 1=0")
                ).fetchone()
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
                "error": sanitize_db_error(exc),
            }

    def lookup_policies(self, policy_nos: list[str]) -> dict[str, PolicyLookupResult]:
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
            raise RuntimeError(
                f"MySQL pub_email_send 未配置完整：{', '.join(pub_email_config_gaps(self.settings))}"
            )
        if not self.driver_available():
            raise RuntimeError("未安装 pymysql 驱动包，无法查询 MySQL pub_email_send")

        batch_size = min(
            _MYSQL_IN_MAX, max(1, int(self.settings.pub_email_query_batch_size or 500))
        )
        grouped: dict[str, list[EmailSendRecord]] = {pol: [] for pol in cleaned_policies}

        eng = self._get_engine()
        with eng.connect() as conn:
            for start in range(0, len(cleaned_policies), batch_size):
                chunk = cleaned_policies[start : start + batch_size]
                bind_names = [f"p{idx}" for idx in range(len(chunk))]
                bind_params = {name: val for name, val in zip(bind_names, chunk)}
                sql = self._build_lookup_sql(bind_names)
                rows = conn.execute(text(sql), bind_params).fetchall()
                for row in rows:
                    pol_val = _read_value(row[0])
                    url_val = _read_value(row[1])
                    order_val = _read_value(row[2]) if len(row) > 2 else ""
                    if pol_val in grouped:
                        grouped[pol_val].append(
                            EmailSendRecord(
                                policy_no=pol_val,
                                edor_url=url_val,
                                order_value=order_val,
                            )
                        )

        strategy = self.settings.pub_email_duplicate_strategy
        return {
            pol: resolve_duplicate_email_records(
                pol,
                recs,
                duplicate_strategy=strategy,
                require_business_order=True,
            )
            for pol, recs in grouped.items()
        }


class FakePubEmailSendProvider:
    """In-memory MySQL pub_email_send provider for deterministic tests."""

    def __init__(
        self,
        *,
        configured: bool = True,
        driver_available: bool = True,
        duplicate_strategy: str = "latest",
        target: str = "mysql://127.0.0.1:3306/print_platform (pub_email_send)",
    ) -> None:
        self._configured = configured
        self._driver_available = driver_available
        self.duplicate_strategy = duplicate_strategy
        self.target = target
        self._records: dict[str, list[EmailSendRecord]] = {}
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
        order_value: str = "",
        prepend: bool = True,
    ) -> None:
        pol = (policy_no or "").strip()
        rec = EmailSendRecord(
            policy_no=pol,
            edor_url=(edor_url or "").strip(),
            order_value=order_value,
        )
        with self._lock:
            bucket = self._records.setdefault(pol, [])
            if prepend:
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
                "error": "MySQL pub_email_send 配置缺失",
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

    def lookup_policies(self, policy_nos: list[str]) -> dict[str, PolicyLookupResult]:
        if not self._configured:
            raise RuntimeError("MySQL pub_email_send 未配置完整")
        if not self._driver_available:
            raise RuntimeError("未安装 pymysql 驱动包")
        cleaned = [str(p).strip() for p in policy_nos if str(p).strip()]
        with self._lock:
            self.lookup_calls.append(list(cleaned))
            snapshot = {pol: list(self._records.get(pol, [])) for pol in cleaned}
        return {
            pol: resolve_duplicate_email_records(
                pol, recs, duplicate_strategy=self.duplicate_strategy
            )
            for pol, recs in snapshot.items()
        }


_PROVIDER_CACHE_LOCK = threading.Lock()
_PROVIDER_CACHE: dict[tuple[str, str, str, str, str, str], MySQLPubEmailSendProvider] = {}


def dispose_cached_pub_email_providers() -> int:
    """Dispose and clear all cached MySQLPubEmailSendProvider engines (prevents connection pool leaks)."""
    with _PROVIDER_CACHE_LOCK:
        providers = list(_PROVIDER_CACHE.values())
        _PROVIDER_CACHE.clear()
    for prov in providers:
        prov.dispose()
    return len(providers)


def build_pub_email_provider(
    settings: Settings,
    *,
    engine: Engine | None = None,
) -> PubEmailSendProvider:
    if engine is not None:
        return MySQLPubEmailSendProvider(settings, engine=engine)
    url = str(resolve_pub_email_db_url(settings) or "")
    cache_key = (
        url,
        (settings.pub_email_schema or "").strip(),
        (settings.pub_email_table or "").strip(),
        (settings.pub_email_policy_no_column or "").strip(),
        (settings.pub_email_edor_url_column or "").strip(),
        (settings.pub_email_order_by_column or "").strip(),
    )
    with _PROVIDER_CACHE_LOCK:
        existing = _PROVIDER_CACHE.get(cache_key)
        if existing is not None:
            return existing
        created = MySQLPubEmailSendProvider(settings, engine=None)
        _PROVIDER_CACHE[cache_key] = created
        return created
