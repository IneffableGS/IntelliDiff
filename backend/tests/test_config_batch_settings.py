from app.core.config import Settings
from app.main import create_engine_from_settings


def test_mysql_is_default_database_and_process_pool_is_default_executor(monkeypatch):
    for key in (
        "DATABASE_URL",
        "DATABASE_POOL_SIZE",
        "DATABASE_MAX_OVERFLOW",
        "DATABASE_POOL_RECYCLE_SECONDS",
        "BATCH_EXECUTOR_MODE",
        "BATCH_WORKER_MAX_TASKS_PER_CHILD",
        "BATCH_ITEM_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)
    s = Settings()
    assert s.database_url.startswith("mysql+pymysql://")
    assert "charset=utf8mb4" in s.database_url
    assert s.batch_executor_mode == "process"
    assert s.batch_worker_max_tasks_per_child == 8
    assert s.batch_item_timeout_seconds == 480

    mysql_engine = create_engine_from_settings(s)
    try:
        assert mysql_engine.dialect.name == "mysql"
        assert mysql_engine.pool.size() == 10
    finally:
        mysql_engine.dispose()


def test_batch_and_s3_settings_defaults(monkeypatch):
    for key in (
        "S3_PREFIX",
        "S3_QINGCLOUD_SCAN_ROOT",
        "S3_NEW_PDF_ROOT",
        "S3_OLD_PDF_ROOT",
        "OLD_CONTRACT_DIR",
        "BATCH_PIPELINE_MODE",
        "BATCH_CRON",
        "BATCH_SCHEDULE_INTERVAL_MINUTES",
        "BATCH_TIMEZONE",
        "BATCH_CONCURRENCY",
        "BATCH_SCHEDULE_ENABLED",
        "BATCH_ITEM_STALE_MINUTES",
        "S3_FORCE_PATH_STYLE",
        "PUB_EMAIL_TABLE",
        "PUB_EMAIL_POLICY_NO_COLUMN",
        "PUB_EMAIL_EDOR_URL_COLUMN",
        "PUB_EMAIL_USE_APP_DB",
    ):
        monkeypatch.delenv(key, raising=False)
    s = Settings(database_url="sqlite+pysqlite:///:memory:")
    assert s.s3_prefix == "pdf-verify/"
    assert s.s3_qingcloud_scan_root == "print-verify/inbound/new-pdf/"
    assert s.batch_cron == "30 11,16 * * *"
    assert s.batch_schedule_interval_minutes == 1440
    assert s.batch_timezone == "Asia/Shanghai"
    assert s.batch_concurrency == 0
    assert s.batch_schedule_enabled is False
    assert s.batch_item_stale_minutes == 120
    assert s.s3_force_path_style is True
    assert s.s3_new_pdf_root == "pdf/"
    assert s.s3_old_pdf_root == "pdf/old/"
    assert s.old_contract_dir.replace("\\", "/") == "/tmp/pdf"
    assert s.batch_pipeline_mode == "qingcloud_local"
    assert s.vendor_pdf_dir == "/home/ruiapp/rzpdf"
    assert s.pub_email_use_app_db is False
    assert s.pub_email_table == "pub_email_send"
    assert s.pub_email_policy_no_column == "BUSINESS_NO"
    assert s.pub_email_edor_url_column == "EDOR_URL"
    assert s.oracle_host == "10.0.15.115"
    assert s.oracle_port == 1521
    assert s.oracle_service_name == "dev4"
    assert s.oracle_schema == "PUBDATA"
    assert s.oracle_table == "PUB_EMAIL_SEND"
    assert s.oracle_policy_no_column == "BUSINESS_NO"
    assert s.oracle_edor_url_column == "EDOR_URL"
    assert s.oracle_user == "developer"
    assert s.oracle_password == ""


def test_batch_limits_respect_resource_budget_and_long_document_page_count():
    from app.services.batch_runner import compute_effective_batch_item_timeout, resolve_batch_concurrency

    automatic = Settings(batch_concurrency=0)
    assert resolve_batch_concurrency(automatic, cpu_count=4, mem_gib=16) == 1
    assert resolve_batch_concurrency(automatic, cpu_count=8, mem_gib=8) == 1
    assert resolve_batch_concurrency(automatic, cpu_count=8, mem_gib=16) == 2
    assert resolve_batch_concurrency(Settings(batch_concurrency=3), cpu_count=4, mem_gib=8) == 3

    assert compute_effective_batch_item_timeout(480, max_pages=50) == 480
    assert compute_effective_batch_item_timeout(480, max_pages=70) == 540
    assert compute_effective_batch_item_timeout(480, max_pages=300) == 900
    assert compute_effective_batch_item_timeout(0, max_pages=70) == 0


def test_engine_v3_feature_flags_defaults_and_overrides(monkeypatch):
    from app.services.pdf_compare.feature_flags import resolve_feature_flags

    for key in (
        "PDF_COMPARE_SKIP_NATIVE_DHASH",
        "PDF_COMPARE_QR_ROI_ONLY",
        "PDF_COMPARE_GRAYSCALE_SSIM",
        "PDF_COMPARE_LOGICAL_FLOW",
        "PDF_COMPARE_VECTOR_TSR",
        "PDF_COMPARE_VISUAL_MODE",
        "PDF_COMPARE_CHAR_BBOX",
        "PDF_COMPARE_LAYOUT_HEALTH",
        "PDF_COMPARE_LLM_SEMANTIC_FOLD",
        "BATCH_WORKER_RSS_RECYCLE_MB",
    ):
        monkeypatch.delenv(key, raising=False)

    s = Settings(database_url="sqlite+pysqlite:///:memory:")
    assert s.pdf_compare_visual_mode == "native_roi_fast"
    assert s.batch_worker_rss_recycle_mb == 0

    flags = resolve_feature_flags()
    assert flags.visual_mode == "native_roi_fast"
    assert flags.skip_native_dhash is True
    assert flags.qr_roi_only is True
    assert flags.grayscale_ssim is True
    assert flags.logical_flow is True
    assert flags.vector_tsr is True

    rollback = resolve_feature_flags(
        env={
            "PDF_COMPARE_SKIP_NATIVE_DHASH": "false",
            "PDF_COMPARE_QR_ROI_ONLY": "0",
            "PDF_COMPARE_GRAYSCALE_SSIM": "off",
        }
    )
    assert rollback.skip_native_dhash is False
    assert rollback.qr_roi_only is False
    assert rollback.grayscale_ssim is False

    custom = resolve_feature_flags(
        env={
            "PDF_COMPARE_SKIP_NATIVE_DHASH": "true",
            "PDF_COMPARE_QR_ROI_ONLY": "1",
            "PDF_COMPARE_VISUAL_MODE": "native_roi_fast",
            "BATCH_WORKER_RSS_RECYCLE_MB": "850",
        }
    )
    assert custom.skip_native_dhash is True
    assert custom.qr_roi_only is True
    assert custom.visual_mode == "native_roi_fast"
    assert custom.batch_worker_rss_recycle_mb == 850

    # Invalid visual mode fails closed to strict_full_raster
    bad = resolve_feature_flags(env={"PDF_COMPARE_VISUAL_MODE": "unknown_mode"})
    assert bad.visual_mode == "strict_full_raster"
