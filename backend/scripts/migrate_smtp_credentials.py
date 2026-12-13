"""Idempotent CLI to migrate plaintext SMTP passwords to AEAD envelopes or rotate `kid` (ADR-02 / Track S2).

Usage:
    python backend/scripts/migrate_smtp_credentials.py --dry-run
    python backend/scripts/migrate_smtp_credentials.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.models.workbench_settings import WorkbenchSettingsRow
from app.services.crypto_aead import (
    CredentialKeyRing,
    decrypt_secret,
    has_secret_value,
    is_aead_envelope,
    load_keyring_from_env,
    rotate_secret_envelope,
)


def migrate_session_credentials(
    session: Session,
    *,
    keyring: CredentialKeyRing | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    ring = keyring if keyring is not None else load_keyring_from_env()
    rows = list(session.scalars(select(WorkbenchSettingsRow)).all())
    summary = {
        "dryRun": dry_run,
        "activeKid": ring.active_kid,
        "scannedRows": len(rows),
        "migratedPlaintext": 0,
        "rotatedEnvelopes": 0,
        "alreadyCurrent": 0,
        "emptySkipped": 0,
        "verifiedReadback": 0,
    }
    for row in rows:
        raw = dict(row.alerts_json) if isinstance(row.alerts_json, dict) else {}
        secret = raw.get("smtpPassword")
        if not has_secret_value(secret):
            summary["emptySkipped"] += 1
            continue
        was_envelope = is_aead_envelope(secret)
        new_env, changed = rotate_secret_envelope(secret, purpose="smtp_password", keyring=ring)
        if not changed:
            summary["alreadyCurrent"] += 1
            summary["verifiedReadback"] += 1
            continue
        if was_envelope:
            summary["rotatedEnvelopes"] += 1
        else:
            summary["migratedPlaintext"] += 1
        if not dry_run:
            raw["smtpPassword"] = new_env
            row.alerts_json = raw
            row.updated_at = datetime.now(timezone.utc)
            session.add(row)
            session.flush()
            # Verify persisted value round-trips cleanly
            reloaded = session.get(WorkbenchSettingsRow, row.id)
            assert reloaded is not None
            assert decrypt_secret(
                (reloaded.alerts_json or {}).get("smtpPassword"),
                purpose="smtp_password",
                keyring=ring,
                allow_legacy_plaintext=False,
            ) == decrypt_secret(new_env, purpose="smtp_password", keyring=ring, allow_legacy_plaintext=False)
        summary["verifiedReadback"] += 1
    if not dry_run:
        session.commit()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate or rotate workbench_settings SMTP passwords to AEAD.")
    parser.add_argument("--dry-run", action="store_true", help="Inspect and verify without writing to DB.")
    parser.add_argument("--apply", action="store_true", help="Persist encrypted envelopes to DB.")
    args = parser.parse_args(argv)
    dry_run = not args.apply

    from app.core.config import Settings
    from app.main import create_engine_from_settings
    from sqlalchemy.orm import sessionmaker

    settings = Settings()
    engine = create_engine_from_settings(settings)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with factory() as session:
            result = migrate_session_credentials(session, dry_run=dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
