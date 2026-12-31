"""Declarative RBAC, Service Account, Cookie + CSRF & default-deny policy engine (ADR-01 / Track S1 + Phase 1A + 4-role RBAC v2).

Security invariants:
- Exact 3-endpoint public whitelist:
    1. GET  /api/v1/health
    2. POST /api/v1/auth/login
    3. POST /api/v1/sessions
- All other API v1 endpoints default-deny anonymous access (HTTP 401).
- Four human roles: viewer, reviewer, auditor (orthogonal read-only audit), admin (new users default to viewer).
- Independent Service Account (`svc:<name>`) authenticated via `Authorization: Bearer`
  with strict minimal Scope whitelist (never admin:* by default; CSRF-exempt).
- Browser Cookie sessions (`HttpOnly; SameSite=Lax`) enforce double-submit CSRF
  (`X-CSRF-Token` == `civs_csrf` cookie + Origin/Referer same-origin check) on
  state-changing methods (POST/PUT/PATCH/DELETE -> 403).
- `ADMIN_ACCESS_TOKEN` universal bypass and client-forged `X-Operator-Name` are abolished.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

SESSION_COOKIE_NAME = "civs_session"
CSRF_COOKIE_NAME = "civs_csrf"
CSRF_HEADER_NAME = "x-csrf-token"

VALID_ROLES = frozenset({"viewer", "reviewer", "auditor", "admin"})
ALL_ROLES = frozenset({"viewer", "reviewer", "auditor", "admin"})
REVIEWER_PLUS = frozenset({"reviewer", "admin"})
AUDITOR_PLUS = frozenset({"auditor", "admin"})
REVIEWER_OR_AUDITOR_PLUS = frozenset({"reviewer", "auditor", "admin"})
ADMIN_ONLY = frozenset({"admin"})

STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

PUBLIC_ENDPOINTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/sessions"),
    }
)


@dataclass(frozen=True)
class RoutePolicy:
    method: str
    path_template: str
    pattern: re.Pattern[str]
    public: bool
    roles: frozenset[str]
    scopes: frozenset[str]
    requires_csrf: bool


def _compile_template(path_template: str) -> re.Pattern[str]:
    escaped = re.escape(path_template)
    # Replace \{param\} with single path segment regex
    regex = re.sub(r"\\\{[^}]+\\\}", r"[^/]+", escaped)
    return re.compile(rf"^{regex}$")


def _p(
    method: str,
    path_template: str,
    *,
    public: bool = False,
    roles: frozenset[str] = frozenset(),
    scopes: frozenset[str] = frozenset(),
    requires_csrf: bool | None = None,
) -> RoutePolicy:
    m = method.upper()
    csrf = (m in STATE_CHANGING_METHODS and not public) if requires_csrf is None else requires_csrf
    return RoutePolicy(
        method=m,
        path_template=path_template,
        pattern=_compile_template(path_template),
        public=public,
        roles=roles,
        scopes=scopes,
        requires_csrf=csrf,
    )


# Exact 79-endpoint API v1 policy table aligned 1:1 with docs/audit/API_ROUTE_PERMISSION_MATRIX.md
ROUTE_POLICIES: tuple[RoutePolicy, ...] = (
    # 2.1 Health, Home, Auth & Sessions (7)
    _p("GET", "/api/v1/health", public=True),
    _p("GET", "/api/v1/home/summary", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/auth/login", public=True),
    _p("GET", "/api/v1/auth/me", roles=ALL_ROLES),
    _p("POST", "/api/v1/sessions", public=True),
    _p("GET", "/api/v1/sessions/current", roles=ALL_ROLES),
    _p("DELETE", "/api/v1/sessions/current", roles=ALL_ROLES),
    # S1 Admin identity/session/service-account management endpoints
    _p("GET", "/api/v1/auth/users", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/auth/users", roles=ADMIN_ONLY),
    _p("PATCH", "/api/v1/auth/users/{username}", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/auth/users/{username}/revoke-sessions", roles=ADMIN_ONLY),
    _p("GET", "/api/v1/auth/service-accounts", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/auth/service-accounts", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/auth/service-accounts/{account_id}/revoke", roles=ADMIN_ONLY),
    # 2.2 Analytics & Verification Records (14)
    _p("GET", "/api/v1/analytics/overview", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/verification-records", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/verification-records/{record_id}", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/verification-records/{record_id}/round-diff", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/verification-records", roles=REVIEWER_PLUS),
    _p("PATCH", "/api/v1/verification-records/{record_id}", roles=REVIEWER_PLUS),
    _p("DELETE", "/api/v1/verification-records/{record_id}", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/verification-records/{record_id}/restore", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/verification-records/{record_id}/restorations", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/verification-records/exports", roles=REVIEWER_PLUS, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/verification-records/{record_id}/evidence", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/records/export", roles=REVIEWER_PLUS, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/records/{record_id}/evidence", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/records/{record_id}/restore", roles=ADMIN_ONLY),
    # 2.2b Selective Comparison Report Push (3)
    _p("GET", "/api/v1/report-pushes/recipients", roles=REVIEWER_PLUS, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/report-pushes", roles=REVIEWER_OR_AUDITOR_PLUS, scopes=frozenset({"report:read", "audit:read"})),
    _p("POST", "/api/v1/report-pushes", roles=REVIEWER_PLUS, scopes=frozenset({"batch:notify"})),
    # 2.3 Governance, Audit, Ignore Rules, Evidence & Roadmap (15)
    _p("GET", "/api/v1/audit-logs", roles=AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("POST", "/api/v1/audit-logs/export-event", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/audit-logs", roles=REVIEWER_PLUS),
    _p("GET", "/api/v1/system/status", roles=AUDITOR_PLUS, scopes=frozenset({"health:read"})),
    _p("POST", "/api/v1/system/cleanup-files", roles=ADMIN_ONLY, scopes=frozenset({"cleanup:run"})),
    _p("POST", "/api/v1/system/file-cleanups", roles=ADMIN_ONLY, scopes=frozenset({"cleanup:run"})),
    _p("GET", "/api/v1/ignore-rules", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/ignore-rules", roles=ADMIN_ONLY),
    _p("PATCH", "/api/v1/ignore-rules/{rule_id}", roles=ADMIN_ONLY),
    _p("DELETE", "/api/v1/ignore-rules/{rule_id}", roles=ADMIN_ONLY),
    _p("GET", "/api/v1/evidence/{record_id}/{filename}", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/roadmap-entries", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/roadmap-entries", roles=ADMIN_ONLY),
    _p("PATCH", "/api/v1/roadmap-entries/{entry_id}", roles=ADMIN_ONLY),
    _p("DELETE", "/api/v1/roadmap-entries/{entry_id}", roles=ADMIN_ONLY),
    # 2.3b Phase 1 / L1 Governance Routes (8)
    _p("GET", "/api/v1/governance/outbox", roles=AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("POST", "/api/v1/governance/outbox/recover", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/governance/outbox/{item_id}/replay", roles=ADMIN_ONLY),
    _p("GET", "/api/v1/governance/ai-logs", roles=AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("POST", "/api/v1/governance/ai-probe", roles=ADMIN_ONLY, scopes=frozenset({"health:read"})),
    _p("GET", "/api/v1/governance/legal-holds", roles=AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("POST", "/api/v1/governance/legal-holds", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/governance/legal-holds/{hold_id}/release", roles=ADMIN_ONLY),
    # 2.3c Document AI (PaddleOCR-VL-1.8 / PP-OCRv5 & Reference Document Profiler) Routes (14)
    _p("GET", "/api/v1/document-ai/status", roles=AUDITOR_PLUS, scopes=frozenset({"health:read"})),
    _p("GET", "/api/v1/document-ai/observability", roles=AUDITOR_PLUS, scopes=frozenset({"health:read", "audit:read"})),
    _p("POST", "/api/v1/document-ai/health-check", roles=ADMIN_ONLY, scopes=frozenset({"health:read"})),
    _p("POST", "/api/v1/document-ai/circuit-breaker/reset", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/document-ai/remote-busy/ack-idle", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/document-ai/cache/clear", roles=ADMIN_ONLY),
    _p("GET", "/api/v1/document-ai/profiles", roles=AUDITOR_PLUS, scopes=frozenset({"report:read", "audit:read"})),
    _p("GET", "/api/v1/document-ai/profiles/{template_id}", roles=AUDITOR_PLUS, scopes=frozenset({"report:read", "audit:read"})),
    _p("POST", "/api/v1/document-ai/profiles/from-task/{task_id}", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("PATCH", "/api/v1/document-ai/profiles/{template_id}/review", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("GET", "/api/v1/document-ai/tasks/{task_id}", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/document-ai/tasks/{task_id}/profile", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("POST", "/api/v1/document-ai/tasks/{task_id}/run", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("POST", "/api/v1/document-ai/tasks/{task_id}/cancel", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    # 2.4 PDF Legacy & Multi-Channel Compare Tasks (20 + 2 E0 evidence pagination endpoints)
    _p("GET", "/api/v1/pdf/vision-health", roles=ALL_ROLES, scopes=frozenset({"health:read"})),
    _p("POST", "/api/v1/pdf/recognize-page", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/page-recognitions", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/recognize-batch", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/page-recognition-batches", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/compare-page", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/page-comparisons", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/one-click-page", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/page-audits", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf/final-verify", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("POST", "/api/v1/pdf/final-verifications", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("POST", "/api/v1/pdf-compare/tasks", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("GET", "/api/v1/pdf-compare/tasks", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/pdf-compare/tasks/{task_id}", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/pdf-compare/tasks/{task_id}/raw-evidences", roles=REVIEWER_OR_AUDITOR_PLUS, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/pdf-compare/tasks/{task_id}/evidence-relations", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/pdf-compare/tasks/{task_id}/heatmaps/{name}", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/pdf-compare/tasks/{task_id}/report", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/pdf-compare/ai-invocations", roles=REVIEWER_OR_AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("PATCH", "/api/v1/pdf-compare/tasks/{task_id}/diffs/{diff_id}", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/pdf-compare/tasks/{task_id}/cancel", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("POST", "/api/v1/pdf-compare/tasks/{task_id}/cancellations", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    # 2.4b Phase 1A Unified Multi-Format Compare Platform Routes (8)
    _p("GET", "/api/v1/compare/capabilities", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("POST", "/api/v1/compare/detect", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("POST", "/api/v1/compare/tasks", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    _p("GET", "/api/v1/compare/tasks", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/compare/tasks/{task_id}", roles=ALL_ROLES, scopes=frozenset({"report:read", "compare:run"})),
    _p("GET", "/api/v1/compare/tasks/{task_id}/evidences", roles=REVIEWER_OR_AUDITOR_PLUS, scopes=frozenset({"report:read"})),
    _p("PATCH", "/api/v1/compare/tasks/{task_id}/diffs/{diff_id}", roles=REVIEWER_PLUS),
    _p("POST", "/api/v1/compare/tasks/{task_id}/cancel", roles=REVIEWER_PLUS, scopes=frozenset({"compare:run"})),
    # 2.5 Batch & Workbench Settings (24)
    _p("GET", "/api/v1/batch/health", roles=ALL_ROLES, scopes=frozenset({"health:read", "batch:trigger"})),
    _p("POST", "/api/v1/batch/connections/check", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("POST", "/api/v1/batch/run", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("POST", "/api/v1/batch/jobs", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("GET", "/api/v1/batch/jobs", roles=ALL_ROLES, scopes=frozenset({"report:read", "batch:trigger"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}", roles=ALL_ROLES, scopes=frozenset({"report:read", "batch:trigger"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/report", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/ledger-report", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/batch/ledger-reports", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/email-attachment-summary", roles=ADMIN_ONLY, scopes=frozenset({"batch:notify"})),
    _p("POST", "/api/v1/batch/jobs/{job_id}/email-notifications", roles=ADMIN_ONLY, scopes=frozenset({"batch:notify"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/items", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/findings", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/events", roles=ALL_ROLES, scopes=frozenset({"report:read", "audit:read"})),
    _p("GET", "/api/v1/batch/items/{item_id}", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("GET", "/api/v1/batch/jobs/{job_id}/items/{item_id}/ai-trace", roles=REVIEWER_OR_AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("GET", "/api/v1/batch/items/{item_id}/ai-trace", roles=REVIEWER_OR_AUDITOR_PLUS, scopes=frozenset({"audit:read"})),
    _p("POST", "/api/v1/batch/jobs/{job_id}/cancel", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("POST", "/api/v1/batch/jobs/{job_id}/cancellations", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("GET", "/api/v1/batch/downloads", roles=ALL_ROLES, scopes=frozenset({"report:read"})),
    _p("POST", "/api/v1/batch/jobs/{job_id}/resume", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("POST", "/api/v1/batch/jobs/{job_id}/runs", roles=ADMIN_ONLY, scopes=frozenset({"batch:trigger"})),
    _p("GET", "/api/v1/workbench-settings", roles=ALL_ROLES),
    _p("PUT", "/api/v1/workbench-settings", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/workbench-settings/test-email", roles=ADMIN_ONLY),
    _p("POST", "/api/v1/workbench-settings/email-tests", roles=ADMIN_ONLY),
)


def match_route_policy(method: str, path: str) -> RoutePolicy | None:
    m = method.upper()
    clean_path = path.rstrip("/") or "/"
    for policy in ROUTE_POLICIES:
        if policy.method == m and policy.pattern.match(clean_path):
            return policy
    return None


def verify_same_origin(origin_or_referer: str | None, host_header: str | None) -> bool:
    """Verify Origin/Referer matches request Host for Cookie-based state-changing requests."""
    if not origin_or_referer:
        return True
    try:
        parsed = urlparse(origin_or_referer)
        req_host = (host_header or "").strip().lower()
        origin_host = (parsed.netloc or "").strip().lower()
        if not origin_host or not req_host:
            return False
        # Allow exact match or host-without-default-port match
        if origin_host == req_host:
            return True
        return origin_host.split(":")[0] == req_host.split(":")[0] and origin_host in {
            req_host,
            f"{req_host}:80",
            f"{req_host}:443",
        }
    except Exception:
        return False


def authorize_principal(policy: RoutePolicy, principal: dict[str, Any]) -> bool:
    """Check whether authenticated human user or service account is permitted by policy."""
    actor_type = principal.get("actorType")
    if actor_type == "user":
        role = str(principal.get("role") or "").strip().lower()
        return role in policy.roles
    if actor_type == "service":
        scopes = set(principal.get("scopes") or [])
        return bool(policy.scopes and (scopes & policy.scopes))
    return False


_HARDCODED_TEST_IPS = ("10.17.131.71", "10.17.131.83")
_WEAK_DEFAULT_PASSWORDS = frozenset({"Admin@123", "admin123", "123456", "password"})


def validate_production_security_config(settings: Any, *, strict: bool | None = None) -> list[str]:
    """M0-DEF-12 guard: detect hardcoded test IPs / weak default bootstrap password in non-local deployments."""
    import os

    issues: list[str] = []
    db_url = str(getattr(settings, "database_url", "") or "")
    if db_url.startswith("sqlite") and strict is not True:
        return issues

    pwd = str(getattr(settings, "bootstrap_admin_password", "") or "")
    if pwd in _WEAK_DEFAULT_PASSWORDS:
        issues.append("BOOTSTRAP_ADMIN_PASSWORD uses weak default password")

    for field_name in ("database_url", "oracle_dsn", "pub_email_mysql_host", "s3_endpoint_url"):
        val = str(getattr(settings, field_name, "") or "")
        for ip in _HARDCODED_TEST_IPS:
            if ip in val:
                issues.append(f"{field_name} contains hardcoded test IP {ip}")

    enforce_strict = (
        strict if strict is not None else (os.getenv("CIVS_STRICT_PRODUCTION_CONFIG", "").strip() == "1")
    )
    if issues and enforce_strict:
        raise RuntimeError("Production security config check failed: " + "; ".join(issues))
    return issues
