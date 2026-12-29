import secrets
import urllib.parse
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.services.records import ApiError


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = sessionmaker(bind=request.app.state.engine, expire_on_commit=False)
        request.app.state.session_factory = factory
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_operator(request: Request, fallback: str = "") -> str:
    """Resolve authoritative audit operator from verified principal; never trust client X-Operator-Name when authenticated."""
    actor_name = getattr(request.state, "actor_name", None)
    if isinstance(actor_name, str) and actor_name.strip():
        return actor_name.strip()[:200]
    if getattr(request.state, "rbac_enforced", False):
        cleaned = (fallback or "").strip()
        return cleaned[:200] if cleaned else "system"
    raw = request.headers.get("X-Operator-Name", "").strip()
    if raw:
        try:
            decoded = urllib.parse.unquote(raw).strip()
        except Exception:
            decoded = raw
        if decoded:
            return decoded[:200]
    cleaned = (fallback or "").strip()
    return cleaned[:200] if cleaned else "未署名复核人"


def _require_role_access(request: Request, allowed_roles: frozenset[str], message: str) -> None:
    """Enforce role RBAC aligned with rbac_policy.py; static ADMIN_ACCESS_TOKEN bypass is abolished."""
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, dict):
        if principal.get("actorType") == "user" and str(principal.get("role") or "").strip().lower() in allowed_roles:
            return
        if principal.get("actorType") == "service":
            # Service Account scope authorization is already enforced by RbacCsrfMiddleware.
            return
        raise ApiError(403, "forbidden", message)

    if getattr(request.state, "rbac_enforced", False):
        raise ApiError(401, "unauthenticated", "未登录或会话已失效，请先登录")

    # Legacy compatibility path only when RBAC middleware is explicitly disabled in isolated unit tests.
    settings = request.app.state.settings
    expected = (getattr(settings, "admin_access_token", "") or "").strip()
    if not expected:
        return
    raise ApiError(
        401,
        "unauthenticated",
        "静态 ADMIN_ACCESS_TOKEN 通用绕过已废除，请使用管理员账号登录后操作",
    )


def require_admin_access(request: Request) -> None:
    """Enforce admin RBAC; static ADMIN_ACCESS_TOKEN universal bypass is abolished (ADR-01 / Track S1)."""
    _require_role_access(request, frozenset({"admin"}), "该操作仅限管理员执行")


def require_auditor_or_admin_access(request: Request) -> None:
    """Enforce orthogonal read-only audit access (auditor / admin), aligned with rbac_policy.AUDITOR_PLUS."""
    _require_role_access(request, frozenset({"auditor", "admin"}), "该操作仅限审计员或管理员执行")


def require_reviewer_or_admin_access(request: Request) -> None:
    """Enforce reviewer/admin access, aligned with rbac_policy.REVIEWER_PLUS."""
    _require_role_access(request, frozenset({"reviewer", "admin"}), "该操作仅限复核员或管理员执行")


def get_principal_org_scope(request: Request) -> str:
    """Resolve authenticated principal's organization scope from RbacCsrfMiddleware (`request.state.principal`)."""
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, dict):
        org = str(principal.get("orgName") or principal.get("org_name") or "").strip()
        if org:
            return org
        user_row = principal.get("userRow")
        if user_row is not None:
            return str(getattr(user_row, "org_name", "") or "").strip()
    legacy = getattr(request.state, "auth_principal", None)
    if legacy is not None:
        return str(getattr(legacy, "org_name", "") or getattr(legacy, "orgName", "") or "").strip()
    return ""
