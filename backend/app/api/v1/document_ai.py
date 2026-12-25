"""Document AI diagnostics, observability & controlled circuit-breaker endpoints (`/api/v1/document-ai/*`).

Design invariants:
- Lightweight read endpoints NEVER trigger blocking remote inference.
- `GET /status` uses cached health by default; live probe requires `?probe=true`.
- Never exposes `DOCUMENT_AI_AUTH_TOKEN`, raw Base64, or remote host filesystem paths.
- Never provides any endpoint that restarts or switches remote Paddle server profiles.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import require_admin_access
from app.services.document_ai import get_document_ai_service

router = APIRouter(prefix="/document-ai", tags=["document-ai"])


@router.get("/status")
def read_document_ai_status(
    probe: bool = Query(default=False, description="是否执行一次实时 /health 探活"),
) -> dict[str, Any]:
    svc = get_document_ai_service()
    return {"data": svc.get_diagnostics_snapshot(force_health_probe=probe)}


@router.get("/observability")
def read_document_ai_observability() -> dict[str, Any]:
    svc = get_document_ai_service()
    return {"data": svc.get_observability_snapshot()}


@router.post("/health-check")
def run_document_ai_health_check() -> dict[str, Any]:
    svc = get_document_ai_service()
    health = svc.check_health(force_probe=True)
    return {"data": {"health": health.to_dict()}}


@router.post("/circuit-breaker/reset", dependencies=[Depends(require_admin_access)])
def reset_document_ai_circuit_breaker() -> dict[str, Any]:
    svc = get_document_ai_service()
    snapshot = svc.reset_circuit_breaker()
    return {"data": {"circuitBreaker": snapshot}}
