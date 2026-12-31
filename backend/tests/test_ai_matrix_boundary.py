import ast
from pathlib import Path
import re
import subprocess

from fastapi.testclient import TestClient
import pytest

from app.services import model_scene, vision
from app.services.pdf_compare import semantic
from tests.test_model_scene import app_for_matrix, scene_server


@pytest.fixture
def block_transport(monkeypatch):
    monkeypatch.delenv('MODEL_DISABLE_BUILTIN', raising=False)
    for key in ('BASE_URL', 'TOKEN_URL', 'DOMAIN', 'APP_ID', 'CLIENT_KEY', 'CLIENT_SEC'):
        monkeypatch.setenv(f'MODEL_{key}', f'test-{key}')
    monkeypatch.setenv('MODEL_VERSION', '1.0')
    monkeypatch.setenv('MODEL_DOMAIN_AUDIT', 'audit')
    model_scene.clear_token_cache()

    def unexpected(*args, **kwargs):
        pytest.fail('A blocked capability reached HTTP')

    monkeypatch.setattr(model_scene._HTTP, 'open', unexpected)


def test_full_text_cannot_reach_scenes(block_transport):
    with pytest.raises(model_scene.ModelSceneError):
        model_scene.complete('', [{'type': 'text', 'text': 'Entire PDF'}], task='audit')


def test_image_capability_cannot_reach_scenes(block_transport, monkeypatch):
    monkeypatch.setenv('MODEL_IMAGE_PARAM', 'pageImage')
    with pytest.raises(vision.VisionServiceError, match='未验证'):
        vision.recognize_page(1, 'c2FtcGxl')


def test_semantic_verification_remains_local(block_transport):
    diff = {'id': 'diff', 'diffType': 'text', 'oldText': '原始内容', 'newText': '修改内容'}
    semantic.run_semantic_verification([diff])
    assert 'semanticOverlay' not in diff


def test_repository_has_only_the_audited_ai_transport():
    root = Path(__file__).resolve().parents[2]
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root
    ).decode().split("\0")
    gateway = "backend/app/services/model_scene.py"
    producers = {
        "backend/app/services/final_verify.py",
        "backend/app/services/pdf_compare/llm_triage.py",
        "scripts/doctor_diagnose.py",
    }
    scene_callers = set()
    other_http_clients = {
        "backend/app/services/document_ai/paddle_client.py",  # Audited offline PaddleOCR-VL/PP-OCRv5 adapter (SSRF/redirect/default-OFF guarded; no AI base scene gateway).
        "backend/app/services/pdf_downloader.py",
        "backend/scripts/perf_e2e.py",
        "scripts/target_v3_perf_acceptance.py",
        "scripts/verify_manual_batch_rerun.py",  # Local API batch rerun verification CLI (no AI gateway calls).
        "scripts/collect_paddle_contract_evidence.py",  # Audited read-only intranet Paddle API contract collector (Fail-Closed --allowed-hosts, no AI base scene gateway).
        "deploy/service-port.py",  # Deployment health endpoint probe.
        "scripts/doctor_diagnose.py",
    }
    http_modules = {"aiohttp", "http.client", "httpx", "requests", "urllib.request", "urllib3"}
    pattern = re.compile(
        r"api/(?:domain/call|getToken)|chat/completions|api\.(?:openai|siliconflow)\."
        r"|MODEL_(?:BASE_URL|TOKEN_URL|CLIENT_SEC)|\b(?:DASHSCOPE|ZHIPU|DOUBAO|SILICONFLOW)_API_KEY\b"
        r"|(?:from|import)\s+(?:openai|dashscope|zhipuai|anthropic|litellm|ollama)\b"
        r"|from\s+['\"](?:openai|@anthropic-ai/sdk|@google/genai)['\"]",
        re.I,
    )
    for name in paths:
        path = root / name
        if not path.is_file() or path.suffix not in {".py", ".js", ".mjs", ".ts", ".tsx", ".sh", ".bat", ".ps1"}:
            continue
        parts = path.relative_to(root).parts
        if any(p in {"tests", "__tests__", "dist", "dist-offline", "build", ".claude", "vendor"} for p in parts):
            continue
        if ".test." in name:
            continue
        source = path.read_text(encoding="utf-8-sig")
        if parts[0] == "src":
            assert not re.search(r"/api/v1/pdf/(?:page-recognitions|page-recognition-batches|page-comparisons|page-audits)\b", source), (
                f"Frontend still calls a retired page AI route: {name}"
            )
        if name not in {gateway, "scripts/doctor.py"}:
            assert not pattern.search(source), f"未经审计的 AI 调用配置或 SDK: {name}"
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(source, filename=name)):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module]
                if isinstance(node, ast.ImportFrom) and node.module in {"http", "urllib"}:
                    modules = [f"{node.module}.{alias.name}" for alias in node.names]
                if http_modules.intersection(modules):
                    assert name in other_http_clients | {gateway}, f"未经审计的 HTTP 客户端: {name}"
            if not isinstance(node, ast.Call):
                continue
            target = node.func
            symbol = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            if symbol == "review_matrix":
                scene_callers.add(name)
            if symbol in {"_post_json", "_invoke", "_fetch_token", "_review_locally"} and name != gateway:
                # Verify AI-private symbols without reserving generic method names elsewhere.
                assert not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                            and target.value.id == "model_scene"), name
    assert scene_callers == producers


@pytest.mark.parametrize(("routes", "payload"), [
    (("page-recognitions", "recognize-page"), {"pageNumber": 1, "imageBase64": "Zm9v"}),
    (("page-recognition-batches", "recognize-batch"), {"pages": [{"imageBase64": "Zm9v"}]}),
    (("page-comparisons", "compare-page"), {"pageNumber": 1, "useAiAudit": True, "xmlSummary": {"secret": "extra"}}),
    (("page-audits", "one-click-page"), {"pageNumber": 1, "oldImageBase64": "Zm9v"}),
])
def test_legacy_image_and_page_audit_endpoints_pause_with_text_configured(scene_server, tmp_path, routes, payload):
    _, events = scene_server
    with TestClient(app_for_matrix(tmp_path)) as client:
        for route in routes:
            result = client.post(f"/api/v1/pdf/{route}", json=payload)
            assert result.status_code == 503
            assert result.json()["error"]["code"] == "vision_unavailable"
            assert any(label in result.json()["error"]["message"] for label in ("待复核", "未验证"))
    assert not events


def test_legacy_final_verify_snapshots_stay_local(scene_server, tmp_path):
    _, events = scene_server
    with TestClient(app_for_matrix(tmp_path)) as client:
        for checks in ([], [{"fieldKey": "ContNo", "status": "MATCH", "oldPdfValue": "X", "newPdfValue": "X"}]):
            response = client.post("/api/v1/pdf/final-verifications", json={"checksSnapshot": checks})
            assert response.status_code == 200
            final = response.json()["data"]["finalVerify"]
            assert final["verdict"] == "PENDING_RETEST"
            assert not final["aiUsed"]
    assert not events
