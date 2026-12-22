"""Track S1 tests: 79-endpoint RBAC x 5 principals, Cookie/CSRF, Service Accounts, rate limit & audit identity."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.auth import (
    create_service_account,
    create_user,
    reset_login_rate_limiter,
)
from app.services.rbac_policy import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    ROUTE_POLICIES,
    SESSION_COOKIE_NAME,
    authorize_principal,
    match_route_policy,
    validate_production_security_config,
)


def _build_s1_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, admin_access_token: str = ""):
    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    reset_login_rate_limiter()
    db_path = tmp_path / "s1_test.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
        bootstrap_admin_username="admin_s1",
        bootstrap_admin_password="StrongPassword!2026",
        admin_access_token=admin_access_token,
        batch_schedule_enabled=False,
    )
    return create_app(settings)


def _sample_path(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "sample-id-1", template)


def _discover_api_v1_routes(app) -> list[tuple[str, str]]:
    """Discover every registered /api/v1/* (METHOD, path) from FastAPI OpenAPI schema."""
    schema = app.openapi()
    discovered: list[tuple[str, str]] = []
    for path, ops in sorted((schema.get("paths") or {}).items()):
        if not path.startswith("/api/v1/"):
            continue
        for method in sorted((ops or {}).keys()):
            upper = method.upper()
            if upper in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                discovered.append((upper, path))
    return discovered


def test_every_registered_api_v1_route_is_covered_by_rbac_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Dynamic route discovery: every live /api/v1/* endpoint must match an explicit RBAC policy and OpenAPI snapshot."""
    import json

    app = _build_s1_app(tmp_path, monkeypatch)
    discovered = _discover_api_v1_routes(app)
    assert len(discovered) > 0

    snap_path = Path(__file__).resolve().parent / "snapshots" / "openapi_v1_contract.json"
    snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
    snapshot_pairs = sorted(
        (m.upper(), p)
        for p, methods in (snapshot.get("paths") or {}).items()
        for m in methods
    )
    assert sorted(discovered) == sorted(snapshot_pairs), (
        f"Live routes drifted from openapi_v1_contract.json: "
        f"added={sorted(set(discovered) - set(snapshot_pairs))}, "
        f"removed={sorted(set(snapshot_pairs) - set(discovered))}"
    )

    unmatched: list[tuple[str, str]] = []
    public_routes: list[tuple[str, str]] = []
    for method, template in discovered:
        concrete = _sample_path(template)
        policy = match_route_policy(method, concrete)
        if policy is None:
            unmatched.append((method, template))
        elif policy.public:
            public_routes.append((method, template))

    assert unmatched == [], f"Unlisted API routes (would fail-closed 403): {unmatched}"
    assert set(public_routes) == {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/sessions"),
    }


def test_rbac_matrix_all_endpoints_x_five_principals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Exhaustive policy + live HTTP enforcement matrix across all discovered routes, 4 human roles, and scoped Service Accounts."""
    app = _build_s1_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        # Provision viewer, reviewer, auditor, and scoped Service Accounts
        with app.state.session_factory() as sess:
            create_user(sess, username="viewer_u", email="viewer_u@ruiinsurance.com", password="ViewerPass!2026", role="viewer")
            create_user(sess, username="reviewer_u", email="reviewer_u@ruiinsurance.com", password="ReviewerPass!2026", role="reviewer")
            create_user(sess, username="auditor_u", email="auditor_u@ruiinsurance.com", password="AuditorPass!2026", role="auditor", org_name="审计部")
            sa = create_service_account(
                sess,
                name="ci-monitor",
                scopes=["health:read", "report:read"],
                created_by="admin_s1",
            )
            sa_audit = create_service_account(
                sess,
                name="audit-bot",
                scopes=["audit:read"],
                created_by="admin_s1",
            )
            sess.commit()

        # Login each human role via Cookie
        def _login_client(username: str, password: str) -> TestClient:
            c = TestClient(app)
            r = c.post("/api/v1/auth/login", json={"username": username, "password": password})
            assert r.status_code == 200
            return c

        viewer_client = _login_client("viewer_u", "ViewerPass!2026")
        reviewer_client = _login_client("reviewer_u", "ReviewerPass!2026")
        auditor_client = _login_client("auditor_u", "AuditorPass!2026")
        admin_client = _login_client("admin_s1", "StrongPassword!2026")
        sa_headers = {"Authorization": f"Bearer {sa['token']}"}
        sa_audit_headers = {"Authorization": f"Bearer {sa_audit['token']}"}

        # 1. Verify anonymous principal gets 401 on EVERY non-public endpoint (dynamic discovery)
        discovered = _discover_api_v1_routes(app)
        assert len(discovered) > 0

        for method, template in discovered:
            concrete = _sample_path(template)
            policy = match_route_policy(method, concrete)
            assert policy is not None
            if policy.public:
                continue
            resp = client.request(method, concrete)
            assert resp.status_code == 401, f"Anonymous {method} {concrete} expected 401, got {resp.status_code}"

        # 2. Verify policy decision table across all 4 human roles + scoped service accounts
        principals = {
            "viewer": {"actorType": "user", "role": "viewer"},
            "reviewer": {"actorType": "user", "role": "reviewer"},
            "auditor": {"actorType": "user", "role": "auditor"},
            "admin": {"actorType": "user", "role": "admin"},
            "service_read": {"actorType": "service", "scopes": ["health:read", "report:read"]},
            "service_audit": {"actorType": "service", "scopes": ["audit:read"]},
        }
        for method, template in discovered:
            concrete = _sample_path(template)
            policy = match_route_policy(method, concrete)
            assert policy is not None
            if policy.public:
                continue
            # Admin is always allowed on every non-public route
            assert authorize_principal(policy, principals["admin"]) is True
            # Viewer and Auditor must never be allowed mutating calls except logout
            if method in {"POST", "PUT", "PATCH", "DELETE"} and concrete != "/api/v1/sessions/current":
                assert authorize_principal(policy, principals["viewer"]) is False, (
                    f"Viewer should not be allowed {method} {template}"
                )
                assert authorize_principal(policy, principals["auditor"]) is False, (
                    f"Auditor should not be allowed {method} {template}"
                )
            # Read-only service account must never be allowed admin-only routes with no matching scope
            if policy.roles == frozenset({"admin"}) and not (policy.scopes & {"health:read", "report:read"}):
                assert authorize_principal(policy, principals["service_read"]) is False
            # Audit-only service account must never mutate
            if method in {"POST", "PUT", "PATCH", "DELETE"}:
                assert authorize_principal(policy, principals["service_audit"]) is False

        # 3. Live HTTP checks across all 4 human roles & service accounts
        # Audit logs: orthogonal auditor + admin + audit:read SA allowed; viewer/reviewer denied
        for client_obj, expected in [
            (viewer_client, 403),
            (reviewer_client, 403),
            (auditor_client, 200),
            (admin_client, 200),
        ]:
            assert client_obj.get("/api/v1/audit-logs").status_code == expected
        assert client.get("/api/v1/audit-logs", headers=sa_audit_headers).status_code == 200

        # Report push history & recipients (least privilege: viewer cannot read pushed email lists)
        assert viewer_client.get("/api/v1/report-pushes").status_code == 403
        assert viewer_client.get("/api/v1/report-pushes/recipients").status_code == 403
        assert auditor_client.get("/api/v1/report-pushes").status_code == 200
        assert auditor_client.get("/api/v1/report-pushes/recipients").status_code == 403
        assert reviewer_client.get("/api/v1/report-pushes").status_code == 200
        assert reviewer_client.get("/api/v1/report-pushes/recipients").status_code == 200
        assert admin_client.get("/api/v1/report-pushes/recipients").status_code == 200

        # Auditor has orthogonal read-only access to system status, AI logs, outbox & legal holds, denied write ops
        assert auditor_client.get("/api/v1/system/status").status_code == 200
        assert auditor_client.get("/api/v1/governance/ai-logs").status_code == 200
        assert auditor_client.get("/api/v1/governance/outbox").status_code == 200
        assert auditor_client.get("/api/v1/governance/legal-holds").status_code == 200
        a_csrf = auditor_client.cookies.get(CSRF_COOKIE_NAME)
        assert auditor_client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: a_csrf},
            json={"reportType": "batch_job", "reportIds": ["BJ-1"], "targetRoles": ["admin"]},
        ).status_code == 403
        assert auditor_client.get("/api/v1/auth/users").status_code == 403

        # Viewer cannot trigger batch or create ignore rule (with valid CSRF)
        v_csrf = viewer_client.cookies.get(CSRF_COOKIE_NAME)
        assert viewer_client.post(
            "/api/v1/ignore-rules",
            headers={CSRF_HEADER_NAME: v_csrf},
            json={"name": "r", "pattern": "layout_only"},
        ).status_code == 403
        assert viewer_client.post(
            "/api/v1/batch/jobs",
            headers={CSRF_HEADER_NAME: v_csrf},
            json={},
        ).status_code == 403

        # Reviewer cannot write workbench settings or manage users / service accounts
        r_csrf = reviewer_client.cookies.get(CSRF_COOKIE_NAME)
        assert reviewer_client.put(
            "/api/v1/workbench-settings",
            headers={CSRF_HEADER_NAME: r_csrf},
            json={"scheduleEnabled": False},
        ).status_code == 403
        assert reviewer_client.get("/api/v1/auth/users").status_code == 403
        assert reviewer_client.get("/api/v1/auth/service-accounts").status_code == 403
        # Reviewer CAN create verification records (route-level dep must match rbac_policy.REVIEWER_PLUS)
        assert reviewer_client.post(
            "/api/v1/verification-records",
            headers={CSRF_HEADER_NAME: r_csrf},
            json={
                "policyNo": "POL-REV-RBAC-1",
                "mode": "THREE_WAY_REAL",
                "verdict": "PASS",
                "reviewer": "reviewer_u",
            },
        ).status_code == 201

        # Service Account with health:read can access system status, but NOT cleanup or admin users
        assert client.get("/api/v1/system/status", headers=sa_headers).status_code == 200
        assert client.post("/api/v1/system/cleanup-files", headers=sa_headers, json={}).status_code == 403
        assert client.get("/api/v1/auth/service-accounts", headers=sa_headers).status_code == 403


def test_cookie_httponly_samesite_csrf_and_session_revocation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify HttpOnly/SameSite=Lax cookies, CSRF double-submit + Origin checks, and session revocation."""
    app = _build_s1_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        login_resp = client.post(
            "/api/v1/auth/login",
            json={"username": "admin_s1", "password": "StrongPassword!2026"},
        )
        assert login_resp.status_code == 200
        set_cookies = login_resp.headers.get_list("set-cookie")
        session_cookie_hdr = next(h for h in set_cookies if h.startswith(f"{SESSION_COOKIE_NAME}="))
        assert "httponly" in session_cookie_hdr.lower()
        assert "samesite=lax" in session_cookie_hdr.lower()

        csrf_token = client.cookies.get(CSRF_COOKIE_NAME)
        assert csrf_token

        # Missing CSRF header -> 403
        r_no_csrf = client.post(
            "/api/v1/auth/users",
            json={"username": "u_new", "password": "NewUserPass!2026", "role": "viewer"},
        )
        assert r_no_csrf.status_code == 403
        assert r_no_csrf.json()["error"]["code"] == "csrf_failed"

        # Invalid CSRF header -> 403
        r_bad_csrf = client.post(
            "/api/v1/auth/users",
            headers={CSRF_HEADER_NAME: "wrong-token"},
            json={"username": "u_new", "password": "NewUserPass!2026", "role": "viewer"},
        )
        assert r_bad_csrf.status_code == 403

        # Cross-origin Origin header -> 403
        r_cross = client.post(
            "/api/v1/auth/users",
            headers={CSRF_HEADER_NAME: csrf_token, "Origin": "https://evil.example.com"},
            json={"username": "u_new", "password": "NewUserPass!2026", "role": "viewer"},
        )
        assert r_cross.status_code == 403
        assert r_cross.json()["error"]["code"] == "csrf_origin_mismatch"

        # Valid CSRF + same-origin + mandatory email -> 201
        r_ok = client.post(
            "/api/v1/auth/users",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={
                "username": "u_new",
                "email": "u_new@ruiinsurance.com",
                "password": "NewUserPass!2026",
                "role": "viewer",
                "orgName": "北京分公司",
            },
        )
        assert r_ok.status_code == 201
        assert r_ok.json()["data"]["email"] == "u_new@ruiinsurance.com"
        assert r_ok.json()["data"]["orgName"] == "北京分公司"

        # Missing email rejected (400); duplicate email rejected (409); null email on PATCH rejected (400)
        assert client.post(
            "/api/v1/auth/users",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"username": "u_no_email", "password": "NewUserPass!2026", "role": "viewer"},
        ).status_code == 400
        assert client.post(
            "/api/v1/auth/users",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={
                "username": "u_dup_email",
                "email": "U_NEW@ruiinsurance.com",
                "password": "NewUserPass!2026",
                "role": "viewer",
            },
        ).status_code == 409
        assert client.patch(
            "/api/v1/auth/users/u_new",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"email": None},
        ).status_code == 400

        # Cannot demote or disable the last active admin
        assert client.patch(
            "/api/v1/auth/users/admin_s1",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"role": "reviewer"},
        ).status_code == 400
        assert client.patch(
            "/api/v1/auth/users/admin_s1",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"isActive": False},
        ).status_code == 400

        # Single active admin policy: cannot create a second admin or promote another account to admin
        r_dup_admin = client.post(
            "/api/v1/auth/users",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={
                "username": "second_admin",
                "email": "second_admin@ruiinsurance.com",
                "password": "SecondAdmin!2026",
                "role": "admin",
                "orgName": "总公司",
            },
        )
        assert r_dup_admin.status_code == 409
        r_promote = client.patch(
            "/api/v1/auth/users/u_new",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"role": "admin"},
        )
        assert r_promote.status_code == 409

        # Login via bound email (case-insensitive) succeeds
        user_client = TestClient(app)
        r_email_login = user_client.post(
            "/api/v1/auth/login",
            json={"username": "U_NEW@RUIINSURANCE.COM", "password": "NewUserPass!2026"},
        )
        assert r_email_login.status_code == 200
        assert r_email_login.json()["data"]["username"] == "u_new"

        # Disabling user revokes existing sessions immediately
        assert client.patch(
            "/api/v1/auth/users/u_new",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"isActive": False},
        ).status_code == 200
        assert user_client.get("/api/v1/auth/me").status_code == 401

        # Logout revokes session -> subsequent /auth/me returns 401
        r_logout = client.delete("/api/v1/sessions/current", headers={CSRF_HEADER_NAME: csrf_token})
        assert r_logout.status_code == 204
        assert client.get("/api/v1/auth/me").status_code == 401


def test_login_rate_limit_429_and_admin_token_bypass_abolished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify login rate limiting (429) and that static ADMIN_ACCESS_TOKEN cannot bypass RBAC."""
    app = _build_s1_app(tmp_path, monkeypatch, admin_access_token="legacy-secret-token-xyz")
    with TestClient(app) as client:
        # Static ADMIN_ACCESS_TOKEN must NOT bypass auth on admin endpoints
        r_bypass = client.get(
            "/api/v1/audit-logs",
            headers={"X-Admin-Token": "legacy-secret-token-xyz"},
        )
        assert r_bypass.status_code == 401

        # Brute-force login triggers 429
        statuses = []
        for _ in range(9):
            r = client.post(
                "/api/v1/auth/login",
                json={"username": "admin_s1", "password": "wrong-password"},
            )
            statuses.append(r.status_code)
        assert statuses[:8] == [401] * 8
        assert statuses[8] == 429


def test_audit_operator_cannot_be_forged_and_non_admin_settings_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify X-Operator-Name forgery is ignored, batch.py:653 works, and viewer gets redacted settings."""
    app = _build_s1_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        with app.state.session_factory() as sess:
            create_user(sess, username="viewer_s1", email="viewer_s1@ruiinsurance.com", password="ViewerPass!2026", role="viewer")
            sess.commit()

        # Login as admin and attempt to forge X-Operator-Name
        r_login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin_s1", "password": "StrongPassword!2026"},
        )
        assert r_login.status_code == 200
        csrf = client.cookies.get(CSRF_COOKIE_NAME)

        r_put = client.put(
            "/api/v1/workbench-settings",
            headers={CSRF_HEADER_NAME: csrf, "X-Operator-Name": "FORGED_ATTACKER"},
            json={"scheduleEnabled": False},
        )
        assert r_put.status_code == 200

        r_logs = client.get("/api/v1/audit-logs")
        assert r_logs.status_code == 200
        raw_data = r_logs.json()["data"]
        items = raw_data if isinstance(raw_data, list) else (raw_data.get("logs") or raw_data.get("items") or [])
        update_log = next(i for i in items if i["action"] == "UPDATE_SETTINGS")
        assert update_log["operator"] == "admin_s1"
        assert update_log["operator"] != "FORGED_ATTACKER"

        # Non-admin viewer GET /workbench-settings must NOT expose alerts/SMTP config
        vc = TestClient(app)
        assert vc.post(
            "/api/v1/auth/login",
            json={"username": "viewer_s1", "password": "ViewerPass!2026"},
        ).status_code == 200
        r_vs = vc.get("/api/v1/workbench-settings")
        assert r_vs.status_code == 200
        settings_payload = r_vs.json()["data"]["settings"]
        assert "alerts" not in settings_payload
        assert "focusFields" in settings_payload

        # Service Account cannot be created with admin:* scope
        r_bad_sa = client.post(
            "/api/v1/auth/service-accounts",
            headers={CSRF_HEADER_NAME: csrf},
            json={"name": "bad-sa", "scopes": ["admin:*"]},
        )
        assert r_bad_sa.status_code == 400


def test_m0_def_12_production_security_config_guard():
    """Verify hardcoded test IP and weak default password are flagged in non-SQLite config."""
    bad = Settings(
        database_url="mysql+pymysql://u:p@10.17.131.71:3306/civs",
        bootstrap_admin_password="Admin@123",
    )
    issues = validate_production_security_config(bad, strict=False)
    assert any("weak default password" in i for i in issues)
    assert any("10.17.131.71" in i for i in issues)
    with pytest.raises(RuntimeError):
        validate_production_security_config(bad, strict=True)


def test_alembic_s1_migration_offline_sql_export():
    """Verify Alembic offline --sql export for 20261213_0004:20261213_0005 generates CREATE TABLE service_accounts."""
    backend_dir = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["DATABASE_URL"] = "mysql+pymysql://readonly:placeholder@127.0.0.1:3306/civs_offline"
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "20261213_0004:20261213_0005", "--sql"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"alembic --sql failed: {proc.stderr}"
    assert "CREATE TABLE service_accounts" in proc.stdout
    assert "token_hash" in proc.stdout


def test_legacy_bootstrap_admin_promoted_from_reviewer_to_admin_and_can_trigger_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Pre-S1 databases created bootstrap admin (e.g. linbowen) with role='reviewer'; startup must promote it to admin."""
    from sqlalchemy import select
    from app.models.identity import UserRow
    from app.services.auth import ensure_bootstrap_admin, ensure_user, verify_password

    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    reset_login_rate_limiter()
    db_path = tmp_path / "legacy_bootstrap.db"
    db_url = f"sqlite+pysqlite:///{db_path.as_posix()}"

    # 1. Simulate legacy pre-S1 database where linbowen already exists with role='reviewer'
    seed_app = create_app(
        Settings(
            database_url=db_url,
            bootstrap_admin_username="linbowen",
            bootstrap_admin_password="",
            batch_schedule_enabled=False,
        )
    )
    with TestClient(seed_app):
        with seed_app.state.session_factory() as sess:
            ensure_user(sess, "linbowen", "LegacyPass!2026", role="reviewer")
            sess.commit()

    # 2. Restart with bootstrap_admin_username='linbowen' and password set -> must promote to admin without altering password
    upgraded_app = create_app(
        Settings(
            database_url=db_url,
            bootstrap_admin_username="linbowen",
            bootstrap_admin_password="DifferentBootstrapPass!2026",
            batch_schedule_enabled=False,
        )
    )
    with TestClient(upgraded_app) as client:
        with upgraded_app.state.session_factory() as sess:
            row = sess.scalar(select(UserRow).where(UserRow.username == "linbowen"))
            assert row is not None
            assert row.role == "admin"
            assert verify_password("LegacyPass!2026", row.password_hash)

        login_resp = client.post("/api/v1/auth/login", json={"username": "linbowen", "password": "LegacyPass!2026"})
        assert login_resp.status_code == 200
        assert login_resp.json()["data"]["role"] == "admin"

        csrf = client.cookies.get(CSRF_COOKIE_NAME) or ""
        batch_resp = client.post(
            "/api/v1/batch/jobs",
            headers={CSRF_HEADER_NAME: csrf},
            json={"async": True},
        )
        # Must NOT be blocked by RBAC 403 ("当前身份权限不足，禁止访问该接口")
        assert batch_resp.status_code != 403

    # 3. Also verify fallback promotion when BOOTSTRAP_ADMIN_PASSWORD is empty and no admin exists yet,
    #    while NOT re-promoting if another admin already exists.
    with upgraded_app.state.session_factory() as sess:
        row = sess.scalar(select(UserRow).where(UserRow.username == "linbowen"))
        assert row is not None
        row.role = "reviewer"
        sess.commit()

        ensure_bootstrap_admin(sess, username="linbowen", password="")
        sess.commit()
        row = sess.scalar(select(UserRow).where(UserRow.username == "linbowen"))
        assert row is not None and row.role == "admin"

        # If another active admin exists and bootstrap password is empty, intentional demotion/deactivation is respected
        # (even for historical default username 'linbowen' — zero hardcoded privilege overrides).
        ensure_user(sess, "other_admin", "OtherAdmin!2026", email="other_admin@ruiinsurance.com", role="admin")
        row.role = "reviewer"
        row.is_active = False
        sess.commit()

        boot_noop = ensure_bootstrap_admin(sess, username="linbowen", password="")
        sess.commit()
        row = sess.scalar(select(UserRow).where(UserRow.username == "linbowen"))
        assert boot_noop is None
        assert row is not None and row.role == "reviewer" and row.is_active is False

        # If the other admin is disabled (zero active admins remain), recovery activates and returns audit metadata
        other = sess.scalar(select(UserRow).where(UserRow.username == "other_admin"))
        assert other is not None
        other.is_active = False
        sess.commit()

        boot_rec = ensure_bootstrap_admin(sess, username="linbowen", password="")
        sess.commit()
        row = sess.scalar(select(UserRow).where(UserRow.username == "linbowen"))
        assert boot_rec is not None and boot_rec["action"] == "BOOTSTRAP_ADMIN_RECOVERED"
        assert row is not None and row.role == "admin" and row.is_active is True


def test_selective_report_push_dedup_validation_and_audit_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify selective report push resolves role+user union with email dedup, enforces validation, and audits SENT/FAILED."""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models.audit import AuditLogRow
    from app.models.records import VerificationRecordRow
    from app.models.reliability import ReportPushLogRow
    from app.services import report_push as rp_svc

    app = _build_s1_app(tmp_path, monkeypatch)
    sent_mails: list[dict] = []
    monkeypatch.setattr(rp_svc, "send_smtp_mail", lambda **kw: sent_mails.append(kw))

    with TestClient(app) as client:
        with app.state.session_factory() as sess:
            create_user(sess, username="rev_push", email="rev_push@ruiinsurance.com", password="ReviewerPass!2026", role="reviewer")
            create_user(sess, username="aud_push", email="aud_push@ruiinsurance.com", password="AuditorPass!2026", role="auditor")
            create_user(sess, username="dis_push", email="dis_push@ruiinsurance.com", password="DisabledPass!2026", role="auditor")
            from app.services.auth import update_user
            update_user(sess, username="dis_push", is_active=False)
            now = datetime.now(timezone.utc)
            sess.add(
                VerificationRecordRow(
                    id="VR-20261222-ABCDEF",
                    created_at=now,
                    updated_at=now,
                    policy_no="POL-PUSH-001",
                    mode="THREE_WAY_REAL",
                    verdict="PASS",
                    reviewer="rev_push",
                    notes="",
                    stats={"diffCount": 0, "blockerCount": 0},
                    vision_models_used=[],
                    checks_snapshot=[],
                    top_diffs_summary=[],
                )
            )
            sess.commit()

        assert client.post("/api/v1/auth/login", json={"username": "admin_s1", "password": "StrongPassword!2026"}).status_code == 200
        csrf = client.cookies.get(CSRF_COOKIE_NAME)

        # Validation: empty recipients -> 400; invalid format -> 400
        assert client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: csrf},
            json={"reportType": "verification_record", "reportIds": ["VR-20261222-ABCDEF"], "targetRoles": [], "targetUsernames": []},
        ).status_code == 400
        assert client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: csrf},
            json={"reportType": "verification_record", "reportIds": ["VR-20261222-ABCDEF"], "targetRoles": ["auditor"], "reportFormat": "xlsx"},
        ).status_code == 400

        # Seed synthetic SMTP settings (send_smtp_mail is monkeypatched)
        with app.state.session_factory() as sess:
            from app.services.workbench_settings import ensure_settings
            ws = ensure_settings(sess, app.state.settings)
            ws.alerts_json = {
                **(ws.alerts_json or {}),
                "smtpHost": "smtp.test.local",
                "smtpPort": 587,
                "smtpUseTls": True,
                "smtpUsername": "noreply@ruiinsurance.com",
                "smtpPassword": "test-password",
            }
            sess.commit()

        # Recipients endpoint excludes disabled user
        r_rec = client.get("/api/v1/report-pushes/recipients")
        assert r_rec.status_code == 200
        usernames = {u["username"] for u in r_rec.json()["data"]["users"]}
        assert {"rev_push", "aud_push", "admin_s1"} <= usernames
        assert "dis_push" not in usernames

        # Push selecting role='auditor' + explicit username='aud_push' + 'rev_push' -> deduplicates aud_push
        r_push = client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: csrf},
            json={
                "reportType": "verification_record",
                "reportIds": ["VR-20261222-ABCDEF"],
                "targetRoles": ["auditor"],
                "targetUsernames": ["aud_push", "rev_push", "dis_push"],
                "reportFormat": "summary",
                "note": "请核查推送结果",
            },
        )
        assert r_push.status_code == 201, r_push.text
        data = r_push.json()["data"]
        assert data["ok"] is True
        assert data["recipientCount"] == 2
        assert len(sent_mails) == 1
        assert set(sent_mails[0]["recipients"]) == {"aud_push@ruiinsurance.com", "rev_push@ruiinsurance.com"}

        # Audit log & push log persisted
        with app.state.session_factory() as sess:
            push_rows = list(sess.scalars(select(ReportPushLogRow)).all())
            audit_rows = list(sess.scalars(select(AuditLogRow).where(AuditLogRow.action == "REPORT_PUSH")).all())
        assert len(push_rows) == 1 and push_rows[0].status == "SENT"
        assert len(audit_rows) == 1

        # SMTP failure recorded as FAILED with HTTP 502
        def _boom(**_kw):
            raise RuntimeError("smtp down")

        monkeypatch.setattr(rp_svc, "send_smtp_mail", _boom)
        r_fail = client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: csrf},
            json={
                "reportType": "verification_record",
                "reportIds": ["VR-20261222-ABCDEF"],
                "targetUsernames": ["rev_push"],
                "reportFormat": "summary",
            },
        )
        assert r_fail.status_code == 502
        with app.state.session_factory() as sess:
            statuses = [r.status for r in sess.scalars(select(ReportPushLogRow).order_by(ReportPushLogRow.created_at.asc())).all()]
        assert statuses == ["SENT", "FAILED"]

        # DNS ApiError raised inside outbox delivery is preserved verbatim (not double-wrapped)
        from app.services.records import ApiError

        def _dns_fail(**_kw):
            raise ApiError(502, "smtp_dns_error", "无法解析 SMTP 主机「smtp.test.local:587」")

        monkeypatch.setattr(rp_svc, "send_smtp_mail", _dns_fail)
        r_dns = client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: csrf},
            json={
                "reportType": "verification_record",
                "reportIds": ["VR-20261222-ABCDEF"],
                "targetUsernames": ["rev_push"],
                "reportFormat": "summary",
            },
        )
        assert r_dns.status_code == 502
        err = r_dns.json()["error"]
        assert err["code"] == "smtp_dns_error"
        assert "smtp.test.local:587" in err["message"]

        # Admin-only @ruiinsurance.com temporary email push
        monkeypatch.setattr(rp_svc, "send_smtp_mail", lambda **kw: sent_mails.append(kw))
        sent_mails.clear()

        rec_admin = client.get("/api/v1/report-pushes/recipients").json()["data"]
        assert rec_admin["canUseExtraEmails"] is True
        assert rec_admin["allowedExtraEmailDomain"] == "@ruiinsurance.com"

        # Non-@ruiinsurance.com / spoofed / invalid domains MUST be rejected with 400 (no mail sent)
        for bad_emails in (
            ["external@gmail.com"],
            ["valid@ruiinsurance.com", "evil@notruiinsurance.com"],
            ["a@sub.ruiinsurance.com"],
            ["a@ruiinsurance.com.evil.com"],
            ["not-an-email"],
        ):
            r_bad = client.post(
                "/api/v1/report-pushes",
                headers={CSRF_HEADER_NAME: csrf},
                json={
                    "reportType": "verification_record",
                    "reportIds": ["VR-20261222-ABCDEF"],
                    "extraEmails": bad_emails,
                    "reportFormat": "summary",
                },
            )
            assert r_bad.status_code == 400, (bad_emails, r_bad.text)
        assert len(sent_mails) == 0

        # Valid corporate-only temp emails succeed and deduplicate against existing system user
        r_temp = client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: csrf},
            json={
                "reportType": "verification_record",
                "reportIds": ["VR-20261222-ABCDEF"],
                "targetUsernames": ["rev_push"],
                "extraEmails": ["TEMP_USER@RUIINSURANCE.COM", "rev_push@ruiinsurance.com"],
                "reportFormat": "summary",
            },
        )
        assert r_temp.status_code == 201, r_temp.text
        assert r_temp.json()["data"]["recipientCount"] == 2
        assert set(sent_mails[0]["recipients"]) == {"rev_push@ruiinsurance.com", "temp_user@ruiinsurance.com"}

        # Reviewer MUST NOT be allowed to use extraEmails (403)
        rev_client = TestClient(app)
        assert rev_client.post(
            "/api/v1/auth/login",
            json={"username": "rev_push", "password": "ReviewerPass!2026"},
        ).status_code == 200
        rev_csrf = rev_client.cookies.get(CSRF_COOKIE_NAME)
        rec_rev = rev_client.get("/api/v1/report-pushes/recipients").json()["data"]
        assert rec_rev["canUseExtraEmails"] is False
        r_rev_extra = rev_client.post(
            "/api/v1/report-pushes",
            headers={CSRF_HEADER_NAME: rev_csrf},
            json={
                "reportType": "verification_record",
                "reportIds": ["VR-20261222-ABCDEF"],
                "extraEmails": ["anyone@ruiinsurance.com"],
                "reportFormat": "summary",
            },
        )
        assert r_rev_extra.status_code == 403
