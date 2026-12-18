from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pymupdf
import pytest

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobRow
from app.services import model_scene
from app.services.ai_matrix import MatrixInput, MatrixRow
from app.services.s3_client import DiskS3Storage
from sqlalchemy import select


def matrix(value="2400.00"):
    return MatrixInput("policy_contract", (MatrixRow("Amnt", "1200.00", value, "NEW_PLATFORM_ERR"),))


@pytest.fixture
def scene_server(monkeypatch):
    events = []
    state = {"behavior": "ok", "tokens": 0, "last_result": None}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with lock:
                events.append((self.path, self.headers.get("token"), self.headers.get("appId"), body))
            if self.path == "/api/getToken":
                with lock:
                    state["tokens"] += 1
                    token = f"mock-token-{state['tokens']}"
                self.send_json({"code": 1, "data": {"token": token, "ttl": 600}})
                return
            params = {p["key"]: p["value"] for p in body["promptParams"]}
            payload = json.loads(params["articleContent"].rsplit("\n", 1)[-1])
            behavior = state["behavior"]
            if behavior == "401" and self.headers.get("token") == "mock-token-1":
                if state.get("stale_token_barrier") is not None:
                    state["stale_token_barrier"].wait(timeout=10)
                self.send_json({}, 401)
                return
            if behavior == "business-401" and self.headers.get("token") == "mock-token-1":
                self.send_json({"code": 401, "message": "token expired"})
                return
            if behavior == "429":
                state["behavior"] = "ok"
                self.send_json({}, 429)
                return
            if behavior == "500":
                self.send_json({}, 500)
                return
            if behavior == "redirect":
                self.send_json({}, 307)
                return
            if behavior == "rejected":
                self.send_json({"code": -1, "message": "document contents should not be logged"})
                return
            fields = [{"fieldKey": row["fieldKey"], "result": row["status"], "note": ""}
                      for row in payload["checks"]]
            result = {"matrixRef": payload["matrixRef"], "verdict": "PASS", "summary": "模拟建议",
                      "fieldFindings": fields}
            if behavior == "wrong_ref":
                result["matrixRef"] = "wrong-ref"
            if behavior == "wrong_key":
                fields[0]["fieldKey"] = "ContNo"
            if behavior == "missing_field":
                fields.pop()
            if behavior == "wrong_status":
                fields[0]["result"] = "MATCH"
            if behavior == "duplicate":
                fields.append(fields[0])
            if behavior == "missing_verdict":
                del result["verdict"]
            if behavior == "replay":
                result = state["last_result"]
            state["last_result"] = result
            content = json.dumps(result)
            if behavior == "duplicate_json_key":
                content = '{"matrixRef":"wrong-ref", ' + content[1:]
            if behavior == "fenced":
                content = chr(96) * 3 + "json\n" + content + "\n" + chr(96) * 3
            response = {"code": 1, "requestId": "fixture-request", "data": {"content": content}}
            if behavior == "invalid_usage":
                response["data"]["usage"] = {"prompt_tokens": float("inf"), "total_tokens": "²", "output_tokens": -1}
            self.send_json(response)

        def send_json(self, data, status=200):
            raw = json.dumps(data).encode()
            self.send_response(status)
            if status == 307:
                self.send_header("Location", "/unexpected")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        for name, value in {
            "BASE_URL": f"{base}/api/domain/call/", "TOKEN_URL": f"{base}/api/getToken",
            "APP_ID": "fixture-app", "CLIENT_KEY": "fixture-key", "CLIENT_SEC": "fixture-secret",
            "DOMAIN_AUDIT": "matrix-text", "DOMAIN": "", "VERSION": "1.0", "IMAGE_PARAM": "",
            "USER_INFO": "", "ARTICLE_LIMIT": "16000",
        }.items():
            monkeypatch.setenv(f"MODEL_{name}", value)
        model_scene.clear_token_cache()
        monkeypatch.setattr(model_scene, "_RATE_INTERVAL_SECONDS", 0.005)
        monkeypatch.setattr(model_scene, "_NEXT_REQUEST_AT", 0.0)
        monkeypatch.setattr(model_scene, "_CIRCUIT_FAILURES", 0)
        monkeypatch.setattr(model_scene, "_CIRCUIT_OPEN_UNTIL", 0.0)
        yield state, events
        server.shutdown()
        thread.join()
        model_scene.clear_token_cache()


def business(events):
    return [event for event in events if event[0] == "/api/domain/call/matrix-text"]


def assert_matrix_http(event):
    path, token, app_id, body = event
    assert path == "/api/domain/call/matrix-text"
    assert token.startswith("mock-token-")
    assert app_id == "fixture-app"
    assert set(body) == {"domainCode", "version", "promptParams", "userInfo"}
    assert body["domainCode"] == "matrix-text"
    assert body["version"] == "1.0"
    assert body["userInfo"] == {"userId": 1, "appId": "fixture-app", "businessId": 1, "orgId": 1, "channelId": 1}
    assert len(body["promptParams"]) == 3
    params = {p["key"]: p["value"] for p in body["promptParams"]}
    assert set(params) == {"taskType", "title", "articleContent"}
    assert params["taskType"] == "audit"
    assert "NON_MATRIX_MARKER" not in json.dumps(body)
    parsed = json.loads(params["articleContent"].rsplit("\n", 1)[-1])
    assert set(parsed) == {"documentType", "checks", "matrixRef"}
    for row in parsed["checks"]:
        assert set(row) == {"fieldKey", "oldPdfValue", "newPdfValue", "status"}
    return parsed


@pytest.mark.parametrize("behavior", ["401", "business-401"])
def test_token_refresh_and_same_serialized_matrix(scene_server, behavior):
    state, events = scene_server
    state["behavior"] = behavior
    with model_scene.capture_ai_traces() as traces:
        assert model_scene.review_matrix(matrix(), stage="matrix_review")["verdict"] == "PASS"
    assert state["tokens"] == 2
    first, second = business(events)
    assert first[3] == second[3]
    assert assert_matrix_http(first)["checks"][0]["newPdfValue"] == "2400.00"
    assert traces[0]["retryCount"] == 1
    assert traces[0]["requestId"] == "fixture-request"
    assert traces[0]["tokenUsage"]["totalTokens"] is None


def test_simultaneous_final_and_matrix_review_share_refresh(scene_server):
    state, events = scene_server
    state["behavior"] = "401"
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(model_scene.review_matrix, matrix(), stage="matrix_review")
        second = pool.submit(model_scene.review_matrix, matrix("3000.00"), stage="final_verify")
        assert first.result()["verdict"] == second.result()["verdict"] == "PASS"
    assert state["tokens"] == 2
    assert {assert_matrix_http(e)["checks"][0]["newPdfValue"] for e in business(events)} == {"2400.00", "3000.00"}


@pytest.mark.parametrize("behavior", ["wrong_ref", "wrong_key", "missing_field", "duplicate", "wrong_status", "missing_verdict", "duplicate_json_key"])
def test_invalid_result_is_rejected_at_http_boundary(scene_server, behavior):
    state, events = scene_server
    state["behavior"] = behavior
    with model_scene.capture_ai_traces() as traces:
        with pytest.raises(model_scene.ModelSceneError) as caught:
            model_scene.review_matrix(matrix(), stage="matrix_review")
    assert caught.value.error_code == "invalid_scene_response"
    assert len(business(events)) == 1
    assert traces[0]["status"] == "failed"


@pytest.mark.parametrize("value", ["data:image/png;base64,Zm9v", "https://fixture.invalid/image.png",
                                   "iVBORw0KGgoAAAA", {"image": "nested"}, None])
def test_invalid_matrix_input_stops_before_auth(scene_server, value):
    state, events = scene_server
    with pytest.raises(model_scene.ModelSceneError) as caught:
        model_scene.review_matrix(matrix(value), stage="matrix_review")
    assert caught.value.error_code == "invalid_matrix"
    assert events == []


def test_policy_identifiers_are_masked_before_the_http_request(scene_server):
    _, events = scene_server
    checks = model_scene.MatrixInput.from_core_checks("policy_contract", [
        {"fieldKey": "AppntIDNo", "oldPdfValue": "PRIVATE-ID-OLD", "newPdfValue": "PRIVATE-ID-NEW", "status": "BOTH_DIFF"},
        {"fieldKey": "BnfNames", "oldPdfValue": "PRIVATE-PERSON", "newPdfValue": "PRIVATE-PERSON", "status": "OLD_PLATFORM_DIFF"},
        {"fieldKey": "AppntBankAccNo", "oldPdfValue": "", "newPdfValue": "PRIVATE-ACCOUNT", "status": "NEW_PLATFORM_ERR"},
    ])
    model_scene.review_matrix(checks, stage="final_verify")
    request = assert_matrix_http(business(events)[0])
    assert "PRIVATE-" not in json.dumps(request)
    id_no, beneficiaries, account = request["checks"]
    assert id_no["oldPdfValue"] != id_no["newPdfValue"]
    assert beneficiaries["oldPdfValue"] == beneficiaries["newPdfValue"]
    assert account["oldPdfValue"] == "" and account["newPdfValue"]


def test_distinct_policy_numbers_block_all_matrix_rows_before_auth(scene_server):
    _, events = scene_server
    checks = MatrixInput("policy_contract", (
        MatrixRow("ContNo", "POL000001", "POL000002", "BOTH_DIFF"),
        MatrixRow("Amnt", "100", "200", "NEW_PLATFORM_ERR"),
    ))
    with pytest.raises(model_scene.ModelSceneError) as caught:
        model_scene.review_matrix(checks, stage="matrix_review")
    assert caught.value.error_code == "invalid_matrix"
    assert not events


def test_circuit_stops_new_calls_after_exhausted_transient_failures(scene_server, monkeypatch):
    state, events = scene_server
    state["behavior"] = "500"
    for _ in range(3):
        with pytest.raises(model_scene.ModelSceneError) as caught:
            model_scene.review_matrix(matrix(), stage="matrix_review", max_retries=0)
        assert caught.value.error_code == "http_500"
    with pytest.raises(model_scene.ModelSceneError) as caught:
        model_scene.review_matrix(matrix(), stage="matrix_review")
    assert caught.value.error_code == "circuit_open"
    assert len(business(events)) == 3
    monkeypatch.setattr(model_scene, "_CIRCUIT_OPEN_UNTIL", time.monotonic() - 1)
    state["behavior"] = "ok"
    model_scene.review_matrix(matrix(), stage="matrix_review")
    assert len(business(events)) == 4


def test_doctor_ai_uses_fixture_env_and_same_http_contract(scene_server, tmp_path):
    _, events = scene_server
    endpoint = os.environ["MODEL_BASE_URL"]
    token = os.environ["MODEL_TOKEN_URL"]
    env_file = tmp_path / "matrix.env"
    env_file.write_text(
        f"MODEL_BASE_URL={endpoint}\nMODEL_TOKEN_URL={token}\n"
        "MODEL_DOMAIN_AUDIT=matrix-text\nMODEL_VERSION_AUDIT=1.0\nMODEL_APP_ID=fixture-app\n"
        "MODEL_CLIENT_KEY=doctor-key\nMODEL_CLIENT_SEC=doctor-secret\n", encoding="utf-8",
    )
    completed = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parents[2] / "scripts" / "doctor.py"),
         "diagnose", "--check", "ai", "--env-file", str(env_file)],
        env={key: value for key, value in os.environ.items() if not key.startswith("MODEL_")},
        capture_output=True, encoding="utf-8", timeout=20,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = completed.stdout
    assert "PASS ai.auth" in report and "PASS ai.contract" in report and "PASS ai.input-budget" in report
    assert "doctor-secret" not in report and "mock-token-" not in report
    assert_matrix_http(business(events)[0])


def test_input_budget_rejects_entire_request_before_auth(scene_server, monkeypatch):
    _, events = scene_server
    monkeypatch.setenv("MODEL_ARTICLE_LIMIT", "4000")
    with pytest.raises(model_scene.ModelSceneError) as caught:
        model_scene.review_matrix(matrix("额度说明" * 1500), stage="final_verify")
    assert caught.value.error_code == "input_budget_exceeded"
    assert not events


@pytest.mark.parametrize("behavior", ["rejected", "redirect"])
def test_non_retryable_failures_and_redirects(scene_server, behavior):
    state, events = scene_server
    state["behavior"] = behavior
    with pytest.raises(model_scene.ModelSceneError, match="AI 基座"):
        model_scene.review_matrix(matrix(), stage="final_verify")
    assert len(events) == 2
    assert "document contents" not in model_scene.list_recent_ai_invocations(limit=1)[0]["errorMessage"]


def test_shared_rate_limit_and_retry_preserve_matrix(scene_server):
    state, events = scene_server
    state["behavior"] = "429"
    start = time.monotonic()
    assert model_scene.review_matrix(matrix(), stage="final_verify")["verdict"] == "PASS"
    assert time.monotonic() - start >= 1
    first, second = business(events)
    assert first[3] == second[3]


def test_text_still_available_without_vision(scene_server):
    from app.services.vision import vision_health

    assert vision_health()["modelPlatformConfigured"]
    assert not vision_health()["visionConfigured"]
    state, _ = scene_server
    state["behavior"] = "fenced"
    assert model_scene.review_matrix(matrix(), stage="final_verify")["verdict"] == "PASS"


def test_invalid_optional_usage_is_not_counted_or_allowed_to_break_verification(scene_server):
    state, _ = scene_server
    state["behavior"] = "invalid_usage"
    with model_scene.capture_ai_traces() as traces:
        assert model_scene.review_matrix(matrix(), stage="final_verify")["verdict"] == "PASS"
    assert not traces[0]["tokenUsage"]["supported"]
    assert traces[0]["tokenUsage"]["totalTokens"] is None


def test_identical_matrix_does_not_allow_replay_of_other_call(scene_server):
    state, events = scene_server
    model_scene.review_matrix(matrix(), stage="matrix_review")
    state["behavior"] = "replay"
    with pytest.raises(model_scene.ModelSceneError, match="请求关联"):
        model_scene.review_matrix(matrix(), stage="final_verify")
    first, second = map(assert_matrix_http, business(events))
    assert first["checks"] == second["checks"]
    assert first["matrixRef"] != second["matrixRef"]


def _matrix_review_worker(connection, gateway):
    with connection:
        model_scene.use_worker_gateway(gateway)
        connection.send(model_scene.review_matrix(matrix(), stage="matrix_review", timeout_seconds=20))


def test_spawn_worker_and_api_final_verify_share_token_refresh(scene_server):
    state, events = scene_server
    state["behavior"] = "401"
    state["stale_token_barrier"] = threading.Barrier(2)
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_matrix_review_worker, args=(sender, model_scene.gateway_for_worker()))
    process.start()
    sender.close()
    try:
        result = model_scene.review_matrix(matrix(), stage="final_verify", timeout_seconds=20)
        assert result["verdict"] == "PASS"
        assert receiver.poll(10)
        assert receiver.recv()["verdict"] == "PASS"
        attempts = business(events)
        assert [event[1] for event in attempts].count("mock-token-1") == 2
        assert [event[1] for event in attempts].count("mock-token-2") == 2
        assert state["tokens"] == 2
        assert len({assert_matrix_http(event)["matrixRef"] for event in attempts}) == 2
    finally:
        receiver.close()
        process.join(5)
        if process.is_alive():
            process.kill()
            process.join()


def test_product_manual_uses_its_own_field_allowlist(scene_server):
    _, events = scene_server
    row = MatrixRow("EligibilityCondition", "18至60周岁", "18至70周岁", "NEW_PLATFORM_ERR")
    model_scene.review_matrix(MatrixInput("product_manual", (row,)), stage="matrix_review")
    assert assert_matrix_http(business(events)[0])["checks"] == [vars(row)]
    with pytest.raises(model_scene.ModelSceneError):
        model_scene.review_matrix(MatrixInput("policy_contract", (row,)), stage="matrix_review")
    assert len(business(events)) == 1


def pdf(amount, marker):
    with pymupdf.open() as doc:
        page = doc.new_page()
        for y, line in enumerate(("电子保单", "保险合同编号：TEST000001", "投保人姓名：张三", "被保险人姓名：李四", f"基本保险金额：{amount}.00元", marker), 1):
            page.insert_text((72, 70 + y * 30), line, fontname="china-s")
        return doc.tobytes()


def app_for_matrix(tmp_path, **overrides):
    values = dict(
        database_url=f"sqlite+pysqlite:///{tmp_path / 'matrix-test.db'}",
        compare_worker_prewarm=False,
        pdf_compare_dir=str(tmp_path / "compare"),
        batch_tmp_dir=str(tmp_path / "batch"),
        batch_schedule_enabled=False,
        file_retention_days=0,
    )
    return create_app(Settings(**(values | overrides)))


@pytest.mark.parametrize("is_async", [False, True])
def test_manual_compare_and_saved_task_final_verify_send_only_engine_row(scene_server, tmp_path, is_async):
    _, events = scene_server
    app = app_for_matrix(tmp_path, compare_use_subprocess=True, compare_worker_reuse=is_async)
    old, new = pdf("1200", "NON_MATRIX_MARKER_OLD"), pdf("2400", "NON_MATRIX_MARKER_NEW")
    with TestClient(app) as client:
        path = "/api/v1/pdf-compare/tasks" + ("?async=true" if is_async else "")
        response = client.post(path, files={"old_pdf": ("old.pdf", old), "new_pdf": ("new.pdf", new)},
                               data={"documentType": "policy_contract", "llmEnabled": "true"})
        assert response.status_code == (202 if is_async else 201), response.text
        task = response.json()["data"]["task"]
        deadline = time.monotonic() + 30
        while task["status"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.1)
            task = client.get(f"/api/v1/pdf-compare/tasks/{task['id']}").json()["data"]["task"]
        assert task["status"] == "succeeded", task.get("error")
        assert task["llmAssist"]["status"] == "completed", (task["llmAssist"], [(c["fieldKey"], c["status"], c["oldPdfValue"], c["newPdfValue"]) for c in task["coreChecks"]])
        count = len(business(events))
        final = client.post("/api/v1/pdf/final-verifications", json={
            "compareTaskId": task["id"], "documentType": "generic_doc",
            "checksSnapshot": [{"fieldKey": "Amnt", "newPdfValue": "NON_MATRIX_MARKER"}],
            "notes": "NON_MATRIX_MARKER",
        })
        assert final.status_code == 200, final.text
        result = final.json()["data"]["finalVerify"]
        assert result["verdict"] == "FAIL" and result["aiSuggestedVerdict"] == "PASS"
        assert len(business(events)) == count + 1
        for event in business(events):
            parsed = assert_matrix_http(event)
            allowed = [{k: c[k] for k in ("fieldKey", "oldPdfValue", "newPdfValue", "status")}
                       for c in task["coreChecks"]]
            assert parsed["checks"] and all(row in allowed for row in parsed["checks"])
        assert [event[0] for event in events].count("/api/getToken") == 1


def prepare_batch(tmp_path, **overrides):
    old_dir = tmp_path / "old"
    old_dir.mkdir()
    (old_dir / "TEST000001.pdf").write_bytes(pdf("1200", "NON_MATRIX_MARKER_OLD"))
    storage = DiskS3Storage(tmp_path / "s3", prefix="pdf-verify/")
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    prefix = f"ppf/new/{now:%Y/%m/%d}/"
    key = prefix + "00/TEST000001.pdf"
    app = app_for_matrix(
        tmp_path, batch_pipeline_mode="legacy_s3_local", s3_prefix="pdf-verify/",
        s3_new_pdf_root="ppf/new/", old_contract_dir=str(old_dir),
        batch_executor_mode="process", batch_concurrency=1, **overrides,
    )
    app.state.s3_storage = storage
    return app, storage, prefix, key


def test_manual_batch_and_failed_item_resume_use_same_http_boundary(scene_server, tmp_path):
    _, events = scene_server
    app, storage, prefix, key = prepare_batch(tmp_path)
    storage.put(key, b"%PDF-invalid document")
    with TestClient(app) as client:
        failed = client.post("/api/v1/batch/run", json={"prefix": prefix})
        assert failed.status_code == 200, failed.text
        job = failed.json()["data"]["job"]
        assert job["items"][0]["status"] == "FAILED", job
        assert not events
        storage.put(key, pdf("2400", "NON_MATRIX_MARKER_NEW"))
        resumed = client.post(f"/api/v1/batch/jobs/{job['id']}/resume", json={})
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["data"]["job"]["items"][0]["status"] == "SUCCESS"
        for event in business(events):
            assert any(row["fieldKey"] == "Amnt" for row in assert_matrix_http(event)["checks"])
        assert len(business(events)) >= 1
        storage.put(key, pdf("3600", "NON_MATRIX_MARKER_NEW"))
        count = len(business(events))
        normal = client.post("/api/v1/batch/run", json={"prefix": prefix, "force": True})
        assert normal.status_code == 200, normal.text
        assert normal.json()["data"]["job"]["items"][0]["status"] == "SUCCESS"
        assert len(business(events)) > count
        for event in business(events)[count:]:
            assert any("3600" in row["newPdfValue"] for row in assert_matrix_http(event)["checks"])
        assert [event[0] for event in events].count("/api/getToken") == 1


def test_two_truncated_pdfs_cannot_bypass_batch_parse(scene_server, tmp_path):
    _, events = scene_server
    app, storage, prefix, key = prepare_batch(tmp_path)
    (tmp_path / "old/TEST000001.pdf").write_bytes(b"%PDF-1.4 old")
    storage.put(key, b"%PDF-1.4 new")
    with TestClient(app) as client:
        response = client.post("/api/v1/batch/run", json={"prefix": prefix})
        assert response.status_code == 200, response.text
        item = response.json()["data"]["job"]["items"][0]
        assert item["status"] == "FAILED", item
    assert not events


def test_scheduled_batch_callback_uses_same_http_boundary(scene_server, tmp_path):
    _, events = scene_server
    app, storage, _, key = prepare_batch(tmp_path, batch_schedule_enabled=True)
    storage.put(key, pdf("2400", "NON_MATRIX_MARKER_NEW"))
    with TestClient(app):
        app.state.batch_scheduler.get_job("batch-daily").func()
        with app.state.session_factory() as session:
            job = session.scalar(select(BatchJobRow).where(BatchJobRow.trigger == "SCHEDULE"))
            assert job is not None and job.status == "COMPLETED"
        assert business(events)
        for event in business(events):
            assert any(row["fieldKey"] == "Amnt" for row in assert_matrix_http(event)["checks"])


def test_bare_origin_base_url_auto_derives_token_and_call_paths(scene_server, monkeypatch):
    _, events = scene_server
    origin = os.environ["MODEL_TOKEN_URL"].rsplit("/api/getToken", 1)[0]
    monkeypatch.setenv("MODEL_BASE_URL", origin)
    monkeypatch.delenv("MODEL_TOKEN_URL", raising=False)
    monkeypatch.setenv("MODEL_SEND_APP_ID_HEADER", "false")
    monkeypatch.setenv(
        "MODEL_USER_INFO",
        json.dumps({"userId": 1, "appId": "pic_check", "businessId": 1, "orgId": 1, "channelId": 1}),
    )
    model_scene.clear_token_cache()
    result = model_scene.review_matrix(matrix(), stage="matrix_review")
    assert result["verdict"] == "PASS"
    call = business(events)[-1]
    assert call[0] == "/api/domain/call/matrix-text"
    assert call[2] is None  # appId header omitted when MODEL_SEND_APP_ID_HEADER=false
    assert call[3]["userInfo"]["appId"] == "pic_check"


def test_http_401_captures_upstream_code_trace_and_probe_header_ab(monkeypatch):
    received_raw_headers: list[list[tuple[str, str]]] = []
    mode = {"reject_app_id_header": True}

    class HeaderCheckHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            received_raw_headers.append(list(self.headers.items()))
            if self.path == "/api/getToken":
                raw = json.dumps({"code": 1, "traceId": "tok-trace-1", "data": {"token": "t-123", "appId": "aikb", "ttl": 86400}}).encode()
                self.send_response(200)
            elif mode["reject_app_id_header"] and self.headers.get("appId"):
                raw = json.dumps({"code": 401, "traceId": "err-trace-401", "message": "invalid appId header"}).encode()
                self.send_response(401)
            else:
                raw = json.dumps({"code": 401, "traceId": "err-trace-perm", "message": "scene unauthorized"}).encode()
                self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), HeaderCheckHandler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            monkeypatch.setenv("MODEL_BASE_URL", origin)
            monkeypatch.delenv("MODEL_TOKEN_URL", raising=False)
            monkeypatch.setenv("MODEL_APP_ID", "aikb")
            monkeypatch.setenv("MODEL_CLIENT_KEY", "k-test")
            monkeypatch.setenv("MODEL_CLIENT_SEC", "s-test")
            monkeypatch.setenv("MODEL_DOMAIN_AUDIT", "dyptcj-test")
            monkeypatch.setenv("MODEL_VERSION", "1.0")
            monkeypatch.setenv("MODEL_SEND_APP_ID_HEADER", "true")
            model_scene.clear_token_cache()

            report = model_scene.diagnose_ai_base(include_live_probe=True)
            assert report["ok"] is False
            step_map = {s["id"]: s for s in report["steps"]}
            assert step_map["config"]["status"] == "pass"
            assert step_map["network"]["status"] == "pass"
            assert step_map["token"]["status"] == "pass"
            assert step_map["scene"]["status"] == "fail"
            assert step_map["scene"]["httpStatus"] == 401
            assert step_map["scene"]["upstreamCode"] == "401"
            assert step_map["scene"]["traceId"] == "err-trace-401"
            assert "外部系统管理" in step_map["scene"]["hint"]
            # Confirm exact wire header casing preserved ("token", not "Token")
            scene_hdr_names = [k for k, _ in received_raw_headers[1]]
            assert "token" in scene_hdr_names
            assert "appId" in scene_hdr_names
        finally:
            server.shutdown()
            t.join()
            model_scene.clear_token_cache()


def test_ai_invocations_persist_in_db_and_probe_endpoint_works(scene_server, tmp_path):
    app = app_for_matrix(tmp_path, compare_use_subprocess=False)
    old, new = pdf("1200", "MARKER_OLD"), pdf("2400", "MARKER_NEW")
    with TestClient(app) as client:
        # 1. vision-health exposes both modelPlatformConfigured and configured alias
        vh = client.get("/api/v1/pdf/vision-health")
        assert vh.status_code == 200
        vdata = vh.json()["data"]
        assert vdata["modelPlatformConfigured"] is True
        assert vdata["configured"] is True
        assert vdata["resolvedCallUrl"].endswith("/api/domain/call/matrix-text")

        # 2. Live AI probe persists to DB
        probe = client.post("/api/v1/governance/ai-probe")
        assert probe.status_code == 200, probe.text
        pdata = probe.json()["data"]
        assert pdata["ok"] is True
        assert pdata["persistedTraces"] >= 1

        # 3. Manual compare persists AI traces to DB
        resp = client.post(
            "/api/v1/pdf-compare/tasks",
            files={"old_pdf": ("old.pdf", old), "new_pdf": ("new.pdf", new)},
            data={"documentType": "policy_contract", "llmEnabled": "true"},
        )
        assert resp.status_code == 201, resp.text
        task_id = resp.json()["data"]["task"]["id"]

        # 4. Clear in-memory ring buffer and confirm /ai-invocations still reads persisted DB rows
        with model_scene._RECENT_LOCK:
            model_scene._RECENT_INVOCATIONS.clear()

        inv = client.get("/api/v1/pdf-compare/ai-invocations?limit=20")
        assert inv.status_code == 200
        idata = inv.json()["data"]
        assert idata["persistedCount"] >= 2
        assert len(idata["invocations"]) >= 2
        assert idata["items"] == idata["invocations"]
        assert any(item.get("taskId") == task_id for item in idata["invocations"])
        assert any(item.get("stage") == "ai_probe" for item in idata["invocations"])

        # 5. Governance persistent AI logs endpoint returns the same rows
        glogs = client.get("/api/v1/governance/ai-logs?limit=20")
        assert glogs.status_code == 200
        assert glogs.json()["data"]["total"] >= 2


def test_scene_call_http_401_auto_falls_back_to_token_only_header(monkeypatch):
    """When gateway rejects appId header with HTTP 401, production review_matrix auto-recovers with token-only header."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import re

    seen_scene_app_id_headers: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw_body.decode("utf-8"))
            if self.path == "/api/getToken":
                raw = json.dumps({"code": 1, "data": {"token": "tok-live-1", "appId": "aikb", "ttl": 3600}}).encode()
                self.send_response(200)
            else:
                seen_scene_app_id_headers.append(self.headers.get("appId"))
                if self.headers.get("appId"):
                    raw = json.dumps({"code": 401, "message": "UNAUTHORIZED"}).encode()
                    self.send_response(401)
                else:
                    article = next(p["value"] for p in body["promptParams"] if p["key"] == "articleContent")
                    mref = re.search(r'"matrixRef":"([a-f0-9]{24})"', article).group(1)
                    content = json.dumps({
                        "matrixRef": mref,
                        "verdict": "FAIL",
                        "summary": "保额不一致",
                        "fieldFindings": [{"fieldKey": "Amnt", "result": "NEW_PLATFORM_ERR", "note": "差异"}],
                    })
                    raw = json.dumps({"code": 1, "data": {"content": content}}).encode()
                    self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        monkeypatch.setenv("MODEL_BASE_URL", f"http://127.0.0.1:{port}/api/domain/call/")
        monkeypatch.delenv("MODEL_TOKEN_URL", raising=False)
        monkeypatch.setenv("MODEL_APP_ID", "rizecore-aip")
        monkeypatch.setenv("MODEL_CLIENT_KEY", "k1")
        monkeypatch.setenv("MODEL_CLIENT_SEC", "s1")
        monkeypatch.setenv("MODEL_DOMAIN_AUDIT", "dyptcj81796726753704")
        monkeypatch.setenv("MODEL_VERSION", "1.0")
        monkeypatch.setenv("MODEL_SEND_APP_ID_HEADER", "true")
        model_scene.clear_token_cache()

        # First call: tries appId header (401) -> refreshes token (401) -> falls back to token-only (200)
        res1 = model_scene.review_matrix(matrix(), stage="matrix_review")
        assert res1["verdict"] == "FAIL"
        assert seen_scene_app_id_headers[-1] is None

        # Second call: remembers token-only preference immediately without hitting 401
        before = len(seen_scene_app_id_headers)
        res2 = model_scene.review_matrix(matrix(), stage="final_verify")
        assert res2["verdict"] == "FAIL"
        assert seen_scene_app_id_headers[before:] == [None]
    finally:
        server.shutdown()
        t.join()
        model_scene.clear_token_cache()


def test_prompt_params_strictly_match_scene_audit_template_placeholders(monkeypatch):
    """Default promptParams keys must exactly match placeholders in backend/app/prompts/scenes/audit.txt."""
    import pathlib
    import re

    monkeypatch.delenv("MODEL_INCLUDE_CONTENT_LENGTH_PARAM", raising=False)
    scene_tpl = (
        pathlib.Path(__file__).resolve().parents[1] / "app" / "prompts" / "scenes" / "audit.txt"
    ).read_text(encoding="utf-8")
    tpl_placeholders = set(re.findall(r"\{([A-Za-z0-9_]+)\}", scene_tpl))
    params = model_scene._matrix_params(matrix(), "a" * 24)
    sent_keys = {p["key"] for p in params}
    assert sent_keys == tpl_placeholders == {"taskType", "title", "articleContent"}
    assert len(params) == 3

    # Optional legacy opt-in still appends articleRefineContentLength when explicitly enabled
    monkeypatch.setenv("MODEL_INCLUDE_CONTENT_LENGTH_PARAM", "true")
    monkeypatch.setenv("MODEL_CONTENT_LENGTH", "6000")
    legacy_params = model_scene._matrix_params(matrix(), "a" * 24)
    assert {p["key"] for p in legacy_params} == {
        "taskType",
        "title",
        "articleContent",
        "articleRefineContentLength",
    }
