from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.records import Base
from app.models.workbench_settings import WorkbenchSettingsRow  # noqa: F401
from app.services.batch_pipeline import process_policy_bundle
from app.services.batch_xml import extract_cont_no
from app.services.s3_client import FakeS3Storage
from app.services.s3_layout import PolicyBundle


def test_extract_cont_no():
    xml = b"<DATASET><LCCont><ContNo>2026155082668088</ContNo></LCCont></DATASET>"
    assert extract_cont_no(xml) == "2026155082668088"


def _job(session: Session) -> None:
    now = datetime.now(timezone.utc)
    session.add(
        BatchJobRow(
            id="job1",
            created_at=now,
            updated_at=now,
            trigger="MANUAL",
            status="RUNNING",
            s3_prefix="ppf/new/",
        )
    )
    session.add(
        BatchJobItemRow(
            id="item1",
            job_id="job1",
            policy_no="PN1",
            status="PENDING",
            s3_uri="local+s3://2026/11/18/PN1",
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()


def test_process_pairs_local_old_with_qingcloud_new(tmp_path: Path):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    old_dir = tmp_path / "old-contracts"
    old_dir.mkdir()
    old_pdf = old_dir / "PN1.pdf"
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 72), "Synthetic policy PN1 for the S3 pairing integration test.")
        source_pdf = document.tobytes()
    old_pdf.write_bytes(source_pdf)
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        s3_prefix="pdf-verify/",
        batch_tmp_dir=str(tmp_path / "tmp"),
        old_contract_dir=str(old_dir),
    )
    fake = FakeS3Storage(prefix="pdf-verify/")
    fake.put("ppf/new/2026/11/18/09/PN1.pdf", source_pdf)
    bundle = PolicyBundle(
        yyyy="2026",
        mm="11",
        dd="18",
        policy_no="PN1",
        old_pdf_key=str(old_pdf),
        new_pdf_key="ppf/new/2026/11/18/09/PN1.pdf",
        xml_key=None,
        hour="09",
    )
    with Session(engine) as session:
        _job(session)
        status = process_policy_bundle(
            storage=fake,
            settings=settings,
            session=session,
            job_id="job1",
            item_id="item1",
            bundle=bundle,
        )
        session.commit()
        assert status == "SUCCESS"
        item = session.get(BatchJobItemRow, "item1")
        assert item is not None
        assert item.xml_key == ""
        # Source PDFs on both Linux and QingCloud S3 remain untouched in their original locations!
        assert old_pdf.exists()
        assert old_pdf.read_bytes() == source_pdf
        assert item.old_pdf_key == str(old_pdf)
        assert item.new_pdf_key == "ppf/new/2026/11/18/09/PN1.pdf"
        assert fake.exists("ppf/new/2026/11/18/09/PN1.pdf")
        assert not (old_dir / "done").exists()
        # Only result.json is written under pdf-verify/{yyyy}/{mm}/{dd}/{policyNo}/
        assert fake.exists("pdf-verify/2026/11/18/PN1/result.json")
        assert not fake.exists("pdf-verify/2026/11/18/PN1/new-platform.pdf")
        assert not fake.exists("pdf-verify/2026/11/18/PN1/old-platform.pdf")
        assert item.source_fingerprint != ""


def test_process_fails_when_local_old_missing(tmp_path: Path):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    old_dir = tmp_path / "old-contracts"
    old_dir.mkdir()
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        s3_prefix="pdf-verify/",
        batch_tmp_dir=str(tmp_path / "tmp"),
        old_contract_dir=str(old_dir),
    )
    fake = FakeS3Storage(prefix="pdf-verify/")
    fake.put("ppf/new/2026/11/18/09/PN1.pdf", b"%PDF-new")
    bundle = PolicyBundle(
        yyyy="2026",
        mm="11",
        dd="18",
        policy_no="PN1",
        old_pdf_key=str(old_dir / "PN1.pdf"),
        new_pdf_key="ppf/new/2026/11/18/09/PN1.pdf",
        hour="09",
    )
    with Session(engine) as session:
        _job(session)
        status = process_policy_bundle(
            storage=fake,
            settings=settings,
            session=session,
            job_id="job1",
            item_id="item1",
            bundle=bundle,
        )
        session.commit()
        assert status == "FAILED"
        item = session.get(BatchJobItemRow, "item1")
        assert item is not None
        assert "本地基准文档不存在" in item.error_message
        assert fake.exists("ppf/new/2026/11/18/09/PN1.pdf")
        assert fake.exists("pdf-verify/2026/11/18/PN1/error.json")
