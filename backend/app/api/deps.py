import secrets
import urllib.parse
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from app.services.records import ApiError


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


def require_admin_access(request: Request) -> None:
    """Enforce admin RBAC; static ADMIN_ACCESS_TOKEN universal bypass is abolished (ADR-01 / Track S1)."""
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, dict):
        if principal.get("actorType") == "user" and principal.get("role") == "admin":
            return
        if principal.get("actorType") == "service":
            # Service Account scope authorization is already enforced by RbacCsrfMiddleware.
            return
        raise ApiError(403, "forbidden", "该操作仅限管理员执行")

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
