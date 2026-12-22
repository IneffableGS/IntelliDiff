from email import message_from_bytes
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.alert_notify import (
    build_alert_message,
    build_job_alert_message,
    send_smtp_mail,
)


def _client(tmp_path):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'alerts.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    return TestClient(app)


def test_alerts_default_and_password_mask(tmp_path):
    with _client(tmp_path) as client:
        loaded = client.get("/api/v1/workbench-settings")
        assert loaded.status_code == 200
        alerts = loaded.json()["data"]["settings"]["alerts"]
        assert alerts["enabled"] is False
        assert alerts["smtpPasswordSet"] is False
        assert "smtpPassword" not in alerts
        assert alerts["recipients"] == []
        assert alerts["pairingWaitingThreshold"] == 10
        assert alerts["events"]["batchJobErrors"] is True
        assert alerts["events"]["batchBlocker"] is True
        assert alerts["events"]["scheduleTriggerFailed"] is True

        saved = client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "enabled": True,
                    "smtpHost": "smtp.example.com",
                    "smtpPort": 465,
                    "smtpUseTls": True,
                    "smtpUsername": "notify@example.com",
                    "smtpPassword": "secret-pass",
                    "recipients": ["a@example.com", "b@example.com", "a@example.com"],
                    "pairingWaitingThreshold": 15,
                }
            },
        )
        assert saved.status_code == 200
        out = saved.json()["data"]["settings"]["alerts"]
        assert out["enabled"] is True
        assert out["smtpHost"] == "smtp.example.com"
        assert out["smtpPort"] == 465
        assert out["smtpPasswordSet"] is True
        assert "smtpPassword" not in out
        assert "smtpFrom" not in out
        assert out["recipients"] == ["a@example.com", "b@example.com"]
        assert out["pairingWaitingThreshold"] == 15
        assert out["events"]["batchJobErrors"] is True
        assert out["events"]["batchBlocker"] is True
        assert out["events"]["scheduleTriggerFailed"] is True

        keep = client.put(
            "/api/v1/workbench-settings",
            json={"alerts": {"smtpPassword": "", "smtpHost": "smtp.example.com"}},
        )
        assert keep.status_code == 200
        assert keep.json()["data"]["settings"]["alerts"]["smtpPasswordSet"] is True


def test_alerts_reject_bad_email(tmp_path):
    with _client(tmp_path) as client:
        bad = client.put(
            "/api/v1/workbench-settings",
            json={"alerts": {"recipients": ["not-an-email"]}},
        )
        assert bad.status_code == 400


def test_alerts_reject_bad_pairing_threshold(tmp_path):
    with _client(tmp_path) as client:
        bad = client.put(
            "/api/v1/workbench-settings",
            json={"alerts": {"pairingWaitingThreshold": 0}},
        )
        assert bad.status_code == 400


def test_build_alert_message_structure():
    subject, body = build_alert_message(
        level="P1",
        category="批量任务失败",
        summary="任务结束存在失败合同。",
        facts={
            "任务 ID": "job1",
            "状态": "COMPLETED_WITH_ERRORS",
            "成功 / 失败 / 中断 / 跳过": "3 / 2 / 1 / 0",
        },
        actions=["打开工作台「批量任务」查看明细"],
        event="batch_job_errors",
        job_id="job1",
    )
    assert subject.startswith("[IntelliDiff][P1]")
    assert "【系统】瑞智核芯 • 智核比对（IntelliDiff）" in body
    assert "批量任务失败" in subject
    assert "job1" in subject
    assert "【级别】P1 紧急" in body
    assert "【类别】批量任务失败" in body
    assert "摘要：任务结束存在失败合同。" in body
    assert "任务 ID：job1" in body
    assert "建议处理" in body
    assert "event=batch_job_errors" in body


def test_build_job_alert_message_includes_counts():
    subject, body = build_job_alert_message(
        job_id="job1",
        status="COMPLETED_WITH_ERRORS",
        success=3,
        failed=2,
        interrupted=1,
        skipped=0,
        blocker_policies=["P001", "P002"],
        include_errors=True,
        include_blockers=True,
    )
    assert "job1" in subject
    assert "[P1]" in subject
    assert "失败 2" in body or "2 / 1" in body or "失败" in body
    assert "P001" in body
    assert "致命" in body or "严禁" in body
    assert "【级别】" in body


def test_test_email_endpoint_uses_username_as_from(tmp_path):
    with _client(tmp_path) as client:
        client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "enabled": True,
                    "smtpHost": "smtp.example.com",
                    "smtpPort": 587,
                    "smtpUseTls": True,
                    "smtpUsername": "notify@example.com",
                    "smtpPassword": "p",
                    "recipients": ["to@example.com"],
                }
            },
        )
        with patch("app.services.alert_notify.send_smtp_mail") as mocked:
            mocked.return_value = None
            res = client.post("/api/v1/workbench-settings/test-email")
            assert res.status_code == 200
            assert res.json()["data"]["ok"] is True
            mocked.assert_called_once()
            kwargs = mocked.call_args.kwargs
            assert kwargs["host"] == "smtp.example.com"
            assert kwargs["recipients"] == ["to@example.com"]
            assert kwargs["mail_from"] == "notify@example.com"
            assert "测试" in kwargs["subject"]
            assert "P1" in kwargs["body"] or "恢复" in kwargs["body"] or "待配对" in kwargs["body"]


def test_send_smtp_mail_builds_message():
    with patch("app.services.alert_notify.smtplib.SMTP") as smtp_cls:
        server = MagicMock()
        smtp_cls.return_value.__enter__.return_value = server
        send_smtp_mail(
            host="smtp.example.com",
            port=587,
            use_tls=True,
            username="notify@example.com",
            password="p",
            mail_from="notify@example.com",
            recipients=["to@example.com"],
            subject="主题",
            body="正文",
        )
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("notify@example.com", "p")
        raw = server.sendmail.call_args.args[2]
        msg = message_from_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
        assert msg["Subject"] is not None
        assert msg["From"] == "notify@example.com"


def test_resolve_mail_from_prefers_username():
    from app.services.alert_notify import resolve_mail_from

    assert resolve_mail_from(username="ops@example.com", mail_from="") == "ops@example.com"
    assert resolve_mail_from(username="ops@example.com", mail_from="legacy@example.com") == "ops@example.com"


def test_normalize_smtp_host_cleans_scheme_port_and_invisible_spaces():
    from app.services.alert_notify import normalize_smtp_host

    assert normalize_smtp_host("  smtp://mail.corp.local:465/  ") == "mail.corp.local"
    assert normalize_smtp_host("smtps://smtp.corp.local\u3000") == "smtp.corp.local"
    assert normalize_smtp_host("10.0.1.25:587") == "10.0.1.25"
    assert normalize_smtp_host("[::1]:465") == "::1"
    assert normalize_smtp_host("2001:db8::1") == "2001:db8::1"
    assert normalize_smtp_host("  \u200b ") == ""


def test_send_smtp_mail_normalizes_host_and_reports_dns_error_clearly():
    import socket

    import pytest

    from app.services.records import ApiError

    with patch("app.services.alert_notify.smtplib.SMTP_SSL") as smtp_ssl_cls:
        server = MagicMock()
        smtp_ssl_cls.return_value.__enter__.return_value = server
        send_smtp_mail(
            host="smtps://smtp.example.com:465/",
            port=465,
            use_tls=True,
            username="notify@example.com",
            password="p",
            mail_from="notify@example.com",
            recipients=["to@example.com"],
            subject="主题",
            body="正文",
        )
        assert smtp_ssl_cls.call_args.args[0] == "smtp.example.com"

    with patch(
        "app.services.alert_notify.smtplib.SMTP_SSL",
        side_effect=socket.gaierror(-2, "Name or service not known"),
    ):
        with pytest.raises(ApiError) as exc_info:
            send_smtp_mail(
                host="smtp.unreachable.invalid",
                port=465,
                use_tls=True,
                username="notify@example.com",
                password="p",
                mail_from="notify@example.com",
                recipients=["to@example.com"],
                subject="主题",
                body="正文",
            )
        assert exc_info.value.status_code == 502
        assert exc_info.value.code == "smtp_dns_error"
        assert "smtp.unreachable.invalid:465" in exc_info.value.message
        assert "DNS" in exc_info.value.message
