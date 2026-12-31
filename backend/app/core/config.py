from pathlib import Path
import sys

from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_MYSQL_URL = "mysql+pymysql://verify@10.0.141.83:3306/ppf?charset=utf8mb4"
_ENV_FILE = None if "pytest" in sys.modules else (_REPO_ROOT / "backend" / ".env", _REPO_ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 默认使用 MySQL（可通过 DATABASE_URL 覆盖；单测在 conftest.py 中注入内存 SQLite）。
    database_url: str = _DEFAULT_MYSQL_URL
    database_auto_migrate: bool = False
    service_name: str = "policy-print-diff-workbench"
    service_version: str = "1.1.0-rc.1"
    database_connect_timeout_seconds: int = 5
    database_io_timeout_seconds: int = 30
    database_pool_size: int = 10
    database_max_overflow: int = 20
    database_pool_recycle_seconds: int = 300
    # 构建后的前端目录。存在时由 API 进程直接托管页面。
    static_dir: str = str(_REPO_ROOT / "dist")
    # 双版本 PDF 比对的本地文件目录。任务与结果仍写入主库。
    pdf_compare_dir: str = str(_REPO_ROOT / ".data" / "pdf-compare")
    # 缺陷局部截图独立固化目录（严禁纳入 TTL 自动清理）
    evidence_dir: str = str(_REPO_ROOT / ".data" / "evidence")
    bootstrap_admin_username: str = "linbowen"
    bootstrap_admin_password: str = ""
    bootstrap_admin_email: str = "linbowen@ruiinsurance.com"
    bootstrap_admin_org_name: str = "总公司"
    host: str = "127.0.0.1"
    port: int = 8011

    # S3（兼容 AWS / MinIO）
    s3_endpoint_url: str = ""
    s3_region: str = "cn-north-1"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_bucket: str = "dispatchdiffservice"
    # 比对结果在青云对象存储的输出目录前缀（仅写入 result.json / error.json，不移动源 PDF）
    s3_prefix: str = "pdf-verify/"
    s3_force_path_style: bool = True
    s3_connect_timeout_seconds: float = 10.0
    s3_read_timeout_seconds: float = 30.0
    s3_max_attempts: int = 3
    s3_ca_bundle: str = ""
    s3_bypass_proxy: bool = False
    s3_verify_ssl: bool = True
    # 新合同在青云对象存储根前缀（支持 pdf/ 扁平、按日或按小时子目录，只读不移动）。
    s3_new_pdf_root: str = "pdf/"
    # 青云电子保单按日扫描根前缀（每次任务按当前日期扫描 {root}{mm}/{dd}/ 下所有子文件夹，只读不移动）。
    s3_qingcloud_scan_root: str = "print-verify/inbound/new-pdf/"
    s3_qingcloud_date_layout: Literal["day", "year_month_hour"] = "day"
    # 旧合同青云前缀（双端对象存储模式；可通过环境变量 OLD_S3_PREFIX 覆盖，只读不移动）。
    s3_old_pdf_root: str = "pdf/old/"
    old_s3_prefix: str = Field(
        default="",
        validation_alias=AliasChoices("OLD_S3_PREFIX", "old_s3_prefix"),
    )

    @property
    def resolved_old_s3_root(self) -> str:
        return (self.old_s3_prefix or self.s3_old_pdf_root or "pdf/old/").strip()
    # 旧合同本地读取目录（Linux 常用 /tmp/pdf；只读扫描，不移动或删除源 PDF）。
    old_contract_dir: str = "/tmp/pdf"

    # 单文档交互比对安全隔离与上限
    compare_use_subprocess: bool = True
    compare_worker_reuse: bool = True
    compare_worker_prewarm: bool = True
    compare_max_concurrency: int = 0  # 0=按宿主机核数/内存自动选择（<=4核或<=10G内存为1槽，避免换页抖动）
    compare_worker_max_tasks: int = 24
    compare_worker_rss_recycle_mb: int = 2048
    compare_task_timeout_seconds: int = 480
    compare_stage_timeout_seconds: int = 180
    compare_progress_stall_timeout_seconds: int = 120
    compare_timeout_per_extra_page_seconds: float = 3.0
    compare_timeout_per_scan_page_seconds: float = 8.0
    compare_timeout_max_seconds: int = 2400
    compare_max_pages: int = 300
    # OCR 推理引擎偏好：rapidocr/onnx（4核纯 CPU 默认，内存更低、推理更快）或 paddleocr
    ocr_engine_preference: str = "rapidocr"

    # Engine v3.0 特性与灰度回滚开关（逐项可通过环境变量安全启停）
    pdf_compare_skip_native_dhash: bool = True
    pdf_compare_qr_roi_only: bool = True
    pdf_compare_skip_unchanged_hybrid_ocr: bool = True
    pdf_compare_grayscale_ssim: bool = True
    pdf_compare_logical_flow: bool = True
    pdf_compare_vector_tsr: bool = True
    pdf_compare_visual_mode: str = "native_roi_fast"
    pdf_compare_char_bbox: bool = True
    pdf_compare_layout_health: bool = True
    pdf_compare_llm_semantic_fold: bool = True
    batch_worker_rss_recycle_mb: int = 0

    # Batch verification
    # 批量管道模式：
    # - qingcloud_local（默认）：青云当日打印平台 PDF + 部署服务器本地目录 VENDOR_PDF_DIR/{保单号}.pdf（打印商 PDF）
    # - qingcloud_oracle（已注释停用，保留以便恢复）：青云当日回传件 + Oracle PUBDATA.PUB_EMAIL_SEND.EDOR_URL
    # - qingcloud_mysql：扫描青云 print-verify/inbound/new-pdf/{yyyy}/{mm}/{dd}/，从 MySQL pub_email_send 查 EDOR_URL
    # - legacy_s3_local（兼容旧模式）：青云新件 + 本地/青云旧件
    batch_pipeline_mode: Literal["qingcloud_local", "qingcloud_oracle", "qingcloud_mysql", "legacy_s3_local"] = "qingcloud_local"
    # 打印商 PDF 本地只读目录（部署服务器 10.154.0.73 默认 /home/ruiapp/rzpdf，文件名 {保单号}.pdf，支持环境变量 VENDOR_PDF_DIR 配置）
    vendor_pdf_dir: str = "/home/ruiapp/rzpdf"
    s3_upload_result_json: bool = True
    batch_schedule_enabled: bool = False
    batch_cron: str = "30 11,16 * * *"
    batch_schedule_interval_minutes: int = 1440
    batch_timezone: str = "Asia/Shanghai"
    # 0=按宿主机核数/内存自动选择（<=4核或<=10G内存为1槽，避免多份百页合同并发换页/抢核）；>=1 为显式并发槽数
    batch_concurrency: int = 0
    batch_executor_mode: str = "process"
    batch_worker_max_tasks_per_child: int = 8
    batch_tmp_dir: str = ""
    batch_item_stale_minutes: int = 120
    # 单份合同基础超时（与交互比对 480s 对齐），超过 50 页或含大量 OCR 页时按页弹性增加预算并受硬上限约束（支持 80–300 页长文档）
    batch_item_timeout_seconds: int = 480
    batch_item_timeout_per_extra_page_seconds: float = 3.0
    batch_item_timeout_per_scan_page_seconds: float = 8.0
    batch_item_timeout_max_seconds: int = 2400
    # 批量终验默认关注字段（逗号分隔 fieldKey）；空则用内置核心清单
    batch_core_fields: str = ""

    # MySQL pub_email_send 数据源配置（打印商回传电子保单 EDOR_URL 查询）
    # 优先级：PUB_EMAIL_MYSQL_URL > PUB_EMAIL_MYSQL_HOST/USER/PASSWORD/DATABASE > 复用应用主库 DATABASE_URL（当 pub_email_use_app_db=true）
    pub_email_mysql_url: str = ""
    pub_email_mysql_host: str = ""
    pub_email_mysql_port: int = 3306
    pub_email_mysql_user: str = ""
    pub_email_mysql_password: str = ""
    pub_email_mysql_database: str = ""
    pub_email_use_app_db: bool = False
    pub_email_schema: str = ""
    pub_email_table: str = "pub_email_send"
    pub_email_policy_no_column: str = "BUSINESS_NO"
    pub_email_edor_url_column: str = "EDOR_URL"
    pub_email_order_by_column: str = ""
    pub_email_duplicate_strategy: str = "latest"
    pub_email_connect_timeout_seconds: int = 10
    pub_email_query_batch_size: int = 500

    # Oracle 来源配置，密码从环境变量注入。
    oracle_client_mode: Literal["thin", "thick"] = "thin"
    oracle_lib_dir: str = ""
    oracle_dsn: str = ""
    oracle_host: str = "10.0.15.115"
    oracle_port: int = 1521
    oracle_service_name: str = "dev4"
    oracle_sid: str = ""
    oracle_user: str = "developer"
    oracle_password: str = ""
    oracle_schema: str = "PUBDATA"
    oracle_table: str = "PUB_EMAIL_SEND"
    oracle_policy_no_column: str = "BUSINESS_NO"
    oracle_edor_url_column: str = "EDOR_URL"
    oracle_order_by_column: str = ""
    oracle_duplicate_strategy: str = "latest"
    oracle_connect_timeout_seconds: int = 10
    oracle_query_timeout_seconds: int = 30
    oracle_query_batch_size: int = 500

    # 电子保单本地落盘目录（青云下载缓存与打印商回传 PDF 下载目录）
    downloaded_qingcloud_pdf_dir: str = str(_REPO_ROOT / ".data" / "qingcloud-pdfs")
    downloaded_new_pdf_dir: str = str(_REPO_ROOT / ".data" / "new-pdfs")
    pdf_download_timeout_seconds: float = 30.0
    pdf_download_max_retries: int = 3
    pdf_download_retry_backoff_seconds: float = 1.0
    pdf_download_max_size_mb: int = 100
    pdf_download_verify_ssl: bool = True

    # 可选管理员写操作口令（留空时不启用拦截）
    admin_access_token: str = ""
    # 本地敏感保单 PDF 保留天数（0 表示关闭自动清理）
    file_retention_days: int = 7
