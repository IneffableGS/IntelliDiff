"""Authentication, 4-role RBAC (admin/reviewer/auditor/viewer), mandatory email binding, organization unit, independent Service Account, Cookie/CSRF & login rate-limiting (ADR-01 / Track S1)."""

from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.models.identity import ServiceAccountRow, SessionRow, UserRow
from app.services.rbac_policy import SESSION_COOKIE_NAME, VALID_ROLES
from app.services.records import ApiError

_ITERATIONS = 120_000
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_ORG_NAME = "总公司"
DEFAULT_EMAIL_DOMAIN = "ruiinsurance.com"

_ALLOWED_SERVICE_SCOPES = frozenset(
    {
        "health:read",
        "report:read",
        "compare:run",
        "batch:trigger",
        "batch:notify",
        "cleanup:run",
        "audit:read",
    }
)
_LOGIN_WINDOW_SECONDS = 60.0
_LOGIN_MAX_FAILURES = 8
_LOGIN_LOCK = threading.Lock()
_LOGIN_FAILURES: dict[tuple[str, str], deque[float]] = {}


def reset_login_rate_limiter() -> None:
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.clear()


def _check_login_rate_limit(username: str, client_ip: str) -> None:
    now = time.monotonic()
    key = (username.lower(), client_ip)
    with _LOGIN_LOCK:
        bucket = _LOGIN_FAILURES.get(key)
        if not bucket:
            return
        while bucket and now - bucket[0] > _LOGIN_WINDOW_SECONDS:
            bucket.popleft()
        if len(bucket) >= _LOGIN_MAX_FAILURES:
            raise ApiError(429, "rate_limited", "登录失败次数过多，请稍后再试")


def _record_login_failure(username: str, client_ip: str) -> None:
    now = time.monotonic()
    key = (username.lower(), client_ip)
    with _LOGIN_LOCK:
        bucket = _LOGIN_FAILURES.setdefault(key, deque())
        while bucket and now - bucket[0] > _LOGIN_WINDOW_SECONDS:
            bucket.popleft()
        bucket.append(now)


def _clear_login_failures(username: str, client_ip: str) -> None:
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.pop((username.lower(), client_ip), None)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), _ITERATIONS).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    salt, _, digest = stored.partition("$")
    if not salt or not digest:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), _ITERATIONS).hex()
    return secrets.compare_digest(check, digest)


def _hash_service_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def normalize_org_name(org_name: str | None, *, default: str = DEFAULT_ORG_NAME) -> str:
    cleaned = (org_name or "").strip()
    if not cleaned:
        return default
    if len(cleaned) > 120:
        raise ApiError(400, "validation_error", "所属单位名称长度不能超过 120 个字符")
    return cleaned


def normalize_email(email: str | None) -> str:
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 200 or not _EMAIL_RE.match(cleaned):
        raise ApiError(400, "validation_error", "请填写有效的绑定邮箱")
    return cleaned


def _fallback_email_for_username(username: str) -> str:
    cleaned = (username or "").strip().lower()
    if _EMAIL_RE.match(cleaned):
        return cleaned
    safe_local = re.sub(r"[^a-z0-9._+-]", "", cleaned) or "user"
    return f"{safe_local}@{DEFAULT_EMAIL_DOMAIN}"


def serialize_user(row: UserRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "username": row.username,
        "email": (getattr(row, "email", "") or "").strip(),
        "role": row.role,
        "orgName": (row.org_name or "").strip() or DEFAULT_ORG_NAME,
        "isActive": bool(getattr(row, "is_active", True)),
    }


def ensure_user(
    session: Session,
    username: str,
    password: str,
    *,
    email: str | None = None,
    role: str = "viewer",
    org_name: str = DEFAULT_ORG_NAME,
) -> UserRow:
    norm_role = role.strip().lower()
    if norm_role not in VALID_ROLES:
        raise ApiError(400, "validation_error", f"角色必须为 {' / '.join(sorted(VALID_ROLES))} 之一")
    norm_org = normalize_org_name(org_name)
    norm_email = normalize_email(email) if email is not None else _fallback_email_for_username(username)
    existing = session.scalar(select(UserRow).where(UserRow.username == username))
    if existing:
        if not (getattr(existing, "email", "") or "").strip():
            existing.email = norm_email
            session.flush()
        return existing
    user = UserRow(
        username=username,
        email=norm_email,
        password_hash=hash_password(password),
        role=norm_role,
        org_name=norm_org,
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def ensure_bootstrap_admin(
    session: Session,
    *,
    username: str,
    password: str,
    email: str | None = None,
    org_name: str = DEFAULT_ORG_NAME,
) -> dict[str, Any] | None:
    """Create or recover the configured bootstrap admin without hardcoded account overrides.

    Security invariants:
    - Never special-cases any literal username (driven strictly by Settings / arguments).
    - Promotes/reactivates an existing account ONLY when `password` is explicitly configured
      OR zero active admins currently exist in the database.
    - Never overwrites administrator-edited non-empty `org_name` or `email` on restart.
    - Returns structured action metadata so startup can emit an audit log entry.
    """
    username = username.strip()
    if not username:
        return None
    norm_org = normalize_org_name(org_name)
    norm_email = normalize_email(email) if (email or "").strip() else _fallback_email_for_username(username)
    existing = session.scalar(select(UserRow).where(UserRow.username == username))
    if existing is not None:
        changes: list[str] = []
        has_active_admin = (
            session.scalar(
                select(UserRow.id)
                .where(func.lower(UserRow.role) == "admin", UserRow.is_active.is_(True))
                .limit(1)
            )
            is not None
        )
        should_recover = bool(password) or not has_active_admin
        if (existing.role or "").strip().lower() != "admin" and should_recover:
            existing.role = "admin"
            changes.append("promoted_to_admin")
        if not getattr(existing, "is_active", True) and should_recover:
            existing.is_active = True
            changes.append("reactivated")
        if not (existing.org_name or "").strip():
            existing.org_name = norm_org
            changes.append("org_backfilled")
        current_email = (getattr(existing, "email", "") or "").strip().lower()
        if not current_email:
            email_owner = session.scalar(
                select(UserRow.id)
                .where(func.lower(UserRow.email) == norm_email, UserRow.id != existing.id)
                .limit(1)
            )
            if email_owner is None:
                existing.email = norm_email
                changes.append("email_backfilled")
        if changes:
            session.flush()
            return {"action": "BOOTSTRAP_ADMIN_RECOVERED", "username": username, "changes": changes}
        return None
    if not password:
        return None
    ensure_user(session, username, password, email=norm_email, role="admin", org_name=norm_org)
    return {"action": "BOOTSTRAP_ADMIN_CREATED", "username": username, "changes": ["created"]}


def list_users(session: Session) -> list[dict[str, Any]]:
    rows = list(session.scalars(select(UserRow).order_by(UserRow.id.asc())).all())
    return [serialize_user(r) for r in rows]


def create_user(
    session: Session,
    *,
    username: str,
    password: str,
    email: str,
    role: str = "viewer",
    org_name: str = DEFAULT_ORG_NAME,
) -> dict[str, Any]:
    cleaned = username.strip()
    if not cleaned or len(password) < 8:
        raise ApiError(400, "validation_error", "账号不能为空且密码长度不少于 8 位")
    norm_email = normalize_email(email)
    norm_role = (role or "viewer").strip().lower()
    if norm_role not in VALID_ROLES:
        raise ApiError(400, "validation_error", "角色必须为 viewer / reviewer / auditor / admin")
    if norm_role == "admin":
        existing_admin = session.scalar(
            select(UserRow)
            .where(func.lower(UserRow.role) == "admin", UserRow.is_active.is_(True))
            .limit(1)
        )
        if existing_admin is not None:
            raise ApiError(
                409,
                "conflict",
                f"系统仅允许设置一名管理员账号（当前为 {existing_admin.username}），无法再新增管理员",
            )
    norm_org = normalize_org_name(org_name)
    existing = session.scalar(select(UserRow).where(UserRow.username == cleaned))
    if existing is not None:
        raise ApiError(409, "conflict", f"账号 {cleaned} 已存在")
    existing_email = session.scalar(select(UserRow).where(func.lower(UserRow.email) == norm_email))
    if existing_email is not None:
        raise ApiError(409, "conflict", f"邮箱 {norm_email} 已被其他账号绑定")
    row = UserRow(
        username=cleaned,
        email=norm_email,
        password_hash=hash_password(password),
        role=norm_role,
        org_name=norm_org,
        is_active=True,
    )
    session.add(row)
    session.flush()
    return serialize_user(row)


def update_user(
    session: Session,
    *,
    username: str,
    email: str | None = None,
    role: str | None = None,
    org_name: str | None = None,
    is_active: bool | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    cleaned = (username or "").strip()
    row = session.scalar(select(UserRow).where(UserRow.username == cleaned))
    if row is None:
        raise ApiError(404, "not_found", f"未找到账号 {cleaned}")

    next_role = row.role
    if role is not None:
        norm_role = str(role).strip().lower()
        if norm_role not in VALID_ROLES:
            raise ApiError(400, "validation_error", "角色必须为 viewer / reviewer / auditor / admin")
        next_role = norm_role

    next_active = bool(getattr(row, "is_active", True)) if is_active is None else bool(is_active)

    # Guard: strictly single active admin — never demote/disable the last one, and never allow a second one
    was_active_admin = (row.role or "").strip().lower() == "admin" and bool(getattr(row, "is_active", True))
    will_be_active_admin = next_role == "admin" and next_active
    if was_active_admin and not will_be_active_admin:
        other_admin = session.scalar(
            select(UserRow.id)
            .where(func.lower(UserRow.role) == "admin", UserRow.is_active.is_(True), UserRow.id != row.id)
            .limit(1)
        )
        if other_admin is None:
            raise ApiError(400, "validation_error", "系统至少需保留一名启用状态的管理员账号")
    if not was_active_admin and will_be_active_admin:
        other_admin = session.scalar(
            select(UserRow)
            .where(func.lower(UserRow.role) == "admin", UserRow.is_active.is_(True), UserRow.id != row.id)
            .limit(1)
        )
        if other_admin is not None:
            raise ApiError(
                409,
                "conflict",
                f"系统仅允许设置一名管理员账号（当前为 {other_admin.username}），无法再设置其他管理员",
            )

    if email is not None:
        norm_email = normalize_email(email)
        conflict = session.scalar(
            select(UserRow.id).where(func.lower(UserRow.email) == norm_email, UserRow.id != row.id).limit(1)
        )
        if conflict is not None:
            raise ApiError(409, "conflict", f"邮箱 {norm_email} 已被其他账号绑定")
        row.email = norm_email

    row.role = next_role
    row.is_active = next_active
    if org_name is not None:
        row.org_name = normalize_org_name(org_name)

    should_revoke_sessions = not next_active
    if password is not None and password != "":
        if len(password) < 8:
            raise ApiError(400, "validation_error", "重置密码长度不少于 8 位")
        row.password_hash = hash_password(password)
        should_revoke_sessions = True

    if should_revoke_sessions:
        session.execute(delete(SessionRow).where(SessionRow.user_id == row.id))
    session.flush()
    return serialize_user(row)


def revoke_user_sessions(session: Session, username: str) -> int:
    user = session.scalar(select(UserRow).where(UserRow.username == username.strip()))
    if user is None:
        return 0
    res = session.execute(delete(SessionRow).where(SessionRow.user_id == user.id))
    session.flush()
    return int(res.rowcount or 0)


def cleanup_expired_sessions(session: Session) -> int:
    res = session.execute(delete(SessionRow).where(SessionRow.expires_at <= datetime.now(timezone.utc)))
    session.flush()
    return int(res.rowcount or 0)


def create_service_account(
    session: Session,
    *,
    name: str,
    scopes: list[str],
    created_by: str,
    expires_days: int | None = None,
) -> dict[str, Any]:
    cleaned_name = (name or "").strip()
    if not cleaned_name or len(cleaned_name) > 80:
        raise ApiError(400, "validation_error", "Service Account 名称不合法")
    clean_scopes = sorted({str(s).strip() for s in (scopes or []) if str(s).strip()})
    if not clean_scopes:
        raise ApiError(400, "validation_error", "必须指定至少一个最小权限 Scope")
    invalid = [s for s in clean_scopes if s not in _ALLOWED_SERVICE_SCOPES]
    if invalid:
        raise ApiError(400, "validation_error", f"不允许的 Scope（禁止 admin:*）：{', '.join(invalid)}")
    existing = session.scalar(select(ServiceAccountRow).where(ServiceAccountRow.name == cleaned_name))
    if existing is not None:
        raise ApiError(409, "conflict", f"Service Account {cleaned_name} 已存在")

    raw_token = f"civs_svc_{secrets.token_urlsafe(32)}"
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=int(expires_days))) if expires_days and int(expires_days) > 0 else None
    row = ServiceAccountRow(
        id=f"SA-{secrets.token_hex(6).upper()}",
        name=cleaned_name,
        token_hash=_hash_service_token(raw_token),
        scopes=clean_scopes,
        enabled=True,
        expires_at=expires_at,
        created_by=created_by[:200],
        created_at=now,
        revoked_at=None,
    )
    session.add(row)
    session.flush()
    return {
        "id": row.id,
        "name": row.name,
        "principal": f"svc:{row.name}",
        "scopes": list(row.scopes),
        "enabled": True,
        "token": raw_token,  # Shown ONCE at issuance
        "expiresAt": expires_at.isoformat().replace("+00:00", "Z") if expires_at else None,
        "createdBy": row.created_by,
    }


def list_service_accounts(session: Session) -> list[dict[str, Any]]:
    rows = list(session.scalars(select(ServiceAccountRow).order_by(ServiceAccountRow.created_at.desc())).all())
    return [
        {
            "id": r.id,
            "name": r.name,
            "principal": f"svc:{r.name}",
            "scopes": list(r.scopes or []),
            "enabled": bool(r.enabled),
            "expiresAt": r.expires_at.isoformat().replace("+00:00", "Z") if r.expires_at else None,
            "createdBy": r.created_by,
            "revokedAt": r.revoked_at.isoformat().replace("+00:00", "Z") if r.revoked_at else None,
        }
        for r in rows
    ]


def revoke_service_account(session: Session, account_id: str) -> dict[str, Any] | None:
    row = session.get(ServiceAccountRow, account_id)
    if row is None:
        return None
    row.enabled = False
    row.revoked_at = datetime.now(timezone.utc)
    session.flush()
    return {"id": row.id, "name": row.name, "enabled": False}


def login(session: Session, username: str, password: str, *, client_ip: str = "unknown") -> dict[str, Any]:
    cleaned = username.strip()
    _check_login_rate_limit(cleaned, client_ip)
    user = session.scalar(
        select(UserRow).where(
            or_(
                UserRow.username == cleaned,
                func.lower(UserRow.email) == cleaned.lower(),
            )
        )
    )
    if user is None or not verify_password(password, user.password_hash):
        _record_login_failure(cleaned, client_ip)
        raise ApiError(401, "unauthenticated", "账号或密码不正确")
    if not getattr(user, "is_active", True):
        raise ApiError(403, "account_disabled", "该账号已被停用，请联系管理员")
    _clear_login_failures(cleaned, client_ip)
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)
    session.add(
        SessionRow(
            token=token,
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=12),
        )
    )
    session.flush()
    return {
        "token": token,
        "csrfToken": csrf_token,
        "username": user.username,
        "email": (getattr(user, "email", "") or "").strip(),
        "role": user.role,
        "orgName": (user.org_name or "").strip() or DEFAULT_ORG_NAME,
    }


def _resolve_session_token(session: Session, token: str) -> UserRow | None:
    if not token:
        return None
    row = session.scalar(
        select(SessionRow).where(
            SessionRow.token == token,
            SessionRow.expires_at > datetime.now(timezone.utc),
        )
    )
    if row is None:
        return None
    user = session.get(UserRow, row.user_id)
    if user is None or not getattr(user, "is_active", True):
        return None
    return user


def _resolve_service_token(session: Session, token: str) -> ServiceAccountRow | None:
    if not token or not token.startswith("civs_svc_"):
        return None
    digest = _hash_service_token(token)
    row = session.scalar(
        select(ServiceAccountRow).where(
            ServiceAccountRow.token_hash == digest,
            ServiceAccountRow.enabled.is_(True),
        )
    )
    if row is None:
        return None
    if row.revoked_at is not None:
        return None
    if row.expires_at is not None:
        exp = row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            return None
    return row


def authenticate_request(request: Request, session: Session) -> dict[str, Any] | None:
    """Resolve authenticated human user (Cookie or Bearer) or Service Account (Bearer)."""
    # 1. Cookie session (preferred browser auth)
    cookie_token = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if cookie_token:
        user = _resolve_session_token(session, cookie_token)
        if user is not None:
            return {
                "actorType": "user",
                "actorId": str(user.id),
                "actorName": user.username,
                "username": user.username,
                "email": (getattr(user, "email", "") or "").strip(),
                "role": user.role,
                "orgName": (user.org_name or "").strip() or DEFAULT_ORG_NAME,
                "authMethod": "cookie",
                "token": cookie_token,
                "userRow": user,
            }

    # 2. Authorization: Bearer (Service Account or transition human Bearer)
    header = request.headers.get("authorization", "")
    bearer = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
    if bearer:
        if bearer.startswith("civs_svc_"):
            svc = _resolve_service_token(session, bearer)
            if svc is not None:
                return {
                    "actorType": "service",
                    "actorId": svc.id,
                    "actorName": f"svc:{svc.name}",
                    "tokenId": svc.id,
                    "scopes": list(svc.scopes or []),
                    "authMethod": "bearer",
                }
            return None
        user = _resolve_session_token(session, bearer)
        if user is not None:
            return {
                "actorType": "user",
                "actorId": str(user.id),
                "actorName": user.username,
                "username": user.username,
                "email": (getattr(user, "email", "") or "").strip(),
                "role": user.role,
                "orgName": (user.org_name or "").strip() or DEFAULT_ORG_NAME,
                "authMethod": "bearer",
                "token": bearer,
                "userRow": user,
            }
    return None


def require_user(request: Request, session: Session = Depends(get_session)) -> UserRow:
    principal = authenticate_request(request, session)
    if principal is None or principal.get("actorType") != "user":
        raise ApiError(401, "unauthenticated", "请先登录")
    return principal["userRow"]
