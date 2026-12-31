from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.main import create_app


def test_health_reports_live_database():
    app = create_app(Settings(database_url="sqlite+pysqlite:///:memory:"))
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["data"] == {
        "ok": True,
        "service": "policy-print-diff-workbench",
        "version": "1.1.0-rc.1",
        "database": "up",
        "databaseDialect": "sqlite",
    }


def test_health_hides_credentials_when_database_is_down():
    app = create_app(Settings(database_url="sqlite+pysqlite:///:memory:"))

    class BrokenEngine:
        def connect(self):
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("postgresql+psycopg://print:print@127.0.0.1:1/print_platform"),
            )

    app.state.engine = BrokenEngine()
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "database_unavailable"
    assert body["error"]["message"] == "数据库不可用"
    assert "print:print" not in response.text
    assert "127.0.0.1:1" not in response.text
