from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'roadmap.db').as_posix()}",
        static_dir=str(tmp_path / "no-dist"),
        batch_schedule_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_roadmap_seed_and_crud(client: TestClient) -> None:
    # Seeded on startup
    res = client.get("/api/v1/roadmap-entries")
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["total"] >= 10
    assert any(item["entryDate"] == "2026-11-25" for item in body["items"])
    assert any(item["id"] == "RM-20261231-03" for item in body["items"])

    # Create
    create_res = client.post(
        "/api/v1/roadmap-entries",
        json={
            "entryDate": "2026-11-25",
            "title": "验证每日变更接口持久化",
            "summary": "补齐路线图 API 集成测试",
            "category": "fix",
            "status": "in_progress",
            "module": "后端架构",
            "highlights": ["校验日期格式", "记录操作审计"],
            "affectedPaths": ["backend/app/api/v1/roadmap.py"],
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()["data"]["item"]
    entry_id = created["id"]
    assert created["status"] == "in_progress"
    assert created["highlights"] == ["校验日期格式", "记录操作审计"]

    # Filter by status & query
    filter_res = client.get(
        "/api/v1/roadmap-entries",
        params={"status": "in_progress", "q": "持久化"},
    )
    assert filter_res.status_code == 200
    assert any(item["id"] == entry_id for item in filter_res.json()["data"]["items"])

    # Update
    patch_res = client.patch(
        f"/api/v1/roadmap-entries/{entry_id}",
        json={"status": "done", "title": "已完成每日变更接口持久化"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["data"]["item"]["status"] == "done"

    # Delete
    del_res = client.delete(f"/api/v1/roadmap-entries/{entry_id}")
    assert del_res.status_code == 200
    assert del_res.json()["data"]["deleted"] is True

    # Invalid date returns 400
    bad_res = client.post(
        "/api/v1/roadmap-entries",
        json={"entryDate": "2026/11/25", "title": "格式错误"},
    )
    assert bad_res.status_code == 400
