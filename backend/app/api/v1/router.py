from fastapi import APIRouter

from app.api.v1.analytics import router as analytics_router
from app.api.v1.auth import router as auth_router, sessions_router as sessions_router
from app.api.v1.batch import router as batch_router
from app.api.v1.compare import router as compare_router
from app.api.v1.document_ai import router as document_ai_router
from app.api.v1.governance import router as governance_router
from app.api.v1.health import router as health_router
from app.api.v1.home import router as home_router
from app.api.v1.pdf import router as pdf_router
from app.api.v1.pdf_compare import router as pdf_compare_router
from app.api.v1.records import restore_alias_router, router as records_router
from app.api.v1.report_push import router as report_push_router
from app.api.v1.roadmap import router as roadmap_router
from app.api.v1.workbench_settings import router as workbench_settings_router

router = APIRouter()
router.include_router(health_router)
router.include_router(home_router)
router.include_router(auth_router)
router.include_router(sessions_router)
router.include_router(analytics_router)
router.include_router(records_router)
router.include_router(restore_alias_router)
router.include_router(report_push_router)
router.include_router(governance_router)
router.include_router(document_ai_router)
router.include_router(roadmap_router)
router.include_router(pdf_router)
router.include_router(pdf_compare_router)
router.include_router(compare_router)
router.include_router(batch_router)
router.include_router(workbench_settings_router)
