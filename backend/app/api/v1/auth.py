from fastapi import APIRouter, Body, Depends, Request, Response
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.api.deps import get_operator, get_session, require_admin_access
from app.models.identity import SessionRow, UserRow
from app.services.audit_logs import record_audit_log
from app.services.auth import (
    DEFAULT_ORG_NAME,
    authenticate_request,
    create_service_account,
    create_user,
    list_service_accounts,
    list_users,
    login,
    require_user,
    revoke_service_account,
    revoke_user_sessions,
    serialize_user,
    update_user,
)
from app.services.rbac_policy import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.services.records import ApiError

router = APIRouter(prefix="/auth")
sessions_router = APIRouter(prefix="/sessions")


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    return proto == "https"


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def _set_auth_cookies(response: Response, request: Request, *, token: str, csrf_token: str) -> None:
    secure = _is_https_request(request)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=12 * 3600,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=12 * 3600,
        httponly=False,
        samesite="lax",
        secure=secure,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")


def _perform_login(request: Request, response: Response, body: dict, session: Session) -> dict:
    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
        raise ApiError(400, "validation_error", "请填写账号和密码")
    cleaned_user = username.strip()
    ip = _client_ip(request)
    try:
        data = login(session, cleaned_user, password, client_ip=ip)
    except ApiError as exc:
        record_audit_log(
            session,
            operator=cleaned_user[:200],
            action="AUTH_LOGIN_FAILED",
            target_type="session",
            target_id=cleaned_user[:120],
            detail={"clientIp": ip, "code": exc.code},
        )
        session.commit()
        raise
    _set_auth_cookies(response, request, token=data["token"], csrf_token=data["csrfToken"])
    record_audit_log(
        session,
        operator=data["username"],
        action="AUTH_LOGIN",
        target_type="session",
        target_id=data["username"],
        detail={"role": data["role"], "clientIp": ip},
    )
    return {"data": data}


@router.post("/login")
def post_login(
    request: Request,
    response: Response,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    return _perform_login(request, response, body, session)


@router.get("/me")
def read_me(user: UserRow = Depends(require_user)) -> dict:
    return {"data": serialize_user(user)}


@router.get("/users", dependencies=[Depends(require_admin_access)])
def admin_list_users(session: Session = Depends(get_session)) -> dict:
    return {"data": {"items": list_users(session)}}


@router.post("/users", status_code=201, dependencies=[Depends(require_admin_access)])
def admin_create_user(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    username = body.get("username")
    password = body.get("password")
    email = body.get("email")
    role = body.get("role", "viewer")
    org_name = body.get("orgName", DEFAULT_ORG_NAME)
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "validation_error", "请提供账号和密码")
    if not isinstance(email, str) or not email.strip():
        raise ApiError(400, "validation_error", "请填写绑定邮箱")
    created = create_user(
        session,
        username=username,
        password=password,
        email=email,
        role=str(role or "viewer"),
        org_name=str(org_name) if org_name is not None else DEFAULT_ORG_NAME,
    )
    record_audit_log(
        session,
        operator=get_operator(request),
        action="USER_CREATED",
        target_type="user",
        target_id=created["username"],
        detail={"email": created["email"], "role": created["role"], "orgName": created["orgName"]},
    )
    return {"data": created}


@router.patch("/users/{username}", dependencies=[Depends(require_admin_access)])
def admin_update_user(
    username: str,
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    if "email" in body and (not isinstance(body.get("email"), str) or not str(body.get("email")).strip()):
        raise ApiError(400, "validation_error", "绑定邮箱不能为空")
    updated = update_user(
        session,
        username=username,
        email=body.get("email") if "email" in body else None,
        role=body.get("role") if "role" in body else None,
        org_name=body.get("orgName") if "orgName" in body else None,
        is_active=body.get("isActive") if "isActive" in body else None,
        password=body.get("password") if "password" in body else None,
    )
    record_audit_log(
        session,
        operator=get_operator(request),
        action="USER_UPDATED",
        target_type="user",
        target_id=updated["username"],
        detail={
            "email": updated["email"],
            "role": updated["role"],
            "orgName": updated["orgName"],
            "isActive": updated["isActive"],
            "passwordReset": bool(body.get("password")),
        },
    )
    return {"data": updated}


@router.post("/users/{username}/revoke-sessions", dependencies=[Depends(require_admin_access)])
def admin_revoke_user_sessions(
    username: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    revoked = revoke_user_sessions(session, username)
    record_audit_log(
        session,
        operator=get_operator(request),
        action="USER_SESSIONS_REVOKED",
        target_type="user",
        target_id=username,
        detail={"revokedCount": revoked},
    )
    return {"data": {"username": username, "revokedCount": revoked}}


@router.get("/service-accounts", dependencies=[Depends(require_admin_access)])
def admin_list_service_accounts(session: Session = Depends(get_session)) -> dict:
    return {"data": {"items": list_service_accounts(session)}}


@router.post("/service-accounts", status_code=201, dependencies=[Depends(require_admin_access)])
def admin_create_service_account(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    created = create_service_account(
        session,
        name=str(body.get("name") or ""),
        scopes=list(body.get("scopes") or []),
        created_by=operator,
        expires_days=body.get("expiresDays"),
    )
    record_audit_log(
        session,
        operator=operator,
        action="SERVICE_ACCOUNT_CREATED",
        target_type="service_account",
        target_id=created["id"],
        detail={"name": created["name"], "scopes": created["scopes"]},
    )
    return {"data": created}


@router.post("/service-accounts/{account_id}/revoke", dependencies=[Depends(require_admin_access)])
def admin_revoke_service_account(
    account_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    revoked = revoke_service_account(session, account_id)
    if revoked is None:
        raise ApiError(404, "not_found", "未找到指定的 Service Account")
    record_audit_log(
        session,
        operator=get_operator(request),
        action="SERVICE_ACCOUNT_REVOKED",
        target_type="service_account",
        target_id=account_id,
        detail={"name": revoked["name"]},
    )
    return {"data": revoked}


@sessions_router.post("", status_code=201)
def create_session(
    request: Request,
    response: Response,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    """Controlled compatibility alias for POST /api/v1/auth/login (deprecation date pending approval)."""
    return _perform_login(request, response, body, session)


@sessions_router.get("/current")
def read_current_session(user: UserRow = Depends(require_user)) -> dict:
    return read_me(user)


@sessions_router.delete("/current", status_code=204)
def delete_current_session(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    principal = authenticate_request(request, session)
    if principal is None or principal.get("actorType") != "user":
        raise ApiError(401, "unauthenticated", "未登录或会话已失效")
    token = principal.get("token")
    if token:
        session.execute(delete(SessionRow).where(SessionRow.token == token))
    record_audit_log(
        session,
        operator=principal["actorName"],
        action="AUTH_LOGOUT",
        target_type="session",
        target_id=principal["actorName"],
        detail={"authMethod": principal.get("authMethod")},
    )
    response = Response(status_code=204)
    _clear_auth_cookies(response)
    return response
