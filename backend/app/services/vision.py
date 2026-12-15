"""Compatibility routes for paused non-matrix AI features."""
from typing import Any

from app.services.model_scene import configured, platform_label, status as model_scene_status

MAX_BATCH_PAGES = 4
_CACHE: dict = {}


class VisionServiceError(Exception):
    def __init__(
        self,
        message: str,
        status_code: int = 500,
        is_quota_exhausted: bool = False,
        attempts: list[dict[str, Any]] | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.is_quota_exhausted = is_quota_exhausted
        self.attempts = attempts or []


def _model_scene_provider() -> dict[str, Any] | None:
    if not configured():
        return None
    return {
        "id": "ai-model-platform",
        "name": "AI 基座平台",
        "vendor": "Private Model Scene",
        "model": platform_label(),
        "tier": 0,
        "envKey": "MODEL_CLIENT_KEY",
        "role": "PDF 对比验证 / Domain 场景调用（GLM-5.3-Flash）",
        "kind": "model_scene",
        # 与 configured() 对齐，避免只用裸环境变量导致 health 分叉
        "api_key": "configured",
        "json_mode": False,
    }


def _providers() -> list[dict[str, Any]]:
    """只保留 AI 基座。不调用公有云或其他外部大模型。"""
    scene = _model_scene_provider()
    return [scene] if scene else []


def vision_health() -> dict[str, Any]:
    providers = []
    for item in _providers():
        providers.append(
            {
                "id": item["id"],
                "name": item["name"],
                "vendor": item["vendor"],
                "model": item["model"],
                "tier": item["tier"],
                "envKey": item["envKey"],
                "configured": bool(item["api_key"]),
                "role": item["role"],
            }
        )
    configured_count = sum(1 for item in providers if item["configured"])
    scene = model_scene_status()
    scene_ready = bool(scene["configured"])
    return {
        "configured": scene_ready,
        "visionConfigured": False,
        "imageEnabled": False,
        "pageAuditEnabled": False,
        "configuredCount": configured_count,
        "providers": providers,
        "modelPlatformConfigured": scene_ready,
        "modelPlatformModel": scene["model"],
        "modelPlatformName": scene["name"],
        "missingKeys": scene.get("missingKeys") or [],
        "invalidReason": scene.get("invalidReason") or "",
        "resolvedTokenUrl": scene.get("resolvedTokenUrl") or "",
        "resolvedCallUrl": scene.get("resolvedCallUrl") or "",
        "sendAppIdHeader": bool(scene.get("sendAppIdHeader", True)),
        "timeoutSeconds": scene.get("timeoutSeconds"),
        "circuitOpen": bool(scene.get("circuitOpen", False)),
        "circuitRemainingSeconds": scene.get("circuitRemainingSeconds") or 0,
        "tokenCached": bool(scene.get("tokenCached", False)),
        "recognizePrefer": "none",
        "recognizeFallback": "none",
        "maxBatchPages": MAX_BATCH_PAGES,
        "scenes": scene.get("scenes") or {},
        "sceneButtons": {
            "recognize": "页图识别",
            "audit": "文本裁定",
        },
        "orchestration": {
            "pageVerify": [],
            "allPagesVerify": [],
            "finalVerify": ["audit"],
        },
    }



def recognize_page(page_number: int, image_base64: str, mime_type: str | None = None,
                   vector_text_hint: str = "", section_hint: str = "", engine: str | None = None) -> dict:
    raise VisionServiceError("页图 AI 能力已关闭，此页图像未验证", 503)


def recognize_batch(pages: list[dict]) -> dict:
    raise VisionServiceError("页图 AI 能力已关闭，所提交页图未验证", 503)


def audit_page(page_number: int, old_elements: dict | None, new_elements: dict | None,
               xml_summary: dict | None, engine: str | None = None) -> dict:
    raise VisionServiceError("逐页 AI 复核已暂停，此页待复核", 503)


def one_click_verify_page(
    page_number: int, old_image_base64: str | None, new_image_base64: str | None,
    mime_type: str | None = None, old_elements: dict | None = None, new_elements: dict | None = None,
    xml_summary: dict | None = None, section_hint: str = "", engine: str | None = None,
) -> dict:
    raise VisionServiceError("页图 AI 能力已关闭，此页待复核", 503)
