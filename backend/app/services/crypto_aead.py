"""AEAD authenticated encryption (AES-256-GCM + HKDF-SHA256) with versioned key rotation (ADR-02 / Track S2).

Envelope format:
    {"enc": "aes256gcm", "kid": "v1", "nonce": "<base64>", "ct": "<base64>"}

Master keys are supplied strictly via runtime environment / mounted secret file
(`CREDENTIAL_MASTER_KEY`, `CREDENTIAL_MASTER_KEY_FILE`, or `CREDENTIAL_KEYRING_JSON`),
never stored in database tables or hardcoded in source.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

logger = logging.getLogger(__name__)

AEAD_ALG = "aes256gcm"
NONCE_BYTES = 12
KEY_BYTES = 32
MASKED_PASSWORD_PLACEHOLDER = "********"


class CredentialCryptoError(RuntimeError):
    """Raised when AEAD encryption/decryption or key resolution fails."""


@dataclass(frozen=True)
class CredentialKeyRing:
    active_kid: str
    keys: dict[str, bytes]

    def has_keys(self) -> bool:
        return bool(self.keys and self.active_kid in self.keys)

    def derive_subkey(self, kid: str, purpose: str) -> bytes:
        master = self.keys.get(kid)
        if not master:
            raise CredentialCryptoError(f"未找到密钥版本 kid={kid!r}")
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=KEY_BYTES,
            salt=None,
            info=f"civs-aead-v1:{purpose}:{kid}".encode("utf-8"),
        )
        return hkdf.derive(master)


def _decode_key_material(raw: str) -> bytes:
    cleaned = (raw or "").strip()
    if not cleaned:
        raise CredentialCryptoError("主密钥材料为空")
    # Accept base64, hex, or arbitrary high-entropy passphrase bytes (stretched via HKDF).
    try:
        if len(cleaned) == 64 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
            return bytes.fromhex(cleaned)
    except ValueError:
        pass
    try:
        decoded = base64.b64decode(cleaned, validate=True)
        if len(decoded) >= 16:
            return decoded
    except Exception:
        pass
    return cleaned.encode("utf-8")


def load_keyring_from_env() -> CredentialKeyRing:
    """Load versioned master keys from env or secret file without hardcoding."""
    keys: dict[str, bytes] = {}
    active_kid = (os.getenv("CREDENTIAL_ACTIVE_KID") or "v1").strip() or "v1"

    raw_ring = (os.getenv("CREDENTIAL_KEYRING_JSON") or "").strip()
    if raw_ring:
        try:
            parsed = json.loads(raw_ring)
        except json.JSONDecodeError as exc:
            raise CredentialCryptoError("CREDENTIAL_KEYRING_JSON 不是合法 JSON") from exc
        if not isinstance(parsed, dict):
            raise CredentialCryptoError("CREDENTIAL_KEYRING_JSON 必须为 {kid: key} 映射")
        for k, v in parsed.items():
            kid = str(k).strip()
            if kid and isinstance(v, str) and v.strip():
                keys[kid] = _decode_key_material(v)

    key_file = (os.getenv("CREDENTIAL_MASTER_KEY_FILE") or "").strip()
    if key_file:
        p = Path(key_file)
        if p.is_file():
            content = p.read_text(encoding="utf-8").strip()
            if content:
                keys.setdefault(active_kid, _decode_key_material(content))

    single_key = (os.getenv("CREDENTIAL_MASTER_KEY") or "").strip()
    if single_key:
        keys.setdefault(active_kid, _decode_key_material(single_key))

    if keys and active_kid not in keys:
        active_kid = sorted(keys.keys())[-1]
    return CredentialKeyRing(active_kid=active_kid, keys=keys)


def is_aead_envelope(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.get("enc") == AEAD_ALG
        and isinstance(value.get("kid"), str)
        and bool(value.get("kid"))
        and isinstance(value.get("nonce"), str)
        and isinstance(value.get("ct"), str)
    )


def has_secret_value(value: Any) -> bool:
    if is_aead_envelope(value):
        return bool(value.get("ct"))
    return bool(str(value or "").strip())


def encrypt_secret(
    plaintext: str,
    *,
    purpose: str = "smtp_password",
    keyring: CredentialKeyRing | None = None,
    aad: str | None = None,
) -> dict[str, str]:
    ring = keyring if keyring is not None else load_keyring_from_env()
    if not ring.has_keys():
        raise CredentialCryptoError("未配置 CREDENTIAL_MASTER_KEY / CREDENTIAL_KEYRING_JSON，无法执行 AEAD 加密")
    kid = ring.active_kid
    subkey = ring.derive_subkey(kid, purpose)
    nonce = secrets.token_bytes(NONCE_BYTES)
    associated = (aad or f"civs:{purpose}:{kid}").encode("utf-8")
    ct = AESGCM(subkey).encrypt(nonce, plaintext.encode("utf-8"), associated)
    return {
        "enc": AEAD_ALG,
        "kid": kid,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
    }


def decrypt_secret(
    value: Any,
    *,
    purpose: str = "smtp_password",
    keyring: CredentialKeyRing | None = None,
    aad: str | None = None,
    allow_legacy_plaintext: bool = True,
) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return ""
        # Check if serialized JSON envelope
        if stripped.startswith("{") and '"aes256gcm"' in stripped:
            try:
                parsed = json.loads(stripped)
                if is_aead_envelope(parsed):
                    value = parsed
            except json.JSONDecodeError:
                pass
    if is_aead_envelope(value):
        ring = keyring if keyring is not None else load_keyring_from_env()
        kid = str(value["kid"])
        subkey = ring.derive_subkey(kid, purpose)
        try:
            nonce = base64.b64decode(value["nonce"], validate=True)
            ct = base64.b64decode(value["ct"], validate=True)
        except Exception as exc:
            raise CredentialCryptoError("AEAD 密文信封 Base64 损坏") from exc
        if len(nonce) != NONCE_BYTES:
            raise CredentialCryptoError("AEAD Nonce 长度非法")
        associated = (aad or f"civs:{purpose}:{kid}").encode("utf-8")
        try:
            pt = AESGCM(subkey).decrypt(nonce, ct, associated)
        except InvalidTag as exc:
            raise CredentialCryptoError(f"AEAD 认证标签校验失败（kid={kid}，密文可能被篡改或密钥不匹配）") from exc
        return pt.decode("utf-8")

    if isinstance(value, str):
        if not allow_legacy_plaintext:
            raise CredentialCryptoError("检测到未加密明文凭据且已禁止明文兼容模式")
        logger.warning("Read legacy plaintext credential for purpose=%s; migrate to AEAD envelope.", purpose)
        return value

    raise CredentialCryptoError("不支持的凭据存储格式")


def rotate_secret_envelope(
    value: Any,
    *,
    purpose: str = "smtp_password",
    keyring: CredentialKeyRing | None = None,
) -> tuple[dict[str, str] | Any, bool]:
    """Re-encrypt plaintext or old-kid envelope to active_kid. Returns (new_value, changed)."""
    ring = keyring if keyring is not None else load_keyring_from_env()
    if not ring.has_keys():
        raise CredentialCryptoError("未配置有效密钥环，无法轮换")
    if not has_secret_value(value):
        return value, False
    if is_aead_envelope(value) and value.get("kid") == ring.active_kid:
        # Verify readability even when kid matches
        _ = decrypt_secret(value, purpose=purpose, keyring=ring, allow_legacy_plaintext=False)
        return value, False
    plaintext = decrypt_secret(value, purpose=purpose, keyring=ring, allow_legacy_plaintext=True)
    new_env = encrypt_secret(plaintext, purpose=purpose, keyring=ring)
    # Round-trip read-back verification
    if decrypt_secret(new_env, purpose=purpose, keyring=ring, allow_legacy_plaintext=False) != plaintext:
        raise CredentialCryptoError("轮换后回读校验失败")
    return new_env, True
